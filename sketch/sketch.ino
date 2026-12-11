// SPDX-License-Identifier: MIT
// Arduino UNO Q (STM32U585 MCU) Door Access & Animated 13x8 LED Matrix Controller
// Receives RPC commands from Linux MPU over Arduino_RouterBridge.

#include <Arduino_LED_Matrix.h>
#include <Arduino_RouterBridge.h>
#include <string.h>
#include <zephyr/kernel.h>

// Hardware pin configuration (3.3V logic outputs)
static const uint8_t LOCK_PIN = D8;
static const bool LOCK_ACTIVE_HIGH = true;  // Set false for active-LOW relay modules
static const uint8_t BUZZER_PIN = D9;

// Onboard RGB LEDs on UNO Q are active-LOW (LOW = ON, HIGH = OFF)
static const uint8_t STATUS_LED_R = LED_BUILTIN;      // LED3_R
static const uint8_t STATUS_LED_G = LED_BUILTIN + 1;  // LED3_G
static const uint8_t STATUS_LED_B = LED_BUILTIN + 2;  // LED3_B

static const int MATRIX_W = 13;
static const int MATRIX_H = 8;
static const int MATRIX_PIXELS = MATRIX_W * MATRIX_H;
static const unsigned long COUNTDOWN_TOTAL_MS = 10000UL;
static const unsigned long STANDBY_BLINK_HALF_MS = 500UL;
static const unsigned long DENY_INTRO_MS = 3600UL;
static const unsigned long STATE_CLOSE_MS = 400UL;

Arduino_LED_Matrix matrix;
K_MUTEX_DEFINE(state_mtx);

enum GateVisualState {
  STATE_LOCKED = 0,
  STATE_UNLOCKED = 1,
  STATE_DENIED = 2,
  STATE_PROXIMITY_WAIT = 3
};

static GateVisualState current_state = STATE_LOCKED;
static GateVisualState last_hw_state = (GateVisualState)-1;
static bool last_standby_blue_on = true;
static unsigned long state_started_ms = 0;
static unsigned long wait_total_ms = 32000UL;
static unsigned long capture_until_ms = 0;
static bool capture_active = false;
static unsigned long last_render_ms = 0;
static bool camera_paused = false;
static int match_score_pct = 100;

static char welcome_msg[24] = "OK ACCESS";
static int welcome_scroll_width = 36;
static unsigned long unlock_scroll_ms = 2400;
static unsigned long unlock_countdown_start_ms = 1840;
static unsigned long unlock_countdown_total_ms = COUNTDOWN_TOTAL_MS;
static unsigned long unlock_total_ms = 1840 + 2400 + COUNTDOWN_TOTAL_MS + STATE_CLOSE_MS;
static unsigned long deny_countdown_total_ms = COUNTDOWN_TOTAL_MS;
static unsigned long deny_total_ms = DENY_INTRO_MS + COUNTDOWN_TOTAL_MS + STATE_CLOSE_MS;

static bool buzzer_active = false;
static unsigned long buzzer_until_ms = 0;

static uint8_t fb[MATRIX_PIXELS];

static void fb_clear() {
  memset(fb, 0, sizeof(fb));
}

static void fb_set(int x, int y, uint8_t val) {
  if (x < 0 || x >= MATRIX_W || y < 0 || y >= MATRIX_H) return;
  if (val > 7) val = 7;
  fb[y * MATRIX_W + x] = val;
}

static void write_lock_pin(bool unlock) {
  bool level = LOCK_ACTIVE_HIGH ? unlock : !unlock;
  digitalWrite(LOCK_PIN, level ? HIGH : LOW);
}

static void set_rgb(bool r, bool g, bool b) {
  digitalWrite(STATUS_LED_R, r ? LOW : HIGH);
  digitalWrite(STATUS_LED_G, g ? LOW : HIGH);
  digitalWrite(STATUS_LED_B, b ? LOW : HIGH);
}

// Compact 3x5 uppercase font bitmaps (each row = 3 bits LSB..MSB or bit2..bit0)
struct Glyph3x5 {
  char ch;
  uint8_t rows[5];
};

static const Glyph3x5 FONT_3X5[] = {
  {'A', {0b010, 0b101, 0b111, 0b101, 0b101}},
  {'B', {0b110, 0b101, 0b110, 0b101, 0b110}},
  {'C', {0b011, 0b100, 0b100, 0b100, 0b011}},
  {'D', {0b110, 0b101, 0b101, 0b101, 0b110}},
  {'E', {0b111, 0b100, 0b110, 0b100, 0b111}},
  {'F', {0b111, 0b100, 0b110, 0b100, 0b100}},
  {'G', {0b011, 0b100, 0b101, 0b101, 0b011}},
  {'H', {0b101, 0b101, 0b111, 0b101, 0b101}},
  {'I', {0b111, 0b010, 0b010, 0b010, 0b111}},
  {'J', {0b001, 0b001, 0b001, 0b101, 0b010}},
  {'K', {0b101, 0b101, 0b110, 0b101, 0b101}},
  {'L', {0b100, 0b100, 0b100, 0b100, 0b111}},
  {'M', {0b101, 0b111, 0b111, 0b101, 0b101}},
  {'N', {0b101, 0b111, 0b111, 0b111, 0b101}},
  {'O', {0b010, 0b101, 0b101, 0b101, 0b010}},
  {'P', {0b110, 0b101, 0b110, 0b100, 0b100}},
  {'Q', {0b010, 0b101, 0b101, 0b111, 0b011}},
  {'R', {0b110, 0b101, 0b110, 0b101, 0b101}},
  {'S', {0b011, 0b100, 0b010, 0b001, 0b110}},
  {'T', {0b111, 0b010, 0b010, 0b010, 0b010}},
  {'U', {0b101, 0b101, 0b101, 0b101, 0b111}},
  {'V', {0b101, 0b101, 0b101, 0b101, 0b010}},
  {'W', {0b101, 0b101, 0b111, 0b111, 0b101}},
  {'X', {0b101, 0b101, 0b010, 0b101, 0b101}},
  {'Y', {0b101, 0b101, 0b010, 0b010, 0b010}},
  {'Z', {0b111, 0b001, 0b010, 0b100, 0b111}},
  {'0', {0b111, 0b101, 0b101, 0b101, 0b111}},
  {'1', {0b010, 0b110, 0b010, 0b010, 0b111}},
  {'2', {0b110, 0b001, 0b010, 0b100, 0b111}},
  {'3', {0b110, 0b001, 0b010, 0b001, 0b110}},
  {'4', {0b101, 0b101, 0b111, 0b001, 0b001}},
  {'5', {0b111, 0b100, 0b110, 0b001, 0b110}},
  {'6', {0b011, 0b100, 0b111, 0b101, 0b111}},
  {'7', {0b111, 0b001, 0b010, 0b010, 0b010}},
  {'8', {0b111, 0b101, 0b111, 0b101, 0b111}},
  {'9', {0b111, 0b101, 0b111, 0b001, 0b110}},
  {'-', {0b000, 0b000, 0b111, 0b000, 0b000}},
  {'!', {0b010, 0b010, 0b010, 0b000, 0b010}}
};

// Large 5x6 digits for 5..1 door-closing countdown
static const uint8_t BIG_DIGITS[5][6] = {
  // '1'
  {0b00100, 0b01100, 0b00100, 0b00100, 0b00100, 0b01110},
  // '2'
  {0b01110, 0b10001, 0b00010, 0b00100, 0b01000, 0b11111},
  // '3'
  {0b11110, 0b00001, 0b01110, 0b00001, 0b00001, 0b11110},
  // '4'
  {0b10010, 0b10010, 0b11111, 0b00010, 0b00010, 0b00010},
  // '5'
  {0b11111, 0b10000, 0b11110, 0b00001, 0b10001, 0b01110}
};

static char to_upper_ascii(char c) {
  return (c >= 'a' && c <= 'z') ? (char)(c - ('a' - 'A')) : c;
}

static bool is_allowed_banner_char(char c) {
  return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == ' ' || c == '-';
}

static const uint8_t* find_glyph(char c) {
  char u = to_upper_ascii(c);
  for (size_t i = 0; i < sizeof(FONT_3X5) / sizeof(FONT_3X5[0]); ++i) {
    if (FONT_3X5[i].ch == u) return FONT_3X5[i].rows;
  }
  return nullptr;
}

static int measure_text_px(const char* s) {
  int w = 0;
  for (int i = 0; s[i] != '\0'; ++i) {
    if (s[i] == ' ') {
      w += 2;
    } else if (find_glyph(s[i]) != nullptr) {
      w += 4;
    }
  }
  return w;
}

static void draw_scrolling_text(const char* s, int x_start, int y_top, uint8_t bright) {
  int cursor = x_start;
  for (int i = 0; s[i] != '\0'; ++i) {
    if (s[i] == ' ') {
      cursor += 2;
      continue;
    }
    const uint8_t* g = find_glyph(s[i]);
    if (!g) continue;
    for (int r = 0; r < 5; ++r) {
      for (int c = 0; c < 3; ++c) {
        if (g[r] & (1 << (2 - c))) {
          fb_set(cursor + c, y_top + r, bright);
        }
      }
    }
    cursor += 4;
  }
}

static void draw_padlock(int dx, uint8_t shackle_b, uint8_t body_b, uint8_t keyhole_b) {
  fb_clear();
  for (int x = 5; x <= 7; ++x) fb_set(x + dx, 0, shackle_b);
  fb_set(4 + dx, 1, shackle_b);
  fb_set(8 + dx, 1, shackle_b);
  fb_set(4 + dx, 2, shackle_b);
  fb_set(8 + dx, 2, shackle_b);
  for (int y = 3; y <= 7; ++y) {
    for (int x = 3; x <= 9; ++x) {
      if ((y == 4 || y == 5) && x == 6) {
        fb_set(x + dx, y, keyhole_b);
      } else {
        fb_set(x + dx, y, body_b);
      }
    }
  }
}

static void draw_bold_check(int max_step) {
  static const int8_t pts[][2] = {
    {2, 4}, {2, 5}, {3, 5}, {3, 6}, {4, 6}, {4, 7},
    {5, 6}, {5, 5}, {6, 4}, {6, 5}, {7, 3}, {7, 4},
    {8, 2}, {8, 3}, {9, 1}, {9, 2}, {10, 1}
  };
  int n = (int)(sizeof(pts) / sizeof(pts[0]));
  int limit = (max_step >= n) ? n : max_step;
  for (int i = 0; i < limit; ++i) {
    fb_set(pts[i][0], pts[i][1], 7);
  }
}

static void draw_x_mark(uint8_t bright) {
  for (int i = 0; i < 3; ++i) {
    fb_set(3 + i, 1 + i, bright);
    fb_set(9 - i, 1 + i, bright);
    fb_set(3 + i, 6 - i, bright);
    fb_set(9 - i, 6 - i, bright);
  }
  for (int x = 5; x <= 7; ++x) {
    fb_set(x, 3, bright);
    fb_set(x, 4, bright);
  }
}

static void draw_sliding_doors(int gap_from_center, bool show_arrow) {
  int left_x = 5 - gap_from_center;
  int right_x = 7 + gap_from_center;
  for (int y = 0; y < MATRIX_H; ++y) {
    for (int x = 0; x <= left_x; ++x) fb_set(x, y, 5);
    for (int x = right_x; x < MATRIX_W; ++x) fb_set(x, y, 5);
    fb_set(left_x, y, 7);
    fb_set(right_x, y, 7);
  }
  if (show_arrow && gap_from_center >= 3) {
    // Up/entry arrow centered at x=6
    fb_set(6, 1, 7);
    fb_set(5, 2, 7); fb_set(6, 2, 7); fb_set(7, 2, 7);
    fb_set(4, 3, 5); fb_set(6, 3, 7); fb_set(8, 3, 5);
    fb_set(6, 4, 7);
    fb_set(6, 5, 6);
    fb_set(6, 6, 4);
  }
}

static void render_standby_frame(unsigned long now) {
  fb_clear();
  if (camera_paused) {
    // Sleeping "Z z z" drift when USB camera is paused from dashboard
    uint8_t phase = (uint8_t)((now / 420UL) % 4);
    int bob = (phase % 2 == 0) ? 0 : -1;
    draw_scrolling_text("Z", 1, 2 + (phase == 1 ? -1 : 0), phase == 0 ? 7 : 4);
    draw_scrolling_text("Z", 5, 1 + bob, phase == 1 || phase == 2 ? 7 : 3);
    draw_scrolling_text("Z", 9, 0 + (phase == 3 ? 1 : 0), phase >= 2 ? 7 : 2);
    return;
  }

  // Cycle: 4s Knight-Rider face scanner -> 3s Blinking Eyes -> 3s Breathing Padlock
  unsigned long cycle = now % 10000UL;
  if (cycle < 4000UL) {
    int step = (int)((cycle / 65UL) % 24);
    int pos = (step < 13) ? step : (24 - step);
    int prev = (step > 0) ? ((step - 1 < 13) ? (step - 1) : (24 - (step - 1))) : pos;
    int dir = (pos >= prev) ? 1 : -1;
    for (int y = 2; y <= 5; ++y) {
      fb_set(pos, y, 7);
      fb_set(pos - dir, y, 4);
      fb_set(pos - 2 * dir, y, 2);
      fb_set(pos - 3 * dir, y, 1);
    }
    fb_set(pos, 1, 3);
    fb_set(pos, 6, 3);
  } else if (cycle < 7000UL) {
    unsigned long eye_t = cycle - 4000UL;
    int look_dx = (eye_t > 800UL && eye_t < 1500UL) ? -1 : ((eye_t >= 1500UL && eye_t < 2200UL) ? 1 : 0);
    bool blink = (eye_t >= 2300UL && eye_t < 2520UL);
    if (blink) {
      for (int x = 2; x <= 4; ++x) fb_set(x, 4, 6);
      for (int x = 8; x <= 10; ++x) fb_set(x, 4, 6);
    } else {
      for (int y = 2; y <= 5; ++y) {
        for (int x = 2; x <= 4; ++x) fb_set(x, y, 4);
        for (int x = 8; x <= 10; ++x) fb_set(x, y, 4);
      }
      fb_set(3 + look_dx, 3, 7);
      fb_set(3 + look_dx, 4, 7);
      fb_set(9 + look_dx, 3, 7);
      fb_set(9 + look_dx, 4, 7);
    }
  } else {
    uint8_t br = (uint8_t)(4 + ((cycle / 350UL) % 4));
    if (br > 7) br = 7;
    draw_padlock(0, br, (uint8_t)(br > 1 ? br : 2), 1);
  }
}

static void render_countdown_frame(unsigned long cd_elapsed, unsigned long cd_total_ms) {
  int rem_sec = (int)((cd_total_ms - cd_elapsed + 999UL) / 1000UL);
  if (rem_sec < 1) rem_sec = 1;

  if (rem_sec <= 5) {
    const uint8_t* digit_rows = BIG_DIGITS[rem_sec - 1];
    for (int r = 0; r < 6; ++r) {
      for (int c = 0; c < 5; ++c) {
        if (digit_rows[r] & (1 << (4 - c))) {
          fb_set(4 + c, r, 7);
        }
      }
    }
  } else {
    char buf[4];
    if (rem_sec >= 10) {
      buf[0] = (char)('0' + (rem_sec / 10) % 10);
      buf[1] = (char)('0' + (rem_sec % 10));
      buf[2] = '\0';
      draw_scrolling_text(buf, 3, 1, 7);
    } else {
      buf[0] = (char)('0' + rem_sec);
      buf[1] = '\0';
      draw_scrolling_text(buf, 5, 1, 7);
    }
  }

  // Blinking side dots each half-second to show active countdown timer
  uint8_t pulse = ((cd_elapsed % 1000UL) < 500UL) ? 6 : 2;
  fb_set(1, 2, pulse); fb_set(1, 3, pulse);
  fb_set(11, 2, pulse); fb_set(11, 3, pulse);

  // Bottom 13-LED progress bar shrinking across the countdown window
  int lit = MATRIX_W - (int)((cd_elapsed * MATRIX_W) / cd_total_ms);
  if (lit < 1) lit = 1;
  for (int x = 0; x < lit; ++x) {
    fb_set(x, 7, (x == lit - 1) ? 7 : 4);
  }
}

static void render_unlocked_frame(unsigned long elapsed) {
  fb_clear();
  // Stage 1 (0..640ms): Confidence score bar meter
  if (elapsed < 640UL) {
    int target_cols = 4 + ((match_score_pct * 9) / 100);
    if (target_cols > MATRIX_W) target_cols = MATRIX_W;
    int step_cols = 1 + (int)((elapsed * target_cols) / 640UL);
    if (step_cols > target_cols) step_cols = target_cols;
    for (int x = 0; x < step_cols; ++x) {
      int top_y = 6 - ((x * 6) / MATRIX_W);
      for (int y = 7; y >= top_y; --y) {
        fb_set(x, y, (x == step_cols - 1) ? 7 : 5);
      }
    }
    return;
  }

  // Stage 2 (640..1240ms): Checkmark stroke draws
  if (elapsed < 1240UL) {
    int step = 3 + (int)(((elapsed - 640UL) * 15UL) / 600UL);
    draw_bold_check(step);
    return;
  }

  // Stage 3 (1240..1840ms): Sliding doors open + entry arrow
  if (elapsed < unlock_countdown_start_ms - unlock_scroll_ms) {
    int gap = (int)(((elapsed - 1240UL) * 6UL) / 600UL);
    if (gap > 5) gap = 5;
    draw_sliding_doors(gap, true);
    return;
  }

  // Stage 4: Scrolling user welcome ("OK <NAME>")
  if (elapsed < unlock_countdown_start_ms) {
    unsigned long se = elapsed - (unlock_countdown_start_ms - unlock_scroll_ms);
    int shift = (int)(se / 65UL);
    draw_scrolling_text(welcome_msg, 13 - shift, 1, 7);
    // Subtle pulsing ground line while name scrolls
    for (int x = 0; x < MATRIX_W; ++x) fb_set(x, 7, 2);
    return;
  }

  // Stage 5: Configurable closing countdown + bottom progress bar
  unsigned long cd_elapsed = elapsed - unlock_countdown_start_ms;
  if (cd_elapsed < unlock_countdown_total_ms) {
    render_countdown_frame(cd_elapsed, unlock_countdown_total_ms);
    return;
  }

  // Stage 6 (last 400ms): Sliding doors close back shut
  unsigned long cl_elapsed = cd_elapsed - unlock_countdown_total_ms;
  int gap = 5 - (int)((cl_elapsed * 6UL) / STATE_CLOSE_MS);
  if (gap < 0) gap = 0;
  draw_sliding_doors(gap, false);
}

static void render_denied_frame(unsigned long elapsed) {
  fb_clear();
  // Stage 1 (0..480ms): Padlock rattle/shake left-right
  if (elapsed < 480UL) {
    static const int8_t shake_dx[6] = {-1, 1, -1, 1, -1, 0};
    int idx = (int)(elapsed / 80UL);
    if (idx > 5) idx = 5;
    draw_padlock(shake_dx[idx], 7, 7, 0);
    return;
  }
  // Stage 2 (480..1700ms): Bold X + expanding ripple shockwave strobe
  if (elapsed < 1700UL) {
    int phase = (int)(((elapsed - 480UL) / 140UL) % 4);
    uint8_t x_b = (phase % 2 == 0) ? 7 : 3;
    draw_x_mark(x_b);
    if (phase == 0) {
      for (int y = 0; y < MATRIX_H; ++y) { fb_set(0, y, 7); fb_set(12, y, 7); }
    } else if (phase == 1) {
      for (int x = 0; x < MATRIX_W; ++x) { fb_set(x, 0, 5); fb_set(x, 7, 5); }
      for (int y = 0; y < MATRIX_H; ++y) { fb_set(0, y, 5); fb_set(12, y, 5); }
    } else if (phase == 2) {
      for (int y = 0; y < MATRIX_H; ++y) { fb_set(1, y, 4); fb_set(11, y, 4); }
    }
    return;
  }
  // Stage 3 (1700..DENY_INTRO_MS): Scrolling "DENY" alert text
  if (elapsed < DENY_INTRO_MS) {
    int shift = (int)((elapsed - 1700UL) / 65UL);
    draw_scrolling_text("DENY", 13 - shift, 1, 7);
    for (int x = 0; x < MATRIX_W; ++x) fb_set(x, 7, 2);
    return;
  }
  // Stage 4: 10-second denied lockout countdown (Red light stays ON until finished)
  unsigned long cd_elapsed = elapsed - DENY_INTRO_MS;
  if (cd_elapsed < deny_countdown_total_ms) {
    render_countdown_frame(cd_elapsed, deny_countdown_total_ms);
    return;
  }
  // Stage 5 (last 400ms): Solid locked padlock before returning to standby blink
  draw_padlock(0, 7, 7, 1);
}

static void render_wait_frame(unsigned long elapsed) {
  fb_clear();
  int ring = (int)((elapsed / 150UL) % 4);
  if (ring == 0) {
    fb_set(6, 3, 7); fb_set(6, 4, 7);
  } else if (ring == 1) {
    for (int x = 5; x <= 7; ++x) { fb_set(x, 2, 6); fb_set(x, 5, 6); }
    fb_set(4, 3, 6); fb_set(8, 3, 6); fb_set(4, 4, 6); fb_set(8, 4, 6);
    fb_set(6, 3, 2); fb_set(6, 4, 2);
  } else if (ring == 2) {
    for (int x = 5; x <= 7; ++x) { fb_set(x, 1, 7); fb_set(x, 6, 7); }
    fb_set(4, 2, 7); fb_set(8, 2, 7); fb_set(3, 3, 7); fb_set(9, 3, 7);
    fb_set(3, 4, 7); fb_set(9, 4, 7); fb_set(4, 5, 7); fb_set(8, 5, 7);
  } else {
    for (int x = 4; x <= 8; ++x) { fb_set(x, 0, 5); fb_set(x, 7, 5); }
    for (int y = 2; y <= 5; ++y) { fb_set(2, y, 5); fb_set(10, y, 5); }
    fb_set(3, 1, 5); fb_set(9, 1, 5); fb_set(3, 6, 5); fb_set(9, 6, 5);
  }
}

static void render_capture_flash(unsigned long remaining) {
  fb_clear();
  if (remaining > 650UL) remaining = 650UL;
  unsigned long elapsed = 650UL - remaining;
  if (elapsed < 180UL) {
    for (int y = 0; y < MATRIX_H; ++y)
      for (int x = 0; x < MATRIX_W; ++x) fb_set(x, y, 7);
  } else if (elapsed < 420UL) {
    for (int x = 3; x <= 9; ++x) { fb_set(x, 1, 7); fb_set(x, 6, 7); }
    for (int y = 1; y <= 6; ++y) { fb_set(3, y, 7); fb_set(9, y, 7); }
    fb_set(6, 3, 7); fb_set(6, 4, 7);
  } else {
    for (int x = 5; x <= 7; ++x) { fb_set(x, 2, 5); fb_set(x, 5, 5); }
    fb_set(4, 3, 5); fb_set(8, 3, 5); fb_set(4, 4, 5); fb_set(8, 4, 5);
  }
}

static void apply_hw_outputs(GateVisualState st, bool standby_blue_on = true) {
  if (st == STATE_UNLOCKED) {
    write_lock_pin(true);
    set_rgb(false, true, false);  // Green
  } else if (st == STATE_DENIED) {
    write_lock_pin(false);
    set_rgb(true, false, false);  // Red
  } else if (st == STATE_PROXIMITY_WAIT) {
    write_lock_pin(false);
    set_rgb(true, true, false);   // Amber
  } else {
    write_lock_pin(false);
    set_rgb(false, false, standby_blue_on);  // Blinking Blue standby
  }
}

static void prepare_welcome_banner(const String& user_name) {
  char clean[16];
  size_t out = 0;
  for (size_t i = 0; i < user_name.length() && out < 14; ++i) {
    char c = user_name.charAt(i);
    if (is_allowed_banner_char(c)) {
      clean[out++] = to_upper_ascii(c);
    }
  }
  while (out > 0 && clean[out - 1] == ' ') out--;
  clean[out] = '\0';

  const char* prefix = "OK ";
  size_t idx = 0;
  for (size_t i = 0; prefix[i] != '\0' && idx < sizeof(welcome_msg) - 1; ++i) {
    welcome_msg[idx++] = prefix[i];
  }
  const char* body = (out == 0) ? "ACCESS" : clean;
  for (size_t i = 0; body[i] != '\0' && idx < sizeof(welcome_msg) - 1; ++i) {
    welcome_msg[idx++] = body[i];
  }
  welcome_msg[idx] = '\0';

  welcome_scroll_width = measure_text_px(welcome_msg);
  // Pre-countdown stages: 640ms score + 600ms check + 600ms open = 1840ms + scroll
  unsigned long scroll_ms = (unsigned long)(welcome_scroll_width + MATRIX_W) * 65UL;
  if (scroll_ms < 1400UL) scroll_ms = 1400UL;
  unlock_scroll_ms = scroll_ms;
  unlock_countdown_start_ms = 1840UL + unlock_scroll_ms;
  unlock_countdown_total_ms = COUNTDOWN_TOTAL_MS;
  unlock_total_ms = unlock_countdown_start_ms + unlock_countdown_total_ms + STATE_CLOSE_MS;
}

// --- RPC Handlers ---

String set_match_score(int score_pct) {
  k_mutex_lock(&state_mtx, K_FOREVER);
  if (score_pct < 0) score_pct = 0;
  if (score_pct > 100) score_pct = 100;
  match_score_pct = score_pct;
  k_mutex_unlock(&state_mtx);
  return "OK";
}

String set_camera_paused(int paused) {
  k_mutex_lock(&state_mtx, K_FOREVER);
  camera_paused = (paused != 0);
  last_render_ms = 0;
  k_mutex_unlock(&state_mtx);
  return camera_paused ? "PAUSED" : "ACTIVE";
}

String flash_capture() {
  k_mutex_lock(&state_mtx, K_FOREVER);
  capture_active = true;
  capture_until_ms = millis() + 650UL;
  last_render_ms = 0;
  k_mutex_unlock(&state_mtx);
  return "FLASH";
}

String unlock_door(String user_name, int duration_ms) {
  k_mutex_lock(&state_mtx, K_FOREVER);
  prepare_welcome_banner(user_name);
  unsigned long hold_ms = COUNTDOWN_TOTAL_MS;
  if (duration_ms > 0) {
    unsigned long req = (unsigned long)duration_ms;
    unsigned long overhead = unlock_countdown_start_ms + STATE_CLOSE_MS;
    if (req > overhead) {
      hold_ms = req - overhead;
    } else if (req >= 1000UL) {
      hold_ms = req;
    }
  }
  if (hold_ms < 1000UL) hold_ms = 1000UL;
  if (hold_ms > 15000UL) hold_ms = 15000UL;
  unlock_countdown_total_ms = hold_ms;
  unlock_total_ms = unlock_countdown_start_ms + unlock_countdown_total_ms + STATE_CLOSE_MS;

  current_state = STATE_UNLOCKED;
  last_hw_state = (GateVisualState)-1;
  state_started_ms = millis();
  last_render_ms = 0;
  digitalWrite(BUZZER_PIN, HIGH);
  buzzer_active = true;
  buzzer_until_ms = state_started_ms + 180UL;
  k_mutex_unlock(&state_mtx);
  return "OK";
}

String deny_access() {
  k_mutex_lock(&state_mtx, K_FOREVER);
  if (current_state != STATE_UNLOCKED) {
    unsigned long now = millis();
    current_state = STATE_DENIED;
    last_hw_state = (GateVisualState)-1;
    state_started_ms = now;
    deny_countdown_total_ms = COUNTDOWN_TOTAL_MS;
    deny_total_ms = DENY_INTRO_MS + deny_countdown_total_ms + STATE_CLOSE_MS;
    last_render_ms = 0;
    digitalWrite(BUZZER_PIN, HIGH);
    buzzer_active = true;
    buzzer_until_ms = now + 450UL;
  }
  k_mutex_unlock(&state_mtx);
  return "DENIED";
}

static String enter_proximity_wait(unsigned long duration_ms) {
  k_mutex_lock(&state_mtx, K_FOREVER);
  if (current_state != STATE_UNLOCKED && current_state != STATE_DENIED) {
    unsigned long now = millis();
    unsigned long clamped = duration_ms;
    if (clamped < 5000UL) clamped = 5000UL;
    if (clamped > 125000UL) clamped = 125000UL;
    if (current_state != STATE_PROXIMITY_WAIT) {
      current_state = STATE_PROXIMITY_WAIT;
      last_hw_state = (GateVisualState)-1;
      last_render_ms = 0;
    }
    state_started_ms = now;
    wait_total_ms = clamped;
  }
  k_mutex_unlock(&state_mtx);
  return "WAIT_PROXIMITY";
}

String proximity_wait() {
  return enter_proximity_wait(32000UL);
}

String proximity_wait_ms(int duration_ms) {
  unsigned long req = (duration_ms > 0) ? (unsigned long)duration_ms : 32000UL;
  return enter_proximity_wait(req);
}

String lock_now() {
  k_mutex_lock(&state_mtx, K_FOREVER);
  current_state = STATE_LOCKED;
  last_hw_state = (GateVisualState)-1;
  state_started_ms = millis();
  last_render_ms = 0;
  k_mutex_unlock(&state_mtx);
  return "LOCKED";
}

String get_lock_status() {
  k_mutex_lock(&state_mtx, K_FOREVER);
  GateVisualState st = current_state;
  k_mutex_unlock(&state_mtx);
  if (st == STATE_UNLOCKED) return "UNLOCKED";
  if (st == STATE_DENIED) return "DENIED";
  if (st == STATE_PROXIMITY_WAIT) return "WAIT_PROXIMITY";
  return "LOCKED";
}

String get_gate_phase() {
  k_mutex_lock(&state_mtx, K_FOREVER);
  unsigned long now = millis();
  if (current_state == STATE_UNLOCKED) {
    unsigned long elapsed = now - state_started_ms;
    if (elapsed < unlock_countdown_start_ms) {
      k_mutex_unlock(&state_mtx);
      return "ANIMATING";
    }
    unsigned long cd_elapsed = elapsed - unlock_countdown_start_ms;
    if (cd_elapsed < unlock_countdown_total_ms) {
      int rem_sec = (int)((unlock_countdown_total_ms - cd_elapsed + 999UL) / 1000UL);
      if (rem_sec < 1) rem_sec = 1;
      k_mutex_unlock(&state_mtx);
      return String("COUNTDOWN:") + String(rem_sec);
    }
    k_mutex_unlock(&state_mtx);
    return "CLOSING";
  }
  if (current_state == STATE_DENIED) {
    unsigned long elapsed = now - state_started_ms;
    if (elapsed < DENY_INTRO_MS) {
      k_mutex_unlock(&state_mtx);
      return "DENIED_ANIMATING";
    }
    unsigned long cd_elapsed = elapsed - DENY_INTRO_MS;
    if (cd_elapsed < deny_countdown_total_ms) {
      int rem_sec = (int)((deny_countdown_total_ms - cd_elapsed + 999UL) / 1000UL);
      if (rem_sec < 1) rem_sec = 1;
      k_mutex_unlock(&state_mtx);
      return String("DENIED_COUNTDOWN:") + String(rem_sec);
    }
    k_mutex_unlock(&state_mtx);
    return "DENIED_CLOSING";
  }
  GateVisualState st = current_state;
  bool paused = camera_paused;
  k_mutex_unlock(&state_mtx);
  if (st == STATE_PROXIMITY_WAIT) return "WAIT_PROXIMITY";
  return paused ? "PAUSED" : "LOCKED";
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
  apply_hw_outputs(STATE_LOCKED);
  last_hw_state = STATE_LOCKED;

  Bridge.begin();
  Bridge.provide("unlock_door", unlock_door);
  Bridge.provide("deny_access", deny_access);
  Bridge.provide("proximity_wait", proximity_wait);
  Bridge.provide("proximity_wait_ms", proximity_wait_ms);
  Bridge.provide("lock_now", lock_now);
  Bridge.provide("get_lock_status", get_lock_status);
  Bridge.provide("get_gate_phase", get_gate_phase);
  Bridge.provide("set_match_score", set_match_score);
  Bridge.provide("set_camera_paused", set_camera_paused);
  Bridge.provide("flash_capture", flash_capture);
}

void loop() {
  k_mutex_lock(&state_mtx, K_FOREVER);
  unsigned long now = millis();
  if (buzzer_active && (long)(now - buzzer_until_ms) >= 0) {
    digitalWrite(BUZZER_PIN, LOW);
    buzzer_active = false;
  }

  if (capture_active && (long)(capture_until_ms - now) <= 0) {
    capture_active = false;
  }

  if (current_state == STATE_UNLOCKED && (unsigned long)(now - state_started_ms) >= unlock_total_ms) {
    current_state = STATE_LOCKED;
    last_hw_state = (GateVisualState)-1;
  } else if (current_state == STATE_DENIED && (unsigned long)(now - state_started_ms) >= deny_total_ms) {
    current_state = STATE_LOCKED;
    last_hw_state = (GateVisualState)-1;
  } else if (current_state == STATE_PROXIMITY_WAIT && (unsigned long)(now - state_started_ms) >= wait_total_ms) {
    current_state = STATE_LOCKED;
    last_hw_state = (GateVisualState)-1;
  }

  bool standby_blue_on = (current_state == STATE_LOCKED)
    ? (((now / STANDBY_BLINK_HALF_MS) % 2UL) == 0UL)
    : true;
  if (last_hw_state != current_state || (current_state == STATE_LOCKED && standby_blue_on != last_standby_blue_on)) {
    last_hw_state = current_state;
    last_standby_blue_on = standby_blue_on;
    apply_hw_outputs(current_state, standby_blue_on);
  }

  if (last_render_ms == 0 || (unsigned long)(now - last_render_ms) >= 55UL) {
    last_render_ms = now;
    if (capture_active) {
      render_capture_flash(capture_until_ms - now);
    } else if (current_state == STATE_UNLOCKED) {
      render_unlocked_frame(now - state_started_ms);
    } else if (current_state == STATE_DENIED) {
      render_denied_frame(now - state_started_ms);
    } else if (current_state == STATE_PROXIMITY_WAIT) {
      render_wait_frame(now - state_started_ms);
    } else {
      render_standby_frame(now);
    }
    matrix.draw(fb);
  }
  k_mutex_unlock(&state_mtx);

  delay(20);
}
