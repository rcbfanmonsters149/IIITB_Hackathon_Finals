#!/usr/bin/env python3
"""Debian host BLE scanner daemon for Arduino UNO Q Phase 2 proximity detection.

Runs directly on the UNO Q Debian Linux host (outside the App Lab Docker container)
so it can access the onboard WCBN3536A Bluetooth 5.1 adapter (`hci0`) via BlueZ/bleak,
and forwards raw BLE advertisements to the App Lab container on port 7000.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# Allow bundling dependencies locally inside host/.site when pip/sudo is unavailable on UNO Q
_LOCAL_SITE = Path(__file__).resolve().parent / ".site"
if _LOCAL_SITE.is_dir() and str(_LOCAL_SITE) not in sys.path:
    sys.path.insert(0, str(_LOCAL_SITE))

DEFAULT_GATE_URL = os.getenv("GATE_URL", "http://127.0.0.1:7000")
DEFAULT_SERVICE_UUID = os.getenv(
    "GATE_BLE_SERVICE_UUID",
    "6e400001-b5a3-f393-e0a9-e50e24dcca9e",
).lower()
APP_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SECRET_FILE = APP_ROOT / "data" / ".ble_bridge_secret"


def load_bridge_secret(explicit_secret: str | None, secret_file: Path) -> str:
    if explicit_secret and explicit_secret.strip():
        return explicit_secret.strip()
    env_secret = os.getenv("GATE_BLE_BRIDGE_SECRET", "").strip()
    if env_secret:
        return env_secret
    if secret_file.exists():
        val = secret_file.read_text(encoding="utf-8").strip()
        if val:
            return val
    raise RuntimeError(
        f"BLE bridge secret not found. Start the UNO Q Gate app once so {secret_file} is created, "
        "or pass --secret / GATE_BLE_BRIDGE_SECRET."
    )


def post_json(url: str, payload: dict, secret: str, timeout: float = 2.0) -> tuple[dict | None, int | None]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-BLE-Bridge-Secret": secret,
        },
    )
    ctx = None
    if url.startswith("https://127.0.0.1") or url.startswith("https://localhost"):
        ctx = ssl._create_unverified_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            return (json.loads(raw) if raw else {}), int(resp.status)
    except urllib.error.HTTPError as exc:
        print(f"[host_ble_scanner] POST {url} HTTP {exc.code}: {exc.reason}", file=sys.stderr, flush=True)
        return None, int(exc.code)
    except Exception as exc:
        print(f"[host_ble_scanner] POST {url} failed: {exc}", file=sys.stderr, flush=True)
        return None, None


async def run_scanner(
    gate_url: str,
    secret: str,
    adapter: str,
    service_uuid: str,
    scan_all: bool,
    min_interval_sec: float,
    heartbeat_sec: float,
    secret_file: Path | None = None,
    explicit_secret: str | None = None,
) -> None:
    base = gate_url.rstrip("/")
    sighting_url = f"{base}/api/ble/sighting"
    heartbeat_url = f"{base}/api/ble/heartbeat"
    active_secret = {"val": secret}

    def maybe_reload_secret(status_code: int | None) -> None:
        if status_code == 401 and secret_file is not None and not explicit_secret:
            try:
                refreshed = load_bridge_secret(None, secret_file)
                if refreshed != active_secret["val"]:
                    active_secret["val"] = refreshed
                    print("[host_ble_scanner] Reloaded updated .ble_bridge_secret after 401.", flush=True)
            except Exception:
                pass

    last_sent: dict[str, float] = {}
    queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=256)
    stop_event = asyncio.Event()

    def on_detect(device, adv_data) -> None:
        uuids = [u.lower() for u in (getattr(adv_data, "service_uuids", None) or [])]
        svc_data = {
            k.lower(): bytes(v).hex()
            for k, v in (getattr(adv_data, "service_data", None) or {}).items()
        }
        mfg_data = {
            str(k): bytes(v).hex()
            for k, v in (getattr(adv_data, "manufacturer_data", None) or {}).items()
        }
        local_name = getattr(adv_data, "local_name", None) or getattr(device, "name", None)
        if not scan_all:
            has_ag_name = str(local_name or "").strip().upper().startswith("AG:")
            has_target_uuid = (
                service_uuid in uuids
                or service_uuid in svc_data
                or bool(mfg_data)
                or has_ag_name
            )
            if not has_target_uuid:
                return

        addr = str(getattr(device, "address", "") or "").upper()
        now = time.monotonic()
        if addr and (now - last_sent.get(addr, 0.0)) < min_interval_sec:
            return
        if len(last_sent) > 2048:
            cutoff = now - max(60.0, min_interval_sec * 10.0)
            for old_addr in [k for k, ts in last_sent.items() if ts < cutoff]:
                del last_sent[old_addr]
        if addr:
            last_sent[addr] = now

        rssi = getattr(adv_data, "rssi", None)
        if rssi is None:
            rssi = getattr(device, "rssi", None)
        if rssi is None:
            return

        payload = {
            "address": addr,
            "local_name": local_name,
            "rssi": int(rssi),
            "service_uuids": uuids,
            "service_data_hex": svc_data,
            "manufacturer_data_hex": mfg_data,
            "adapter": adapter,
        }
        try:
            queue.put_nowait(payload)
        except asyncio.QueueFull:
            pass

    async def poster_loop() -> None:
        while not stop_event.is_set():
            try:
                item = await asyncio.wait_for(queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue
            try:
                res, status_code = await asyncio.to_thread(
                    post_json, sighting_url, item, active_secret["val"]
                )
                maybe_reload_secret(status_code)
                if res and res.get("authorized"):
                    print(
                        f"[BLE OK] user={res.get('name')} method={res.get('auth_method')} "
                        f"rssi={res.get('smooth_rssi')}dBm dist={res.get('distance_m')}m",
                        flush=True,
                    )
            except Exception as exc:
                print(f"[host_ble_scanner] poster_loop error: {exc}", file=sys.stderr, flush=True)

    async def heartbeat_loop() -> None:
        while not stop_event.is_set():
            try:
                _res, status_code = await asyncio.to_thread(
                    post_json,
                    heartbeat_url,
                    {"adapter": adapter, "host_lan_ip": _detect_host_lan_ipv4()},
                    active_secret["val"],
                )
                maybe_reload_secret(status_code)
            except Exception as exc:
                print(f"[host_ble_scanner] heartbeat_loop error: {exc}", file=sys.stderr, flush=True)
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=heartbeat_sec)
            except asyncio.TimeoutError:
                pass

    def handle_signal(*_args) -> None:
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            asyncio.get_running_loop().add_signal_handler(sig, handle_signal)
        except NotImplementedError:
            pass

    try:
        from bleak import BleakScanner
    except ImportError as exc:  # pragma: no cover - runtime dependency on UNO Q host
        print(
            "Missing 'bleak' package. Install on UNO Q Debian host with:\n"
            "  pip install bleak",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc

    scanner_kwargs: dict = {"detection_callback": on_detect}
    if adapter:
        scanner_kwargs["adapter"] = adapter

    print(
        f"[host_ble_scanner] Starting BLE scan on {adapter} -> {sighting_url} "
        f"(service_uuid={service_uuid}, scan_all={scan_all})"
    )
    poster_task = asyncio.create_task(poster_loop())
    hb_task = asyncio.create_task(heartbeat_loop())
    try:
        while not stop_event.is_set():
            try:
                async with BleakScanner(**scanner_kwargs):
                    await stop_event.wait()
            except Exception as exc:
                if stop_event.is_set():
                    break
                print(
                    f"[host_ble_scanner] BleakScanner ({adapter}) error: {exc}; retrying in 3s...",
                    file=sys.stderr,
                    flush=True,
                )
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=3.0)
                except asyncio.TimeoutError:
                    pass
    finally:
        stop_event.set()
        await asyncio.gather(poster_task, hb_task, return_exceptions=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="UNO Q Debian Host BLE Proximity Scanner")
    parser.add_argument("--gate-url", default=DEFAULT_GATE_URL, help="App Lab FastAPI URL")
    parser.add_argument("--secret", default=None, help="Shared X-BLE-Bridge-Secret")
    parser.add_argument(
        "--secret-file",
        type=Path,
        default=DEFAULT_SECRET_FILE,
        help="Path to data/.ble_bridge_secret",
    )
    parser.add_argument("--adapter", default="hci0", help="Linux BlueZ adapter (default: hci0)")
    parser.add_argument("--service-uuid", default=DEFAULT_SERVICE_UUID, help="Target BLE Service UUID")
    parser.add_argument(
        "--all-devices",
        action="store_true",
        help="Forward all BLE advertisements (use when matching static MAC tags without custom UUID)",
    )
    parser.add_argument("--min-interval", type=float, default=0.25, help="Min seconds between posts per MAC")
    parser.add_argument("--heartbeat-sec", type=float, default=5.0, help="Scanner heartbeat interval")
    return parser.parse_args()


def _detect_host_lan_ipv4() -> str | None:
    """Return Debian host's primary non-loopback LAN IPv4 (for Docker bridge QR URL resolution)."""
    import socket

    for probe_ip in ("8.8.8.8", "192.168.137.1", "10.0.0.1", "192.168.1.1"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(0.2)
                sock.connect((probe_ip, 80))
                ip = sock.getsockname()[0]
                if ip and not ip.startswith("127."):
                    return ip
        except OSError:
            continue
    return None


def main() -> None:
    args = parse_args()
    while True:
        try:
            secret = load_bridge_secret(args.secret, args.secret_file)
            break
        except RuntimeError as exc:
            print(f"[host_ble_scanner] Waiting for secret: {exc}", file=sys.stderr)
            time.sleep(3.0)

    asyncio.run(
        run_scanner(
            gate_url=args.gate_url,
            secret=secret,
            adapter=args.adapter,
            service_uuid=args.service_uuid.lower(),
            scan_all=args.all_devices,
            min_interval_sec=max(0.05, args.min_interval),
            heartbeat_sec=max(2.0, args.heartbeat_sec),
            secret_file=args.secret_file,
            explicit_secret=args.secret,
        )
    )


if __name__ == "__main__":
    main()
