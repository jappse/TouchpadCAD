# TouchpadCAD

Control the 3D viewport camera in CAD software directly from a standard Windows 11 Precision Touchpad — no extra hardware or third-party drivers required.

**TouchpadCAD** reads raw multi-finger touch data directly from your touchpad via the Windows Raw Input API and `hid.dll`, translates gestures using deadzones and gesture locking, and sends low-latency mouse and keyboard input (`SendInput`) to your active CAD application. It runs quietly in the system tray and automatically switches between CAD navigation and everyday Windows gestures as you move between windows.

## Features

* **Natural 3D navigation on a touchpad:** Two-finger drag to pan, two-finger pinch to zoom, and three-finger drag to 3D orbit — while single-finger cursor movement and four-finger Windows gestures work normally.
* **Emulated Windows 3-finger gestures outside CAD:** Set Windows' built-in three-finger swipes to **Nothing** once so they don't conflict with 3D Orbit; TouchpadCAD emulates Task View (`Win + Tab`), Show Desktop (`Win + D`), and live `Alt + Tab` / `Alt + Shift + Tab` whenever CAD is not in focus (or when paused).
* **Gesture locking & deadzones:** Reduces accidental inputs and double commands using start deadzones, micro-jitter filtering, a finger-count settle delay, and mode locking between pan and pinch-zoom during an active gesture.
* **Preserved Orbit pivot point:** Restores the cursor to its starting position after a three-finger orbit so the pointer stays over your target geometry across multiple strokes instead of drifting into empty space.
* **Automatic focus detection & profile switching:** Activates CAD mode automatically when a supported CAD window is in focus and switches shortcuts per application (Inventor, Creo, SOLIDWORKS, and Fusion).
* **Automatic Windows 2-finger gesture toggling:** Temporarily disables built-in Windows 2-finger scrolling and pinch-to-zoom via `SystemParametersInfoW` (`SPI_SETTOUCHPADPARAMETERS`) in CAD mode and restores them when you switch windows, pause, or exit.
* **System tray icon & global hotkey:** Manually pause or resume CAD mode anytime with `Ctrl+Alt+T` (configurable), switch CAD profiles, or reload settings straight from the tray menu.
* **Live configuration (`config.json`):** Tune sensitivity, deadzones, axis inversion, 3-finger swipe thresholds, and custom CAD process names without rebuilding the executable, with live reload from the system tray.

## Gestures

| Gesture | In CAD (Green icon) | Outside CAD / Paused (Blue / Gray icon) |
| :--- | :--- | :--- |
| **1 finger** | Normal mouse cursor | Normal mouse cursor |
| **2 fingers (drag)** | Pan | Native Windows scrolling |
| **2 fingers (pinch in/out)** | Zoom (discrete scroll wheel steps) | Native Windows pinch-to-zoom |
| **3 fingers (drag up / down)** | 3D Orbit around cursor point | Emulated `Win + Tab` / `Win + D` |
| **3 fingers (drag right / left)** | 3D Orbit around cursor point | Emulated live `Alt + Tab` / `Alt + Shift + Tab` |
| **4 fingers** | Untouched (keeps Windows setting) | Untouched (keeps Windows setting) |
| **`Ctrl + Alt + T`** | Manually pause CAD mode | Resume CAD mode (when CAD is focused) |

### System Tray Status

* **Green icon:** Active CAD mode (CAD window in focus; Windows 2-finger gestures temporarily disabled).
* **Blue icon:** Standby mode (non-CAD window in focus; native Windows 2-finger gestures restored, emulated 3-finger swipes active if enabled).
* **Gray icon:** Manually paused via global hotkey or tray menu (native Windows 2-finger gestures restored; emulated 3-finger swipes remain active while `emulate_windows_3f_gestures` is `true`).

## One-Time Windows 11 Setup

Because Windows 11 does not expose a documented public API for toggling built-in 3- and 4-finger swipes on the fly, configure the touchpad once in Windows Settings:

1. Open **Settings → Bluetooth & devices → Touchpad → Scroll & zoom** and keep **Drag two fingers to scroll** and **Pinch to zoom** turned **On** (TouchpadCAD toggles these automatically when entering/leaving CAD mode).
2. Expand **Three-finger gestures** and set **Swipes** to **Nothing** (TouchpadCAD emulates them outside CAD so they don't clash with 3-finger Orbit).
3. Expand **Four-finger gestures** and keep your preferred action (e.g., **Switch desktops**) — TouchpadCAD does not intercept four-finger gestures.

## Default CAD Profiles

| CAD Software | Process Name | Orbit | Pan |
| :--- | :--- | :--- | :--- |
| **Autodesk Inventor** | `inventor.exe` | `Shift` + Middle Mouse | Middle Mouse |
| **PTC Creo Parametric** | `xtop.exe`, `parametric.exe` | Middle Mouse | `Shift` + Middle Mouse |
| **SOLIDWORKS** | `sldworks.exe` | Middle Mouse | `Ctrl` + Middle Mouse |
| **Autodesk Fusion** | `fusion360.exe`, `fusion.exe` | `Shift` + Middle Mouse | Middle Mouse |

> **Pivot point tip:** In PTC Creo Parametric, toggle **Spin Center** off so the viewport orbits around the point under the cursor rather than the model center.

## System Requirements

* Windows 11 (64-bit) with a **Windows Precision Touchpad (PTP)**
* Python 3.10+ (only required for running from source or building your own executable)
* Windows 11 24H2 or newer is typically required for automatic toggling of 2-finger system gestures via `SystemParametersInfoW`

## Installation & Usage

1. Clone the repository and install dependencies:
   ```powershell
   pip install pystray pillow
   ```

2. Run the application:
   ```powershell
   python touchpad_cad.py
   ```

### CLI Flags

```powershell
python touchpad_cad.py --config path\to\config.json  # Use a custom config file path
python touchpad_cad.py --profile creo                # Override default_profile
python touchpad_cad.py --hotkey scrolllock           # Override global pause hotkey
python touchpad_cad.py --cad-exe freecad.exe         # Add an extra CAD executable name
python touchpad_cad.py --no-auto-focus               # Stay active in all windows
python touchpad_cad.py --no-auto-gestures            # Do not modify Windows 2-finger gestures
python touchpad_cad.py --no-beep                     # Disable audio feedback on pause/resume
python touchpad_cad.py --debug                       # Log status to console (or .log in .exe mode)
```

## Building a Standalone `.exe`

Package the script into a single console-free executable with PyInstaller:

```powershell
pip install pyinstaller
pyinstaller --onefile --noconsole --name TouchpadCAD touchpad_cad.py
```

The standalone executable will be generated at `dist\TouchpadCAD.exe`.

> **Running your CAD software as Administrator?** Windows UIPI blocks simulated input from standard processes to elevated windows. To start `TouchpadCAD.exe` silently with administrator privileges at logon (without a UAC prompt), launch it via **Windows Task Scheduler** with *Run with highest privileges* enabled.

## Configuration (`config.json`)

On first launch, a default `config.json` is automatically created next to `TouchpadCAD.exe` (or `touchpad_cad.py`). Existing configs are safely merged with new defaults when updated.

Edit and reload the file live from the system tray menu (**Öppna config.json** / **Ladda om config.json**):

```json
{
  "default_profile": "inventor",
  "hotkey": "ctrl+alt+t",
  "beep": true,
  "auto_gestures": true,
  "auto_focus": true,
  "restore_cursor_on_orbit": true,
  "emulate_windows_3f_gestures": true,
  "sensitivity": {
    "orbit": 1800.0,
    "pan": 1400.0,
    "pinch_zoom": 16.0
  },
  "deadzones": {
    "pan": 0.015,
    "pinch": 0.02,
    "orbit": 0.012,
    "motion": 0.0008,
    "win_3f_swipe": 0.045,
    "win_3f_alttab_step": 0.06
  },
  "timing": {
    "finger_settle_sec": 0.045,
    "release_timeout_sec": 0.15
  },
  "invert": {
    "x": false,
    "y": false,
    "zoom": false
  },
  "cad_processes": {
    "inventor.exe": "inventor",
    "xtop.exe": "creo",
    "parametric.exe": "creo",
    "sldworks.exe": "solidworks",
    "fusion360.exe": "fusion",
    "fusion.exe": "fusion"
  }
}
```
