# JetBlack Victory → WLED Power Zone Lights

Change the color of your [WLED](https://kno.wled.ge/) lights based on your live power output from a **JetBlack Victory** smart trainer.

The script reads power **directly from the trainer**, so it works alongside Zwift (or any other app) and can also be tested with no Zwift running at all.

## Prerequisites

- WLED installed and working
- Your JetBlack's IP via JetBlack Trainer app (generally easier to setup vs mDNS)

## Light modes

The script has two light modes. Pick one with `LIGHT_MODE` in your `.env` file, or per run with `--light-mode`.

- **`zones6`** (default): the classic six power zones, Z1 to Z6+, each with its own color (grey, blue, green, yellow, orange, red), based on your FTP.
- **`simple4`**: a simpler option with four color ranges (blue, yellow, orange, red) plus a grey **Sleep** state. Sleep only kicks in after 30 seconds of no pedaling (no power *and* no cadence), so soft pedaling, a short coast or a brief pause stays on blue instead of going grey mid-ride.

Both modes are fully customizable. See [Configuration](#configuration) for the settings.



## Recommended setup

I currently recommend using **WiFi mode** for this script, and using the **Zwift Companion app** to connect Zwift to your sensors. That way the script and Zwift use different connections to the trainer instead of competing for the same one. See the [Installation](#installation) section for the WiFi setup steps.

Prefer another connection type? `ble` and `usb` modes are also supported. See [Notes & limitations](#notes--limitations) for what to watch out for.



## Features

- Three ways to connect to the trainer, selectable with one setting:
  - **`usb`**: ANT+ USB stick
  - **`ble`**: Bluetooth LE
  - **`wifi`**: the Victory's WiFi Direct Connect (DirCon) *(see [Notes](#notes--limitations))*
- **`sim`** mode that fakes power so you can test your lights with no trainer
- Two light modes: classic Z1-Z6+ zones, or a simpler 4-color mode with Sleep
- All settings in a `.env` file, so you never edit the script itself
- Smoothing and hold timers so the lights don't flicker
- WLED can be an IP, a hostname, or a full URL (`https://wled.example.com`)
- Interactive console output: connection status, live watts and zone, and error messages with fix suggestions



## How it works

```
JetBlack Victory ──(ANT+ / Bluetooth / WiFi)──► this script ──(HTTP JSON API)──► WLED
```

The script averages your power over a few seconds, maps it to a zone using your FTP, and sends the zone's color to WLED's JSON API with a fade transition.

### What's in this repo

| File | Purpose |
|------|---------|
| `power_to_wled.py` | The script. You shouldn't need to edit it |
| `.env.example` | Template listing every setting. Rename to `.env` |


## Requirements

- Python **3.9 or newer**
- A JetBlack Victory trainer
- A WLED device on your network
- Hardware for your chosen connection mode:

| Mode | You need | Python package |
|------|----------|----------------|
| `usb` | An ANT+ USB stick | `openant` |
| `ble` | A Bluetooth LE adapter (built into most laptops) | `bleak` |
| `wifi` | Trainer on your WiFi (set up in the JetBlack app); your computer on the same network | `zeroconf` |
| `sim` | Nothing | none |

All modes also need `requests`. Settings are read with a small built-in `.env` reader, so there's no extra package for that.



## Installation

```bash
git clone https://github.com/YOUR-USERNAME/YOUR-REPO.git
cd YOUR-REPO

# Required for every mode
pip install requests

# Then install ONLY the one(s) for the mode you'll use
pip install openant     # usb
pip install bleak       # ble
pip install zeroconf    # wifi

# Rename .env.example to .env
```

Then open `.env` in a text editor and set at least `MODE`, `WLED_TARGET` and `FTP` (see [Configuration](#configuration)).

> **Note:** files starting with a dot are hidden by default in some file browsers. If you can't see `.env.example`, turn on "show hidden files", or use the terminal commands above.

The script only imports the library for the mode you select, so you don't need to install the others.

### Extra setup for `usb` (ANT+ stick)

- **Windows:** install the **WinUSB** driver for the stick using [Zadig](https://zadig.akeo.ie/). Select the ANT stick in Zadig and install WinUSB. You may also need `libusb` available to Python.
- **Linux:** allow access to the stick without root with a udev rule, for example `/etc/udev/rules.d/99-ant.rules`:
  ```
  SUBSYSTEM=="usb", ATTR{idVendor}=="0fcf", MODE="0666"
  ```
  Then run `sudo udevadm control --reload-rules` and re-plug the stick. (Or run the script with `sudo`.)
- **macOS:** install `libusb` (`brew install libusb`).

### Extra setup for `ble`

- **macOS:** the first run may prompt you to allow Bluetooth access for your terminal app.
- **Linux:** requires BlueZ and Bluetooth enabled.

### Extra setup for `wifi`

Use the **JetBlack app** to connect the Victory to your WiFi network (2.4 GHz). Your computer must be on the same network. Make sure your router isn't blocking mDNS between devices.



## Configuration

- **You only need to list what you want to change.** Any setting you leave out (or delete) uses the script's default. If there's no `.env` at all, the script runs on defaults and tells you.
- **Command-line options win.** `--mode` and `--light-mode` override `.env` for that run. Use `--env-file path/to/file` to load a different settings file.

### Settings

| Setting | What it does |
|---------|--------------|
| `MODE` | `usb`, `ble`, `wifi`, or `sim` (override with `--mode`) |
| `LIGHT_MODE` | `zones6` or `simple4` (override with `--light-mode`) |
| `WLED_TARGET` | Your WLED's IP, hostname, or full URL |
| `VERIFY_TLS` | Set to `false` only if your WLED URL uses a self-signed HTTPS certificate |
| `FTP` | Your FTP in watts. Zones are calculated from this |
| `TRANSITION_SECONDS` | Fade time between colors |
| `SMOOTHING_SECONDS` | Power is averaged over this window |
| `HOLD_SECONDS` | A new zone must persist this long before the lights change (prevents flicker) |
| `STATUS_INTERVAL` | Seconds between live status lines (`0` turns them off) |
| `NO_DATA_WARN_SECONDS` | Warn if no power data arrives for this long |
| `STARTUP_COLOR_TEST` | `true` or `false`: flash each color once at startup |
| `SIM_STEP_SECONDS` | Sim mode: seconds to hold each fake power level |
| `ZONES` | `zones6` mode: zone limits (fraction of FTP), RGB colors, and labels |
| `SIMPLE_ZONES` | `simple4` mode: range limits (fraction of FTP), RGB colors, and labels |
| `SLEEP_COLOR` | `simple4` mode: RGB color for Sleep, written `R,G,B` (default grey `128,128,128`) |
| `SLEEP_AFTER_SECONDS` | `simple4` mode: seconds of no pedaling before Sleep (default 30). Raise it if long coasting descents in Zwift trip it too early |
| `BLE_NAME_CONTAINS` | BLE mode: text to match in the trainer's Bluetooth name |
| `WIFI_NAME_CONTAINS` | WiFi mode: text to match in the trainer's network name |
| `TRAINER_IP` / `TRAINER_PORT` | WiFi mode: set `TRAINER_IP` to skip auto-discovery (leave blank to auto-discover) |

### Example `.env`

```ini
MODE=wifi
WLED_TARGET=https://wled.example.com
FTP=185
LIGHT_MODE=simple4
SMOOTHING_SECONDS=2
HOLD_SECONDS=1
```

`WLED_TARGET` accepts any of these:

```ini
WLED_TARGET=192.168.1.50
WLED_TARGET=wled.local
WLED_TARGET=https://wled.example.com
WLED_TARGET=http://192.168.1.50:8080
```

### Custom zones and colors

`ZONES` and `SIMPLE_ZONES` are written on one line, with each entry as `limit|R,G,B|label`, separated by semicolons:

```ini
SIMPLE_ZONES=0.65|0,80,255|S1 Easy; 0.90|255,220,0|S2 Steady; 1.10|255,110,0|S3 Hard; inf|255,0,0|S4 Max
```

- `limit` is the upper bound as a fraction of FTP (`0.65` = 65% of FTP).
- Limits must increase, and the **last entry's limit must be `inf`**.
- Colors are `R,G,B` with values from 0 to 255.
- Don't use `;` or `|` inside labels.

### Default zones (`zones6` mode)

| Zone | Up to (% of FTP) | Color |
|------|------------------|-------|
| Z1 Recovery | 55% | Grey |
| Z2 Endurance | 75% | Blue |
| Z3 Tempo | 90% | Green |
| Z4 Threshold | 105% | Yellow |
| Z5 VO2max | 120% | Orange |
| Z6+ Anaerobic | above 120% | Red |

### Default ranges (`simple4` mode)

| Range | Up to (% of FTP) | Color |
|-------|------------------|-------|
| Sleep | no pedaling for 30 s | Grey |
| S1 Easy | 65% | Blue |
| S2 Steady | 90% | Yellow |
| S3 Hard | 110% | Orange |
| S4 Max | above 110% | Red |



## Testing (no Zwift needed)

You don't need Zwift, or an activity started, to test any of this. Work through these steps in order. Each one isolates a different part of the setup, so if something breaks you know where to look.

Before you start, make sure you've created your `.env` file (see [Installation](#installation)) and set `WLED_TARGET` and `FTP`.

### Step 1: Confirm WLED works on its own

Before running the script, check that your computer can reach WLED.

1. Open your WLED address in a browser (for example `http://192.168.1.50` or `https://wled.example.com`). You should see the WLED interface.
2. Optional: test the JSON API directly. This should turn your lights red:
   ```bash
   curl -X POST http://192.168.1.50/json/state \
        -H "Content-Type: application/json" \
        -d '{"on":true,"seg":[{"col":[[255,0,0]]}]}'
   ```
   (Use `https://...` and your hostname if that's how you reach WLED.)

If this fails, fix it first. The script can't do anything until your computer can reach WLED.

### Step 2: Test WLED and your colors with the simulator

This needs no trainer at all:

```bash
python power_to_wled.py --mode sim
```

What you should see:

1. `OK  Loaded settings from .../.env` (or a note that defaults are being used if there's no `.env`).
2. A startup banner with your settings and zone limits.
3. `OK  WLED reachable: '<name>' v<version>, <n> LEDs`
4. The startup color test, with your lights cycling through every zone color.
5. The simulator stepping through fake power levels (about 80 W up to 280 W at a 200 W FTP, held for 8 seconds each), with `Zone change` messages and your lights changing to match.

If you see the colors changing on your lights, your WLED connection and zone mapping are working. Press `Ctrl+C` to stop.

To test the `simple4` light mode, add `--light-mode simple4`:

```bash
python power_to_wled.py --mode sim --light-mode simple4
```

The simulator steps through blue, yellow, orange and red, then coasts at 0 W for 12 seconds (the lights should **stay blue**, not go grey). After pedaling again, it stops for about 40 seconds, and the lights should turn grey (Sleep) once 30 seconds have passed. The console labels each step with what to expect.

### Step 3: Test the trainer connection (Zwift closed)

Close Zwift and any other cycling app that might be connected to the trainer. Make sure the Victory is plugged in, then run the script in your chosen mode. You can set the mode with `MODE` in `.env`, or use the `--mode` flag as below.

**Spin the crank to wake the trainer.** It won't send data while asleep.

#### USB (ANT+) mode
```bash
python power_to_wled.py --mode usb
```
Expected: `OK ANT+ stick opened`, then `Searching for ANT+ ... broadcasts`, then `OK Receiving power data (first reading: ... W)` once you spin the crank.

#### BLE mode
```bash
python power_to_wled.py --mode ble
```
Expected: `Found <trainer name>`, `Bluetooth connected`, `Subscribed to FTMS Indoor Bike Data`, then `OK Receiving power data`.
If the trainer isn't found, the script lists the Bluetooth devices it did see. Adjust `BLE_NAME_CONTAINS` in `.env` to match your trainer's name.

#### WiFi mode
```bash
python power_to_wled.py --mode wifi
```
Expected: `DirCon devices found: ...`, `Matched trainer ...`, `TCP connected to trainer`, `Subscribed to ...`, then `OK Receiving power data`.
If auto-discovery fails, set `TRAINER_IP` in `.env` to the trainer's address (find it in your router's device list).

### Step 4: Verify the zone mapping while spinning

Once you see `Receiving power data`, you'll get a live status line every couple of seconds:

```
[19:42:10] LIVE   187 W | Z3 Tempo | last data 0.3s ago | WLED OK
```

Your lights should change as your power moves between zones.

**Tip:** to see every color without pedaling hard, temporarily set a low FTP in `.env` (for example `FTP=60`). Easy spinning will then cross several zones. Set it back to your real FTP afterward.

### Step 5: Use it with Zwift

When Steps 1 to 4 all work, start Zwift and ride. Keep the script running in a terminal. If it connected fine with Zwift closed but drops once Zwift connects, see [Connection limits](#connection-limits).



## Reading the console output

| Tag | Meaning |
|-----|---------|
| `INFO` | What the script is doing |
| `OK` | A step succeeded (settings loaded, WLED reachable, trainer connected, data flowing) |
| `WARN` | Something needs attention, but it's still running |
| `ERROR` | Something failed. The next `HINT` line suggests a fix |
| `HINT` | Suggested fix for the error above it |
| `LIVE` | Current smoothed watts, zone, data freshness, and WLED status |
| `WAIT` | Still waiting for the first power reading |



## Troubleshooting

| Symptom | Likely cause and fix |
|---------|----------------------|
| `Config error: ...` at startup | A value in `.env` is invalid. The message names the setting. Compare it with `.env.example`. |
| `Unknown setting '...'` warning | A setting name in `.env` is misspelled, so it was ignored. |
| `No .env file ...; using built-in defaults` | You haven't created `.env` yet (or it's in a different folder). Copy `.env.example` to `.env` next to the script. |
| `Cannot reach WLED` / could not resolve hostname | Check the spelling of `WLED_TARGET`, or try the WLED's IP instead. |
| WLED certificate / SSL error | Self-signed cert: set `VERIFY_TLS=false`. Plain HTTP device: use `http://` in `WLED_TARGET`. |
| Reply "wasn't WLED JSON" | The URL points at something else (a login page or proxy error). Check the address. |
| `Could not open an ANT+ USB stick` | Stick not plugged in, missing WinUSB/udev setup, or another program (such as Zwift on this PC) is using it. |
| BLE: trainer not found | Spin the crank to wake it, make sure Bluetooth is on, close other apps connected to it, and check `BLE_NAME_CONTAINS`. |
| WiFi: trainer not found | Confirm the trainer is on WiFi in the JetBlack app, your PC is on the same network, and your router allows mDNS. Otherwise set `TRAINER_IP`. |
| WiFi: connection refused | Wrong port, or the trainer already has a Direct Connect client (such as Zwift) and won't take another. |
| Connected but `No power data` | The trainer is asleep. Spin the crank. |
| Lights flicker between colors | Increase `SMOOTHING_SECONDS` and/or `HOLD_SECONDS`. |
| Lights change too slowly | Lower `HOLD_SECONDS`, `SMOOTHING_SECONDS`, or `TRANSITION_SECONDS`. |
| `simple4` goes grey on long descents | Coasting without pedaling for longer than `SLEEP_AFTER_SECONDS`. Raise it (for example `60`). |



## Notes & limitations

### Connection limits
Trainers allow only a limited number of simultaneous connections per connection type. If the script works with Zwift closed but fails once Zwift is running, you've likely hit that limit. Ways around it:

- **Split the connections:** connect Zwift via one method (for example Bluetooth or WiFi) and run the script on another (for example ANT+ with a USB stick). ANT+ broadcasts can be received by multiple listeners.
- **ANT+ and Zwift on the same PC:** Zwift and this script can't share the same ANT+ stick. Use a second stick, or run Zwift on a phone, tablet, or Apple TV.

### About WiFi mode
WiFi mode is the one I currently recommend (see [Recommended setup](#recommended-setup)), but it uses the Direct Connect (DirCon) protocol, implemented from community documentation, and it hasn't been verified on every firmware version. If it doesn't work for you, the `ble` and `usb` modes use standard protocols and are a safe fallback. Bug reports are welcome. Please include the console output.

### About the Sleep state (`simple4`)
The script only sees what the trainer reports, not Zwift's in-game speed. Sleep starts after `SLEEP_AFTER_SECONDS` with no power and no cadence, so a long downhill coast with no pedaling can trigger it even though your avatar is still moving. Raise `SLEEP_AFTER_SECONDS` if that bothers you. Cadence is read in BLE, WiFi and ANT+ modes when the trainer provides it.

### About the trainer's USB-C port
The Victory has a USB-C port, but no app or protocol for reading power over it is available for this script to use. The `usb` mode here means an **ANT+ USB stick**.

### LED test and your WLED state
The startup color test and the zone changes overwrite your WLED's current color. If you want your usual lighting back afterward, set a WLED preset or change the color from the WLED app.


