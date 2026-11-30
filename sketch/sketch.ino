// SPDX-License-Identifier: MIT
// Arduino UNO Q (STM32U585 MCU) Door Access Controller
// Receives RPC commands from Linux MPU over Arduino_RouterBridge.

#include <Arduino_LED_Matrix.h>
#include <Arduino_RouterBridge.h>
#include <zephyr/kernel.h>

// Hardware pin configuration (3.3V logic outputs)
// Connect relay IN to D8 (use external power for solenoid/relay coils with shared GND).
static const uint8_t LOCK_PIN = D8;
static const bool LOCK_ACTIVE_HIGH = true;  // Set false for active-LOW relay modules

static const uint8_t BUZZER_PIN = D9;

// Onboard RGB LEDs on UNO Q are active-LOW (LOW = ON, HIGH = OFF)
static const uint8_t STATUS_LED_R = LED_BUILTIN;      // LED3_R
static const uint8_t STATUS_LED_G = LED_BUILTIN + 1;  // LED3_G
static const uint8_t STATUS_LED_B = LED_BUILTIN + 2;  // LED3_B

Arduino_LED_Matrix matrix;
K_MUTEX_DEFINE(state_mtx);

enum GateVisualState {
  STATE_LOCKED = 0,
  STATE_UNLOCKED = 1,
  STATE_DENIED = 2
};

static GateVisualState current_state = STATE_LOCKED;
static GateVisualState rendered_state = (GateVisualState)-1;
static unsigned long state_until_ms = 0;
static bool buzzer_active = false;
static unsigned long buzzer_until_ms = 0;

static void write_lock_pin(bool unlock) {
  bool level = LOCK_ACTIVE_HIGH ? unlock : !unlock;
  digitalWrite(LOCK_PIN, level ? HIGH : LOW);
}

static void set_rgb(bool r, bool g, bool b) {
  digitalWrite(STATUS_LED_R, r ? LOW : HIGH);
  digitalWrite(STATUS_LED_G, g ? LOW : HIGH);
  digitalWrite(STATUS_LED_B, b ? LOW : HIGH);
}

// 13x8 grayscale (0..7) frames for UNO Q onboard LED Matrix
static const uint8_t FRAME_LOCKED[104] = {
  0,0,0,0,0,7,7,7,0,0,0,0,0,
  0,0,0,0,7,0,0,0,7,0,0,0,0,
  0,0,0,0,7,0,0,0,7,0,0,0,0,
  0,0,0,7,7,7,7,7,7,7,0,0,0,
  0,0,0,7,7,7,0,7,7,7,0,0,0,
  0,0,0,7,7,7,0,7,7,7,0,0,0,
  0,0,0,7,7,7,7,7,7,7,0,0,0,
  0,0,0,7,7,7,7,7,7,7,0,0,0
};

static const uint8_t FRAME_UNLOCKED[104] = {
  0,0,0,0,0,0,0,7,7,7,0,0,0,
  0,0,0,0,0,0,7,0,0,0,7,0,0,
  0,0,0,0,0,0,7,0,0,0,0,0,0,
  0,0,0,7,7,7,7,7,7,7,0,0,0,
  0,0,0,7,7,7,0,7,7,7,0,0,0,
  0,0,0,7,7,7,0,7,7,7,0,0,0,
  0,0,0,7,7,7,7,7,7,7,0,0,0,
  0,0,0,7,7,7,7,7,7,7,0,0,0
};

static const uint8_t FRAME_DENIED[104] = {
  0,0,0,7,0,0,0,0,0,7,0,0,0,
  0,0,0,0,7,0,0,0,7,0,0,0,0,
  0,0,0,0,0,7,0,7,0,0,0,0,0,
  0,0,0,0,0,0,7,0,0,0,0,0,0,
  0,0,0,0,0,0,7,0,0,0,0,0,0,
  0,0,0,0,0,7,0,7,0,0,0,0,0,
  0,0,0,0,7,0,0,0,7,0,0,0,0,
  0,0,0,7,0,0,0,0,0,7,0,0,0
};

static void draw_lock_icon(bool unlocked) {
  matrix.draw(unlocked ? FRAME_UNLOCKED : FRAME_LOCKED);
}

static void draw_denied_icon() {
  matrix.draw(FRAME_DENIED);
}

static void apply_visuals(GateVisualState st) {
  if (st == STATE_UNLOCKED) {
    write_lock_pin(true);
    set_rgb(false, true, false);  // Green
    draw_lock_icon(true);
  } else if (st == STATE_DENIED) {
    write_lock_pin(false);
    set_rgb(true, false, false);  // Red
    draw_denied_icon();
  } else {
    write_lock_pin(false);
    set_rgb(false, false, true);  // Blue standby
    draw_lock_icon(false);
  }
}

// --- RPC Handlers (run on Bridge thread; keep non-blocking) ---

String unlock_door(String user_name, int duration_ms) {
  (void)user_name;
  if (duration_ms < 1000) duration_ms = 1000;
  if (duration_ms > 15000) duration_ms = 15000;

  k_mutex_lock(&state_mtx, K_FOREVER);
  current_state = STATE_UNLOCKED;
  rendered_state = (GateVisualState)-1;
  state_until_ms = millis() + (unsigned long)duration_ms;
  digitalWrite(BUZZER_PIN, HIGH);
  buzzer_active = true;
  buzzer_until_ms = millis() + 180;
  k_mutex_unlock(&state_mtx);
  return "OK";
}

String deny_access() {
  k_mutex_lock(&state_mtx, K_FOREVER);
  if (current_state != STATE_UNLOCKED) {
    current_state = STATE_DENIED;
    rendered_state = (GateVisualState)-1;
    state_until_ms = millis() + 2000;
    digitalWrite(BUZZER_PIN, HIGH);
    buzzer_active = true;
    buzzer_until_ms = millis() + 450;
  }
  k_mutex_unlock(&state_mtx);
  return "DENIED";
}

String lock_now() {
  k_mutex_lock(&state_mtx, K_FOREVER);
  current_state = STATE_LOCKED;
  rendered_state = (GateVisualState)-1;
  state_until_ms = 0;
  k_mutex_unlock(&state_mtx);
  return "LOCKED";
}

String get_lock_status() {
  k_mutex_lock(&state_mtx, K_FOREVER);
  GateVisualState st = current_state;
  k_mutex_unlock(&state_mtx);
  if (st == STATE_UNLOCKED) return "UNLOCKED";
  if (st == STATE_DENIED) return "DENIED";
  return "LOCKED";
}

void setup() {
  pinMode(LOCK_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  digitalWrite(BUZZER_PIN, LOW);
  write_lock_pin(false);

  pinMode(STATUS_LED_R, OUTPUT);
  pinMode(STATUS_LED_G, OUTPUT);
  pinMode(STATUS_LED_B, OUTPUT);
  set_rgb(false, false, true);

  matrix.begin();
  matrix.setGrayscaleBits(3);
  matrix.clear();
  apply_visuals(STATE_LOCKED);
  rendered_state = STATE_LOCKED;

  Bridge.begin();
  Bridge.provide("unlock_door", unlock_door);
  Bridge.provide("deny_access", deny_access);
  Bridge.provide("lock_now", lock_now);
  Bridge.provide("get_lock_status", get_lock_status);
}

void loop() {
  unsigned long now = millis();

  k_mutex_lock(&state_mtx, K_FOREVER);
  if (buzzer_active && (long)(now - buzzer_until_ms) >= 0) {
    digitalWrite(BUZZER_PIN, LOW);
    buzzer_active = false;
  }

  if (current_state != STATE_LOCKED && state_until_ms > 0 && (long)(now - state_until_ms) >= 0) {
    current_state = STATE_LOCKED;
    state_until_ms = 0;
  }

  if (rendered_state != current_state) {
    rendered_state = current_state;
    apply_visuals(current_state);
  }
  k_mutex_unlock(&state_mtx);

  delay(25);
}
