#!/usr/bin/env python3
"""
JetBlack Victory power -> WLED color zones (interactive console edition).

All settings live in a .env file next to this script. Copy .env.example to
.env and edit it. No .env? Built-in defaults are used.

Connection modes (MODE in .env, or --mode):
  usb   - ANT+ USB stick          pip install openant
  ble   - Bluetooth LE            pip install bleak
  wifi  - WiFi (Direct Connect)   pip install zeroconf
  sim   - Fake power, no trainer  (tests your WLED + colors only)
All modes also need:              pip install requests

Light modes (LIGHT_MODE in .env, or --light-mode):
  zones6  - classic Z1-Z6+ power zones (6 colors)
  simple4 - Sleep (grey) + 4 color ranges: blue, yellow, orange, red

Examples:
  python power_to_wled_app.py
  python power_to_wled_app.py --mode sim
  python power_to_wled_app.py --mode sim --light-mode simple4
  python power_to_wled_app.py --env-file ~/other-settings.env
"""

import argparse
import asyncio
import random
import re
import socket
import struct
import threading
import time
from datetime import datetime
from pathlib import Path

import requests

# ======================= BUILT-IN DEFAULTS ============================
# Don't edit these. Put your settings in the .env file instead; anything
# not set there falls back to the value below.
MODE = "wifi"                     # "usb" | "ble" | "wifi" | "sim"
LIGHT_MODE = "zones6"             # "zones6" | "simple4"

WLED_TARGET = "wled.local"        # IP, hostname, or full URL
VERIFY_TLS = True                 # False only for a self-signed certificate

FTP = 200                         # your FTP in watts
TRANSITION_SECONDS = 1.0          # fade time between colors
SMOOTHING_SECONDS = 3             # average power over this window
HOLD_SECONDS = 2                  # new zone must persist this long

STATUS_INTERVAL = 2               # seconds between live status lines (0 = off)
NO_DATA_WARN_SECONDS = 10         # warn if no power data for this long
STARTUP_COLOR_TEST = True         # flash each color once at startup
SIM_STEP_SECONDS = 8              # sim mode: seconds per power step

# zones6: (upper bound as a fraction of FTP, (R, G, B), label)
ZONES = [
    (0.55, (128, 128, 128), "Z1 Recovery"),
    (0.75, (0, 80, 255),    "Z2 Endurance"),
    (0.90, (0, 200, 0),     "Z3 Tempo"),
    (1.05, (255, 220, 0),   "Z4 Threshold"),
    (1.20, (255, 110, 0),   "Z5 VO2max"),
    (float("inf"), (255, 0, 0), "Z6+ Anaerobic"),
]

# simple4: Sleep = no power AND no cadence for SLEEP_AFTER_SECONDS
SLEEP_COLOR = (128, 128, 128)
SLEEP_AFTER_SECONDS = 30
SIMPLE_ZONES = [
    (0.65, (0, 80, 255),    "S1 Easy (blue)"),
    (0.90, (255, 220, 0),   "S2 Steady (yellow)"),
    (1.10, (255, 110, 0),   "S3 Hard (orange)"),
    (float("inf"), (255, 0, 0), "S4 Max (red)"),
]

BLE_NAME_CONTAINS = "victory"     # BLE mode: match on the Bluetooth name
TRAINER_IP = None                 # WiFi mode: set to skip mDNS discovery
TRAINER_PORT = 36866              # WiFi mode: usual DirCon port
WIFI_NAME_CONTAINS = "victory"    # WiFi mode: mDNS name filter
# ======================================================================

KNOWN_KEYS = {
    "MODE", "LIGHT_MODE", "WLED_TARGET", "VERIFY_TLS", "FTP",
    "TRANSITION_SECONDS", "SMOOTHING_SECONDS", "HOLD_SECONDS",
    "STATUS_INTERVAL", "NO_DATA_WARN_SECONDS", "STARTUP_COLOR_TEST",
    "SIM_STEP_SECONDS", "ZONES", "SLEEP_COLOR", "SLEEP_AFTER_SECONDS",
    "SIMPLE_ZONES", "BLE_NAME_CONTAINS", "TRAINER_IP", "TRAINER_PORT",
    "WIFI_NAME_CONTAINS",
}


# ------------------------------ Logging -------------------------------

def log(level, msg):
    print(f"[{datetime.now():%H:%M:%S}] {level:<5} {msg}", flush=True)


# ---------------------------- .env handling ---------------------------

def die(msg):
    log("ERROR", f"Config error: {msg}")
    log("HINT", "Fix the value in your .env file (compare with .env.example).")
    raise SystemExit(1)


def load_env(path):
    """Minimal .env parser: KEY=VALUE, # comments, optional quotes."""
    env = {}
    for n, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            log("WARN", f"{path.name} line {n}: no '=' found, skipping")
            continue
        key, val = line.split("=", 1)
        key, val = key.strip(), val.strip()
        if len(val) >= 2 and val[0] in "\"'" and val[-1] == val[0]:
            val = val[1:-1]                      # quoted: keep everything inside
        else:
            val = re.split(r"\s+#", val, maxsplit=1)[0].strip()  # strip inline comment
        env[key] = val
    return env


def env_str(env, key, default):
    return env[key] if key in env else default


def env_choice(env, key, default, choices):
    val = env_str(env, key, default).strip().lower()
    if val not in choices:
        die(f'{key} must be one of {", ".join(choices)} (got "{val}")')
    return val


def env_bool(env, key, default):
    if key not in env:
        return default
    val = env[key].strip().lower()
    if val in ("1", "true", "yes", "on"):
        return True
    if val in ("0", "false", "no", "off"):
        return False
    die(f'{key} must be true or false (got "{env[key]}")')


def env_num(env, key, default, cast, minimum=None):
    if key not in env:
        return default
    try:
        val = cast(env[key].strip())
    except ValueError:
        die(f'{key} must be a number (got "{env[key]}")')
    if minimum is not None and val < minimum:
        die(f"{key} must be at least {minimum} (got {val})")
    return val


def parse_color(text, key):
    try:
        parts = [int(p) for p in text.split(",")]
    except ValueError:
        parts = []
    if len(parts) != 3 or any(not 0 <= p <= 255 for p in parts):
        die(f'{key}: color must be "R,G,B" with values 0-255 (got "{text}")')
    return tuple(parts)


def env_color(env, key, default):
    return parse_color(env[key], key) if key in env else default


def env_zones(env, key, default):
    """Format: limit|R,G,B|label; limit|R,G,B|label; ... (last limit is inf)"""
    if key not in env:
        return default
    out = []
    for part in env[key].split(";"):
        part = part.strip()
        if not part:
            continue
        bits = [b.strip() for b in part.split("|")]
        if len(bits) != 3:
            die(f'{key}: each entry must be "limit|R,G,B|label" (got "{part}")')
        try:
            limit = float(bits[0])
        except ValueError:
            die(f'{key}: limit must be a number or inf (got "{bits[0]}")')
        out.append((limit, parse_color(bits[1], key), bits[2]))
    if not out:
        die(f"{key} is empty")
    if any(out[i][0] >= out[i + 1][0] for i in range(len(out) - 1)):
        die(f"{key}: limits must be in increasing order")
    if out[-1][0] != float("inf"):
        die(f"{key}: the last entry's limit must be inf")
    return out


def apply_env(path):
    """Load settings from the .env file and overwrite the built-in defaults."""
    g = globals()
    if not path.exists():
        log("INFO", f"No .env file at {path}; using built-in defaults. "
                    f"Copy .env.example to .env to customize.")
        return
    env = load_env(path)
    for k in sorted(set(env) - KNOWN_KEYS):
        log("WARN", f"Unknown setting '{k}' in {path.name} (typo?). Ignored.")

    g["MODE"] = env_choice(env, "MODE", MODE, ("usb", "ble", "wifi", "sim"))
    g["LIGHT_MODE"] = env_choice(env, "LIGHT_MODE", LIGHT_MODE, ("zones6", "simple4"))
    g["WLED_TARGET"] = env_str(env, "WLED_TARGET", WLED_TARGET).strip()
    if not g["WLED_TARGET"]:
        die("WLED_TARGET is empty")
    g["VERIFY_TLS"] = env_bool(env, "VERIFY_TLS", VERIFY_TLS)

    g["FTP"] = env_num(env, "FTP", FTP, int, minimum=1)
    g["TRANSITION_SECONDS"] = env_num(env, "TRANSITION_SECONDS", TRANSITION_SECONDS, float, 0)
    g["SMOOTHING_SECONDS"] = env_num(env, "SMOOTHING_SECONDS", SMOOTHING_SECONDS, float, 0.25)
    g["HOLD_SECONDS"] = env_num(env, "HOLD_SECONDS", HOLD_SECONDS, float, 0)
    g["STATUS_INTERVAL"] = env_num(env, "STATUS_INTERVAL", STATUS_INTERVAL, float, 0)
    g["NO_DATA_WARN_SECONDS"] = env_num(env, "NO_DATA_WARN_SECONDS", NO_DATA_WARN_SECONDS, float, 1)
    g["STARTUP_COLOR_TEST"] = env_bool(env, "STARTUP_COLOR_TEST", STARTUP_COLOR_TEST)
    g["SIM_STEP_SECONDS"] = env_num(env, "SIM_STEP_SECONDS", SIM_STEP_SECONDS, float, 1)

    g["ZONES"] = env_zones(env, "ZONES", ZONES)
    g["SIMPLE_ZONES"] = env_zones(env, "SIMPLE_ZONES", SIMPLE_ZONES)
    g["SLEEP_COLOR"] = env_color(env, "SLEEP_COLOR", SLEEP_COLOR)
    g["SLEEP_AFTER_SECONDS"] = env_num(env, "SLEEP_AFTER_SECONDS", SLEEP_AFTER_SECONDS, float, 1)

    g["BLE_NAME_CONTAINS"] = env_str(env, "BLE_NAME_CONTAINS", BLE_NAME_CONTAINS).strip().lower()
    g["TRAINER_IP"] = env_str(env, "TRAINER_IP", TRAINER_IP or "").strip() or None
    g["TRAINER_PORT"] = env_num(env, "TRAINER_PORT", TRAINER_PORT, int, 1)
    g["WIFI_NAME_CONTAINS"] = env_str(env, "WIFI_NAME_CONTAINS", WIFI_NAME_CONTAINS).strip().lower()

    log("OK", f"Loaded settings from {path}")


# --------------------------- Shared plumbing --------------------------

samples = []
lock = threading.Lock()
state = {"first_data": True, "last_data": 0.0, "last_active": None,
         "wled_ok": None, "wled_err_logged": 0.0, "current_zone": None}


def record_power(watts, cadence=None):
    """Store a power reading. 'cadence' (rpm) is optional, used for sleep logic."""
    now = time.time()
    if state["first_data"]:
        log("OK", f"Receiving power data (first reading: {watts} W)")
        state["first_data"] = False
    state["last_data"] = now
    # Any power or any pedaling counts as "active" (resets the sleep timer)
    if watts > 0 or (cadence is not None and cadence > 0):
        state["last_active"] = now
    with lock:
        samples.append((now, watts))


def current_avg():
    """Average power over the smoothing window, or None if no fresh data."""
    cutoff = time.time() - SMOOTHING_SECONDS
    with lock:
        while samples and samples[0][0] < cutoff:
            samples.pop(0)
        if not samples:
            return None
        return sum(w for _, w in samples) / len(samples)


def reset_data_state():
    state["first_data"] = True
    state["last_data"] = 0.0


def wled_base(target):
    t = target.strip().rstrip("/")
    if not t.lower().startswith(("http://", "https://")):
        t = "http://" + t
    if t.endswith("/json/state"):
        t = t[: -len("/json/state")]
    return t


def wled_state_url():
    return wled_base(WLED_TARGET) + "/json/state"


# --------------------------- Light-mode logic -------------------------

def _lookup(table, watts):
    for upper, color, label in table:
        if watts <= upper * FTP:
            return color, label
    return table[-1][1], table[-1][2]


def zone_for(watts):
    return _lookup(ZONES, watts)


def is_sleeping():
    la = state["last_active"]
    return la is None or (time.time() - la) >= SLEEP_AFTER_SECONDS


def evaluate(avg):
    """Return (color, label) for the current moment, or None to keep as-is."""
    if LIGHT_MODE == "simple4":
        if is_sleeping():
            return SLEEP_COLOR, "Sleep"
        if avg is None:
            return None            # brief data gap while active: keep current color
        return _lookup(SIMPLE_ZONES, avg)
    if avg is None:
        return None
    return zone_for(avg)


def active_palette():
    if LIGHT_MODE == "simple4":
        return [(SLEEP_COLOR, "Sleep")] + [(c, l) for _, c, l in SIMPLE_ZONES]
    return [(c, l) for _, c, l in ZONES]


def describe_zones():
    def fmt(table):
        return ", ".join(
            f"{label} <= {('%.0f' % (u * FTP)) + ' W' if u != float('inf') else 'above'}"
            for u, _, label in table)
    if LIGHT_MODE == "simple4":
        return (f"Sleep = no pedaling for {SLEEP_AFTER_SECONDS:g}s; "
                + fmt(SIMPLE_ZONES))
    return fmt(ZONES)


# ------------------------------- WLED ---------------------------------

def explain_wled_error(e):
    msg = str(e)
    if isinstance(e, requests.exceptions.SSLError):
        return ("TLS/certificate problem. If WLED uses a self-signed cert, set "
                "VERIFY_TLS=false in .env. If it is plain http, use http:// in "
                "WLED_TARGET.")
    if isinstance(e, requests.exceptions.Timeout):
        return ("Timed out. Check WLED is powered on and on the same network "
                "(or that your proxy/DNS name points at it).")
    if isinstance(e, requests.exceptions.ConnectionError):
        if any(s in msg for s in ("getaddrinfo", "Name or service", "Name resolution",
                                  "nodename", "Failed to resolve")):
            return ("Could not resolve the hostname. Check the spelling, or try the "
                    "WLED's IP address instead.")
        return ("Could not connect. Check the address/port, that WLED is on, and "
                "whether you need http:// vs https://.")
    return "Check WLED_TARGET in .env and that WLED is reachable from this computer."


def check_wled():
    base = wled_base(WLED_TARGET)
    log("INFO", f"Checking WLED at {base} ...")
    try:
        r = requests.get(base + "/json/info", timeout=5, verify=VERIFY_TLS)
        r.raise_for_status()
        info = r.json()
        leds = info.get("leds", {}).get("count", "?")
        log("OK", f"WLED reachable: '{info.get('name', '?')}' "
                  f"v{info.get('ver', '?')}, {leds} LEDs")
        state["wled_ok"] = True
        return True
    except requests.RequestException as e:
        log("ERROR", f"Cannot reach WLED: {e.__class__.__name__}: {e}")
        log("HINT", explain_wled_error(e))
    except ValueError:
        log("ERROR", "Got a reply, but it wasn't WLED JSON. Is this URL really your "
                     "WLED (not a login page or proxy error page)?")
    state["wled_ok"] = False
    return False


def set_wled(color):
    payload = {
        "on": True,
        "transition": int(TRANSITION_SECONDS * 10),  # WLED uses 100 ms units
        "seg": [{"col": [list(color)]}],
    }
    try:
        r = requests.post(wled_state_url(), json=payload, timeout=3, verify=VERIFY_TLS)
        if not r.ok:
            raise requests.HTTPError(f"HTTP {r.status_code}")
        if state["wled_ok"] is not True:
            log("OK", "WLED is responding to color changes")
        state["wled_ok"] = True
        return True
    except requests.RequestException as e:
        now = time.time()
        # log on first failure, then at most every 30 s
        if state["wled_ok"] is not False or now - state["wled_err_logged"] > 30:
            log("ERROR", f"WLED update failed: {e.__class__.__name__}: {e}")
            log("HINT", explain_wled_error(e))
            state["wled_err_logged"] = now
        state["wled_ok"] = False
        return False


def color_test():
    log("INFO", f"Startup LED test: cycling through the {LIGHT_MODE} colors once")
    for color, label in active_palette():
        log("INFO", f"  {label} -> {color}")
        if not set_wled(color):
            log("WARN", "LED test aborted (WLED not responding)")
            return
        time.sleep(TRANSITION_SECONDS + 0.4)
    log("OK", "LED test complete")


def controller_loop():
    pending, pending_since = None, 0.0
    while True:
        time.sleep(0.25)
        avg = current_avg()
        res = evaluate(avg)
        if res is None:
            continue
        color, label = res
        if label == state["current_zone"]:
            pending = None
            continue
        if label != pending:
            pending, pending_since = label, time.time()
            continue
        if time.time() - pending_since >= HOLD_SECONDS:
            watts = f"{avg:.0f} W" if avg is not None else "no data"
            log("INFO", f"Zone change: {watts} -> {label} {color}")
            if set_wled(color):
                state["current_zone"] = label
            pending = None


def status_loop(mode):
    start = time.time()
    while STATUS_INTERVAL > 0:
        time.sleep(STATUS_INTERVAL)
        now = time.time()
        avg = current_avg()
        res = evaluate(avg)
        if avg is not None and res is not None:
            label = res[1]
            age = now - state["last_data"]
            extra = ""
            if LIGHT_MODE == "simple4":
                la = state["last_active"]
                idle = (now - la) if la else None
                if idle is not None and idle >= 1:
                    extra = f" | idle {idle:.0f}s/{SLEEP_AFTER_SECONDS:g}s"
            log("LIVE", f"{avg:5.0f} W | {label}{extra} | last data {age:.1f}s ago | "
                        f"WLED {'OK' if state['wled_ok'] else 'NOT OK'}")
        elif state["last_data"]:
            gap = now - state["last_data"]
            if gap >= NO_DATA_WARN_SECONDS:
                log("WARN", f"No power data for {gap:.0f}s. Is the trainer awake "
                            f"(spin the crank)? Did it disconnect?")
        elif now - start >= NO_DATA_WARN_SECONDS:
            log("WAIT", "Still waiting for the first power reading. Spin the crank "
                        "to wake the trainer.")


# ------------------------------ Data parsing --------------------------

def parse_ftms(data):
    """FTMS Indoor Bike Data (0x2AD2) -> record power (and cadence if present)."""
    flags = struct.unpack_from("<H", data, 0)[0]
    off = 2
    cadence = None
    if not flags & 0x0001: off += 2   # instantaneous speed
    if flags & 0x0002: off += 2       # average speed
    if flags & 0x0004:                # instantaneous cadence (0.5 rpm units)
        cadence = struct.unpack_from("<H", data, off)[0] / 2
        off += 2
    if flags & 0x0008: off += 2       # average cadence
    if flags & 0x0010: off += 3       # total distance
    if flags & 0x0020: off += 2       # resistance level
    if flags & 0x0040:
        record_power(max(0, struct.unpack_from("<h", data, off)[0]), cadence)


def parse_cps(data):
    """Cycling Power Measurement (0x2A63): flags(2) then power sint16."""
    record_power(max(0, struct.unpack_from("<h", data, 2)[0]))


def uuid16(short):
    return f"0000{short:04x}-0000-1000-8000-00805f9b34fb"


FTMS_UUID = uuid16(0x2AD2)
CPS_UUID = uuid16(0x2A63)


# ------------------------------- Simulator ----------------------------

def run_sim():
    log("INFO", "SIM mode: generating fake power. No trainer needed; this tests "
                "your WLED connection and light colors.")
    if LIGHT_MODE == "simple4":
        s = SIM_STEP_SECONDS
        steps = [
            (0.50, s, "easy: expect S1 blue"),
            (0.80, s, "steady: expect S2 yellow"),
            (1.00, s, "hard: expect S3 orange"),
            (1.30, s, "max: expect S4 red"),
            (0.00, 12, "coasting 12 s: should stay S1 blue, NOT grey"),
            (0.70, s, "pedaling again: expect S2 yellow"),
            (0.00, SLEEP_AFTER_SECONDS + 10,
             f"stopped: expect blue, then grey Sleep after {SLEEP_AFTER_SECONDS:g} s"),
        ]
    else:
        steps = [(f, SIM_STEP_SECONDS, "") for f in
                 (0.40, 0.65, 0.82, 1.00, 1.12, 1.40, 0.30)]
    while True:
        for frac, secs, note in steps:
            target = frac * FTP
            log("INFO", f"SIM: holding about {target:.0f} W for {secs:g}s"
                        + (f" ({note})" if note else ""))
            end = time.time() + secs
            while time.time() < end:
                if frac == 0:
                    record_power(0, 0)
                else:
                    record_power(max(1, int(target + random.randint(-5, 5))), 85)
                time.sleep(0.25)


# ------------------------------ USB (ANT+) ----------------------------

def run_usb():
    try:
        from openant.easy.node import Node
        from openant.easy.channel import Channel
    except ImportError:
        log("ERROR", "openant is not installed.")
        log("HINT", "Run: pip install openant")
        raise SystemExit(1)

    key = [0xB9, 0xA5, 0x21, 0xFB, 0xBD, 0x72, 0xC3, 0x45]  # ANT+ network key

    def on_fec(data):
        if data[0] == 0x19:  # FE-C specific trainer data
            cad = data[2] if data[2] != 0xFF else None
            record_power(data[5] | ((data[6] & 0x0F) << 8), cad)

    def on_power(data):
        if data[0] == 0x10:  # bike power page
            cad = data[3] if data[3] != 0xFF else None
            record_power(data[6] | (data[7] << 8), cad)

    log("INFO", "Opening ANT+ USB stick ...")
    try:
        node = Node()
    except Exception as e:
        log("ERROR", f"Could not open an ANT+ USB stick: {e.__class__.__name__}: {e}")
        log("HINT", "1) Is the ANT+ stick plugged in?")
        log("HINT", "2) Windows: install the WinUSB driver with Zadig. "
                    "Linux: add a udev rule or run with sudo.")
        log("HINT", "3) If Zwift (or another app) on this PC is using the stick, "
                    "close it or use a second stick.")
        log("HINT", "4) Also need libusb: Windows/macOS usually via the 'libusb' "
                    "package, Linux via your package manager.")
        raise SystemExit(1)

    log("OK", "ANT+ stick opened")
    node.set_network_key(0x00, key)

    def channel(device_type, name, handler):
        ch = node.new_channel(Channel.Type.BIDIRECTIONAL_RECEIVE)
        ch.set_period(8192)
        ch.set_search_timeout(255)
        ch.set_rf_freq(57)
        ch.set_id(0, device_type, 0)
        ch.on_broadcast_data = handler
        ch.on_burst_data = handler
        ch.open()
        log("INFO", f"Searching for ANT+ {name} broadcasts ...")

    channel(17, "FE-C trainer", on_fec)
    channel(11, "bike power", on_power)

    log("INFO", "Spin the crank to wake the trainer. Ctrl+C to quit.")
    try:
        node.start()
    finally:
        node.stop()


# --------------------------------- BLE --------------------------------

async def _ble_session():
    from bleak import BleakClient, BleakScanner

    log("INFO", f"Scanning for a BLE device named like '{BLE_NAME_CONTAINS}' (15 s) ...")
    seen = []

    def match(d, ad):
        if d.name and d.name not in seen:
            seen.append(d.name)
        return bool(d.name) and BLE_NAME_CONTAINS in d.name.lower()

    dev = await BleakScanner.find_device_by_filter(match, timeout=15)
    if not dev:
        log("ERROR", "Trainer not found over Bluetooth.")
        if seen:
            log("INFO", "Bluetooth devices seen: " + ", ".join(seen[:10]))
        log("HINT", "Spin the crank to wake it, check Bluetooth is on, close other "
                    "apps connected to it (connection limit), or adjust "
                    "BLE_NAME_CONTAINS in .env.")
        return
    log("OK", f"Found {dev.name} ({dev.address})")
    log("INFO", "Connecting ...")
    reset_data_state()
    async with BleakClient(dev) as client:
        log("OK", "Bluetooth connected")
        chars = {c.uuid for s in client.services for c in s.characteristics}
        if FTMS_UUID in chars:
            await client.start_notify(FTMS_UUID, lambda _, d: parse_ftms(d))
            log("OK", "Subscribed to FTMS Indoor Bike Data. Spin to see power.")
        elif CPS_UUID in chars:
            await client.start_notify(CPS_UUID, lambda _, d: parse_cps(d))
            log("OK", "Subscribed to Cycling Power Measurement. Spin to see power.")
        else:
            log("ERROR", "Connected, but no power characteristic was found.")
            return
        while client.is_connected:
            await asyncio.sleep(1)
        log("WARN", "Bluetooth disconnected")


async def _ble_main():
    while True:
        try:
            await _ble_session()
        except Exception as e:
            log("ERROR", f"BLE error: {e.__class__.__name__}: {e}")
            log("HINT", "Check the Bluetooth adapter is on, and that nothing else "
                        "is holding the trainer's connection.")
        log("INFO", "Retrying in 3 s ...")
        await asyncio.sleep(3)


def run_ble():
    try:
        import bleak  # noqa: F401
    except ImportError:
        log("ERROR", "bleak is not installed.")
        log("HINT", "Run: pip install bleak")
        raise SystemExit(1)
    asyncio.run(_ble_main())


# ------------------------- WiFi (Direct Connect) ----------------------

DIRCON_SERVICE = "_wahoo-fitness-tnp._tcp.local."
MSG_ENABLE_NOTIFY = 5
MSG_NOTIFICATION = 6


def _uuid_bytes(short):
    return bytes.fromhex(f"0000{short:04x}00001000800000805f9b34fb")


def _build_msg(msg_id, seq, body=b""):
    # version, id, sequence, response code, body length (big-endian)
    return struct.pack(">BBBBH", 1, msg_id, seq, 0, len(body)) + body


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("trainer closed the connection")
        buf += chunk
    return buf


def _read_msg(sock):
    _, msg_id, _, resp, length = struct.unpack(">BBBBH", _recv_exact(sock, 6))
    return msg_id, resp, _recv_exact(sock, length)


def _wifi_discover(timeout=10):
    from zeroconf import ServiceBrowser, Zeroconf

    found = []

    class L:
        def add_service(self, zc, type_, name):
            info = zc.get_service_info(type_, name)
            if info and info.parsed_addresses():
                found.append((name, info.parsed_addresses()[0], info.port))
        def update_service(self, *a): pass
        def remove_service(self, *a): pass

    log("INFO", f"Looking for the trainer on the network via mDNS ({timeout} s) ...")
    zc = Zeroconf()
    ServiceBrowser(zc, DIRCON_SERVICE, L())
    end = time.time() + timeout
    while time.time() < end and not found:
        time.sleep(0.25)
    time.sleep(1)
    zc.close()
    if found:
        log("INFO", "DirCon devices found: " +
            ", ".join(f"{n.split('.')[0]} @ {ip}:{p}" for n, ip, p in found))
    for name, ip, port in found:
        if WIFI_NAME_CONTAINS in name.lower():
            log("OK", f"Matched trainer '{name.split('.')[0]}' at {ip}:{port}")
            return ip, port
    if found:
        log("WARN", "No name match; using the first DirCon device found.")
        return found[0][1], found[0][2]
    return None


def _wifi_session(host, port):
    ftms, cps = _uuid_bytes(0x2AD2), _uuid_bytes(0x2A63)
    log("INFO", f"Opening TCP connection to {host}:{port} ...")
    reset_data_state()
    with socket.create_connection((host, port), timeout=10) as sock:
        sock.settimeout(15)
        log("OK", "TCP connected to trainer")
        seq = 1
        sock.sendall(_build_msg(MSG_ENABLE_NOTIFY, seq, ftms + b"\x01"))
        active = "FTMS Indoor Bike Data"
        while True:
            msg_id, resp, body = _read_msg(sock)
            if msg_id == MSG_ENABLE_NOTIFY:
                if resp == 0:
                    log("OK", f"Subscribed to {active}. Spin to see power.")
                elif active.startswith("FTMS"):
                    log("WARN", f"FTMS subscribe refused (code {resp}); "
                                f"trying Cycling Power.")
                    seq += 1
                    sock.sendall(_build_msg(MSG_ENABLE_NOTIFY, seq, cps + b"\x01"))
                    active = "Cycling Power"
                else:
                    log("ERROR", f"Cycling Power subscribe refused (code {resp}). "
                                 f"The trainer won't give us power over WiFi.")
            elif msg_id == MSG_NOTIFICATION and len(body) > 16:
                uuid, payload = body[:16], body[16:]
                try:
                    if uuid == ftms:
                        parse_ftms(payload)
                    elif uuid == cps:
                        parse_cps(payload)
                except struct.error:
                    pass


def run_wifi():
    try:
        import zeroconf  # noqa: F401
    except ImportError:
        log("ERROR", "zeroconf is not installed.")
        log("HINT", "Run: pip install zeroconf")
        raise SystemExit(1)

    while True:
        if TRAINER_IP:
            target = (TRAINER_IP, TRAINER_PORT)
            log("INFO", f"Using configured trainer address {TRAINER_IP}:{TRAINER_PORT}")
        else:
            target = _wifi_discover()
        if not target:
            log("ERROR", "Trainer not found on the network.")
            log("HINT", "Is the Victory powered and joined to WiFi (via the JetBlack "
                        "app)? Is this PC on the same network? Some routers block "
                        "mDNS. Try setting TRAINER_IP in .env.")
            time.sleep(5)
            continue
        try:
            _wifi_session(*target)
        except ConnectionRefusedError:
            log("ERROR", "Connection refused by the trainer.")
            log("HINT", "Wrong port, or the trainer already has a DirCon client "
                        "(e.g. Zwift) and won't accept another. Try Zwift over "
                        "Bluetooth/ANT+ instead.")
        except socket.timeout:
            log("WARN", "Trainer went quiet (15 s with no messages). Spin the crank "
                        "to wake it.")
        except OSError as e:
            log("ERROR", f"Network error: {e}")
            log("HINT", "Check the trainer's IP and that it is on the same network.")
        except Exception as e:
            log("ERROR", f"Session ended: {e.__class__.__name__}: {e}")
        log("INFO", "Reconnecting in 3 s ...")
        time.sleep(3)


# --------------------------------- Main -------------------------------

def main():
    global MODE, LIGHT_MODE
    parser = argparse.ArgumentParser(description="Trainer power -> WLED colors")
    parser.add_argument("--mode", choices=["usb", "ble", "wifi", "sim"],
                        help="override MODE from .env")
    parser.add_argument("--light-mode", choices=["zones6", "simple4"],
                        help="override LIGHT_MODE from .env")
    parser.add_argument("--env-file", type=Path,
                        default=Path(__file__).resolve().parent / ".env",
                        help="path to the settings file (default: .env next to "
                             "this script)")
    args = parser.parse_args()

    apply_env(args.env_file.expanduser())
    if args.mode:
        MODE = args.mode
    if args.light_mode:
        LIGHT_MODE = args.light_mode

    runners = {"usb": run_usb, "ble": run_ble, "wifi": run_wifi, "sim": run_sim}

    print("=" * 60)
    log("INFO", f"Mode: {MODE.upper()} | Lights: {LIGHT_MODE} | FTP: {FTP} W | "
                f"WLED: {wled_base(WLED_TARGET)}")
    log("INFO", describe_zones())
    print("=" * 60)

    wled_ok = check_wled()
    if wled_ok and STARTUP_COLOR_TEST:
        color_test()
    elif not wled_ok:
        log("WARN", "Continuing anyway; the script will keep retrying WLED.")

    threading.Thread(target=controller_loop, daemon=True).start()
    threading.Thread(target=status_loop, args=(MODE,), daemon=True).start()

    try:
        runners[MODE]()
    except KeyboardInterrupt:
        log("INFO", "Stopped by user.")


if __name__ == "__main__":
    main()