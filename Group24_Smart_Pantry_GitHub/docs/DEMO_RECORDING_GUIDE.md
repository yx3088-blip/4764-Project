# Smart Pantry — 3-Minute Demo & Computer-Use Recording Guide

> **For the Computer-Use / Recording Agent & Demo Editor**  
> This guide tells you exactly how to boot the updated Smart Pantry web app on a recording machine, reset clean demo state, drive every interactive UI scene cleanly with Computer Use, and pair screen recordings with real-world physical rack clips within the **3-minute** course demo limit.

---

## 1. Recording Machine Setup (60 Seconds)

Run from the repository root (`Group24_Smart_Pantry_GitHub/`):

```sh
git pull origin main
```

Start the local web server in **demo mode** (includes the interactive `⚡ Try the Rack` simulator bar alongside the pre-loaded 92-day Apple Health cache `data/apple_health.json` covering `2026-09-08` through `2026-12-08`):

- **Windows (PowerShell / CMD)**:
  ```powershell
  # Optional: enables live Gemini Health Coach & Label Photo OCR (works locally without it too)
  # $env:GEMINI_API_KEY = "your-gemini-api-key"
  python run.py --mode demo --port 8764
  ```
- **macOS / Linux**:
  ```sh
  # export GEMINI_API_KEY="your-gemini-api-key"
  python3 run.py --mode demo --port 8764
  ```

Open **`http://127.0.0.1:8764`** in a clean browser window at **`1440×900`** or **`1920×1080`** (100% zoom, bookmarks bar hidden).

### Pre-Recording Checklist
1. **No Apple Health shortcut setup needed**: `data/apple_health.json` already contains realistic Apple Watch RHR, HRV, sleep, steps, energy burn, and 24-hour `hourly_hr` telemetry up through **`2026-12-08`**. The **`🍎 Apple Watch`** scenario and Calendar heart-rate bars work immediately.
2. **Optional live phone push (`ntfy`)**: Go to the **`Settings`** tab → **Phone alerts (ntfy)** card:
   - Enter `https://ntfy.sh` and your chosen topic (or paste `https://ntfy.sh/<topic>` directly).
   - Click **`Save ntfy`** → click **`Send test alert`** to verify your phone receives pushes live.
3. **Clean initial state before Take 1**: On the **`Today`** tab, click **`↺ Reset Demo`** in the `⚡ Try the Rack` bar and select today's date in the top-right date picker.

---

## 2. System & Physical Hardware Context (For Pairing With Real-Life Clips)

If you are editing or narrating alongside real-world footage of grabbing cans from the physical tray, here is how the physical hardware works on `main`:

- **Dual-Channel A+B HX711 Rack (`RATE=H`, 80 SPS)**: Each pantry bin sits on two 5 kg load cells multiplexed on HX711 Channel A (Gain 128) and Channel B (Gain 32). Summing calibrated grams (`A + B`) makes readings corner-invariant regardless of where cans sit in the box.
- **Resilient Physical Sampling**:
  - Single-sample transient saturation glitches auto-retry (`retries=3`, `max_sat_streak=6`) without halting.
  - Picking up the entire pantry box off the load cells triggers **`[BOX LIFTED]`** (pauses that bin cleanly without corrupting inventory) and **auto-resumes** as soon as the tray is placed back down.
  - `settle_ms=1200` + `spread_g=4.0` suppresses hand bumps while locking real placements/removals in ~1.2 seconds.
- **True Wi-Fi OTA Config Sync & `HTTP 409` Auto-Reconcile**:
  - When you save a slot edit in **`My Pantry`**, the ESP32-S3 polls `/api/device-config` at boot and every 3 seconds when idle, hot-reloading the new `revision`, `unit_g`, and `baseline_g` over Wi-Fi (no USB re-flash needed).
  - If an event ever hits `HTTP 409: Lane configuration changed`, the firmware fetches the latest `/api/device-config`, drops only stale conflicted lane events while renumbering/preserving other lanes, and continues syncing automatically.
- **Zero-Friction Passive Auto-Log**:
  - With **Passive Auto-Log** toggled **ON**, taking an item logs intake + pushes to phone (`ntfy`) automatically.
  - Putting the exact item back within **120 seconds** automatically links the two events as **`Returned`** and removes the intake/push entry.

---

## 3. Exact 3-Minute Demo Storyboard (Computer-Use Shot List)

Pause **1.5–2.0 seconds** after each click so animations, SVG rings, and screen-recording frames settle cleanly.

| Time | Visual Source | Exact Computer-Use Actions / Narration Focus |
|---|---|---|
| **0:00 – 0:25** | Real clip + **`Today`** Hero | **The Problem & Architecture**: Show the physical dual-channel shelf briefly, then cut to the `Today` dashboard (`Daily Shelf-to-Body Synthesis`, `Today’s Nutrition`, `Physical Shelf Rack`, `Body & Metabolism Signals`). Highlight passive tracking with zero manual calorie typing. |
| **0:25 – 0:55** | Real grab clip + **`Today`** (`Try the Rack`) | **Zero-Friction Grab & Quick Return**: Toggle **`Passive Auto-Log`** switch **ON**. In `⚡ Try the Rack`, pick `1 · Cold brew` → click **`− Take 1`** (Slot count drops `4 → 3`, caffeine ring jumps `+120 mg`, chip appears). Wait 2s, then click **`+ Restock`** to demonstrate 120s auto-return reconciliation (`Returned`, caffeine reverts to `0 mg`). Click **`− Take 1`** again and click **`~ Bump Noise`** to show bump rejection without false events. |
| **0:55 – 1:25** | **`Today`** + **`Settings`** | **Offline Queue & Web-UI `ntfy` Push**: Click **`Go Offline`** → click **`− Take 1`** on `2 · Oat bar` (`Offline (1 queued)` badge proves zero data loss) → click **`↻ Reconnect & Sync`** (auto-flushes to server). Switch to **`Settings`** tab → point to **Phone alerts (ntfy)** (`Save ntfy` hot-reloads push worker without env vars) and click **`Send test alert`**. |
| **1:25 – 2:00** | **`Today`** (`Wearable` + `AI Coach`) | **Biometric-Aware AI Coach**: Scroll to **`Body & Metabolism Signals`** showing **`🍎 Apple Watch`** telemetry (`RHR`, `HRV`, `Blood Oxygen`, `Steps`, `Sleep`, `Total burn` gauge bars vs 7-day baseline). Optionally click **`⚡ Caffeine Spike`** to contrast elevated HR / suppressed HRV, then click **`↻ Refresh Insight`** inside **`Daily Shelf-to-Body Synthesis`**. Click the quick prompt **`☕ Can I have coffee now?`** and pause 2s while the personalized answer renders. |
| **2:00 – 2:35** | **`Calendar`** + **`Timeline`** | **24h Biometric Calendar & Audit Trail**: Switch to **`Calendar`** tab → start in **`Week`** view, then switch to **`Day`** view to highlight the Apple Watch telemetry header bar alongside hourly heart rate (`♥ XX bpm`) lined up with logged drinks. Briefly click **`+ Quick Log`** (show liquid/portion selector, close modal). Return to **`Today`** → toggle **`7-Day Trend`**, then open **`Timeline`** tab to show `All` / `Consumed` / `Refill` / `Returned` audit pills and `Export JSON`. |
| **2:35 – 3:00** | **`My Pantry`** + Closing | **1-Time Setup & Wi-Fi OTA**: Open **`My Pantry`** (`Slot 1`/`2`/`3`), show label photo extraction (`Scan nutrition label` / `Read label photo`) and icon picker, then return to **`Today`** for the closing shot summarizing **hardware calibration → Wi-Fi OTA → Apple Health fusion → phone alerts**. |

---

## 4. Exact UI Labels Quick Reference (For Computer Use)

- **Top Navigation Tabs**: `Today` · `Calendar` · `My Pantry` · `Timeline` · `Settings`
- **Simulator Strip (`Today`, Demo Mode)**:
  - Selector: `#sim-lane` (`1 · Cold brew`, `2 · Oat bar`, `3 · Sparkling tea`)
  - Buttons: `− Take 1`, `+ Restock`, `~ Bump Noise`, `Go Offline` / `↻ Reconnect & Sync`, `↺ Reset Demo`
- **Auto-Log Switch (`Today`)**: `#auto-log-toggle` (label flips between `OFF` / `Manual Confirm` and `ON` / `Auto-Log Active`)
- **AI Health Coach (`Today`)**: `↻ Refresh Insight` (`#analyze-btn`), quick chip `☕ Can I have coffee now?`, input `#ask-input` + `Ask` (`#ask-btn`)
- **Wearable Scenarios (`Today`)**: `🍎 Apple Watch`, `⚖ Balanced`, `⚡ Caffeine Spike`, `🏃 Active Burn`
- **Settings Push Card (`Settings`)**: `#ntfy-form` inputs (`ntfy server URL`, `Topic`, `Access token (optional)`), buttons `Save ntfy`, `Send test alert`, `Disable`
- **Reset Between Takes**: Always click `↺ Reset Demo` on `Today` so slot counts (`4 / 6 / 3`) and intake rings start cleanly.
