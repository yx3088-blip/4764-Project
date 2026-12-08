# Smart Pantry Rack

Group 24 · EECS E4764 · Fall 2026

A passive **AIoT nutrition & inventory shelf** combining an ESP32-S3 + dual-channel HX711 hardware rack, Wi-Fi OTA configuration sync, Apple Watch biometric fusion, a redesigned 5-tab health dashboard (`Today`, `Calendar`, `My Pantry`, `Timeline`, `Settings`), AI Health Coach + label OCR (Gemini), and live `ntfy` mobile push notifications.

> **Recording the 3-Minute Demo Video?**  
> Read **[3-Minute Demo & Computer-Use Recording Guide](docs/DEMO_RECORDING_GUIDE.md)** first — it has the exact startup command, pre-loaded Apple Health cache (`2026-09-08` → `2026-12-08`), Web-UI `ntfy` setup, and the 3-minute shot-by-shot Computer-Use script.

---

## What Is Implemented (2026-12-08 Release)

- **Dual-Channel A+B HX711 Firmware (`RATE=H`, 80 SPS)**:
  - Combines Channel A (Gain 128) and Channel B (Gain 32) per bin (`A + B`) for corner-invariant weight readings, with 1-click guided calibration & tray taring (`firmware/measure_cal.py`).
  - Resilient non-blocking `DualChannelReader` (`firmware/sampling.py`) handles transient saturation glitches (`retries=3`, `max_sat_streak=6`), `[BOX LIFTED]` tray lift/reseat auto-recovery, and `settle_ms=1200` dwell filtering.
- **True Wi-Fi OTA Config Sync & `HTTP 409` Auto-Reconcile**:
  - `firmware/main.py` syncs `/api/device-config` at boot and polls every 3 seconds when idle so product/weight edits on **My Pantry** hot-reload onto the board over Wi-Fi without USB.
  - `Outbox.reconcile` (`firmware/device_core.py`) automatically resolves `HTTP 409` configuration/baseline conflicts while preserving and re-numbering pending events from other lanes.
- **Zero-Friction Passive Auto-Log & Audit Log**:
  - Toggle **Passive Auto-Log** on `Today` to log verified removals immediately, auto-revert quick returns within 120 seconds (`Returned`), and distinguish refills from returns (`Timeline`).
- **Redesigned 5-Tab Web App (`web/`)**:
  - **Today**: AI Health Coach (`Daily Shelf-to-Body Synthesis` + Ask My Shelf), nutrition SVG rings + 7-Day Trend, Physical Shelf Rack, and **Body & Metabolism Signals** wearable baseline gauges.
  - **Calendar**: Day / Week / Month views combining confirmed intake with Apple Watch RHR/HRV summaries and 24-hour `hourly_hr` heart-rate tracks + `+ Quick Log`.
  - **My Pantry**: Slot configuration (`Slot 1–3`), icon picker, and Gemini nutrition label extraction (`Scan nutrition label`).
  - **Settings**: Direct Web-UI configuration for **`ntfy`** (Server URL, Topic, optional Token — persisted to SQLite & hot-reloaded with zero env vars), configurable daily limits/rules, and an optional **`POST /api/apple-health/sync`** iPhone Shortcuts webhook.
- **One-Click Desktop Control Center**:
  - Interactive menu launchers [`pantry.cmd`](pantry.cmd) (Windows) and [`pantry.sh`](pantry.sh) (macOS/Linux) powered by `tools/pantry_ctl.py` for server launch, Wi-Fi config sync, serial calibration, firmware flashing, and queue diagnostics.

---

## Quick Start

Requires Python 3.10+ (zero external Python runtime packages needed for the server & web UI; `mpremote` is only needed when flashing/calibrating physical hardware over USB).

### 1. Demo Mode (UI Walkthrough, Simulator & Demo Video Recording)

```sh
# macOS / Linux
python3 run.py --mode demo --port 8764
```

```powershell
# Windows PowerShell / CMD
python run.py --mode demo --port 8764
```

Open **`http://127.0.0.1:8764`**.  
Optional environment variables:
- `GEMINI_API_KEY` (plus optional `GEMINI_MODEL`, default `gemini-3.5-flash-lite`) enables live LLM coaching insights, natural-language intake push explanations, and label photo OCR. Without a key, the local rule engine and manual label entry still work completely.

### 2. Hardware Mode (Physical ESP32-S3 Rack)

Use the interactive launcher from the repo root:
- **Windows**: double-click or run `pantry.cmd`
- **macOS / Linux**: `./pantry.sh`

See **[Dual A+B Hardware Quick Start](docs/QUICK_START_DUAL_AB.md)** and **[Hardware & Pinout Reference](docs/HARDWARE.md)** for full wiring, calibration, and flashing instructions.

---

## Phone Push (`ntfy`) & Apple Health

- **Phone alerts (`ntfy`)**: Configure directly inside the web app under **`Settings` → `Phone alerts (ntfy)`** (enter Server URL such as `https://ntfy.sh` and your Topic, click **`Save ntfy`**, then **`Send test alert`**). Env vars (`NTFY_SERVER`, `NTFY_TOPIC`, `NTFY_TOKEN`) also remain supported as startup fallback.
- **Apple Health data**:
  - `data/apple_health.json` is pre-populated (`2026-09-08` → `2026-12-08`, 92 days) for immediate Dashboard & Calendar rendering.
  - To re-import a fresh iPhone Health `export.zip`, run `python tools/import_apple_health.py <path-to-export.zip>`.
  - For automated iPhone Shortcuts pushes, send `POST /api/apple-health/sync` (template & copyable URL shown in **`Settings` → `Connected shelf & Apple Watch`**).

---

## Key Documentation

| Goal | Document |
|---|---|
| **Record the 3-minute demo video (Computer-Use shot list)** | **[Demo Recording Guide](docs/DEMO_RECORDING_GUIDE.md)** |
| **Dual-channel A+B wiring, calibration & OTA quick start** | **[Dual A+B Quick Start](docs/QUICK_START_DUAL_AB.md)** |
| Windows setup & USB workflow | [Windows Setup](docs/SETUP_WINDOWS.md) |
| macOS setup & USB workflow | [Mac Setup](docs/SETUP_MAC.md) |
| Hardware pins, firmware & fault recovery | [Hardware Guide](docs/HARDWARE.md) |
| HTTP endpoints & schemas | [API Reference](docs/API.md) |
| Automated testing & validation trials | [Testing Guide](docs/TESTING.md) · [Validation](docs/VALIDATION.md) |
| Full documentation index | [Documentation Index](docs/INDEX.md) |

---

## Automated Tests

Run from the repository root:

```sh
python -m unittest discover -s tests -v
node --test tests/ui_state.test.cjs   # optional UI state helper tests (Node 18+)
```

All **93 Python unit tests** (covering domain logic, HTTP/TLS transport, auth/origin guards, label OCR, notifications & Web-UI `ntfy` hot-reload, Apple Health parsing & webhook sync, dual-channel calibration, resilient sampling, Wi-Fi OTA sync & `HTTP 409` recovery, and `pantry_ctl` tooling) pass locally.

---

## Repository Layout

| Path | Contents |
|---|---|
| `pantry/` | HTTP server, SQLite store & domain rules, Gemini Vision/Health Coach, Apple Health parser, `ntfy` worker, demo simulator, USB live reader |
| `web/` | 5-tab responsive web UI (`index.html`, `app.js`, `catalog.js`, `ui_state.js`, `live_sensor.js`, `style.css`), zero external CDNs |
| `firmware/` | MicroPython ESP32-S3 firmware (`main.py`, `sampling.py`, `device_core.py`, `hx711.py`, `measure_cal.py`, `transport.py`) |
| `tools/` | `pantry_ctl.py` control center, `configure_device.py`, `import_apple_health.py`, `validation.py` |
| `tests/` | Unit & end-to-end integration tests (`test_*.py`, `ui_state.test.cjs`) |
| `data/` | `apple_health.json` wearable cache and runtime README (local SQLite DBs & board secrets stay untracked) |
| `docs/` | Setup, wiring, API, demo recording, and validation documentation |
