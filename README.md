# TouchpadCAD

Control the 3D viewport camera in CAD software directly from a standard Windows 11 Precision Touchpad — no extra hardware or third-party drivers required.

**TouchpadCAD** reads raw multi-finger touch data directly from your touchpad via the Windows Raw Input API and `hid.dll`, translates gestures using deadzones and gesture locking, and sends low-latency mouse and keyboard input (`SendInput`) to your active CAD application. It runs quietly in the system tray and automatically switches between CAD navigation and your normal Windows touchpad gestures as you move between windows.

## Features

* **Natural 3D navigation on a touchpad:** Two-finger drag to pan, two-finger pinch to zoom, and three-finger drag to 3D orbit — while single-finger cursor movement works normally.
* **Gesture locking & deadzones:** Prevents accidental inputs and double commands using start deadzones, micro-jitter filtering, a finger-count settle delay, and mode locking between pan and pinch-zoom during an active gesture.
* **Preserved Orbit pivot point:** Automatically restores the cursor to its starting position after a three-finger orbit so the pointer stays over your target geometry across multiple strokes instead of drifting into empty space.
* **Automatic focus detection & profile switching:** Activates automatically only when a supported CAD window is in focus and switches shortcuts per application (Inventor, Creo, SOLIDWORKS, and Fusion).
* **Automatic Windows gesture toggling:** Temporarily disables built-in Windows 2- and 3-finger gestures in CAD mode and restores them immediately when you switch windows, pause, or exit.
* **System tray icon & global hotkey:** Manually pause or resume anytime with `Ctrl+Alt+T` (configurable), switch CAD profiles, or reload settings straight from the tray menu.
* **Live configuration (`config.json`):** Tune sensitivity, deadzones, axis inversion, and custom CAD process names without rebuilding the executable, with live reload from the system tray.

## Gestures

| Gesture | CAD Action |
| :--- | :--- |
| **1 finger** | Normal mouse cursor |
| **2 fingers (drag)** | Pan |
| **2 fingers (pinch in/out)** | Zoom (discrete scroll wheel steps) |
| **3 fingers (drag)** | 3D Orbit around the point under the cursor |
| **`Ctrl + Alt + T`** | Manually pause / resume CAD control |

### System Tray Status

* **Green icon:** Active CAD mode (CAD window in focus; Windows system gestures temporarily disabled).
* **Blue icon:** Standby mode (non-CAD window in focus; standard Windows gestures active).
* **Gray icon:** Manually paused via global hotkey or tray menu.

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
* Windows 11 24H2 or newer is recommended for automatic toggling of 2-finger system gestures via `SystemParametersInfoW`

## Installation & Usage

1. Clone the repository and install dependencies:
   ```powershell
   pip install pystray pillow
   ```

2. Run the application:
   ```powershell
   python touchpad_cad.py
   ```

### Useful CLI Flags

```powershell
python touchpad_cad.py --debug              # Log focus changes, gestures, and status
python touchpad_cad.py --profile creo       # Set the default CAD profile
python touchpad_cad.py --hotkey scrolllock  # Change the global pause hotkey
python touchpad_cad.py --no-auto-focus      # Stay active in all windows
python touchpad_cad.py --no-auto-gestures   # Do not modify Windows system gestures
python touchpad_cad.py --no-beep            # Disable audio feedback on pause/resume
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

On first launch, a default `config.json` is automatically created next to `TouchpadCAD.exe` (or `touchpad_cad.py`). Edit sensitivity, deadzones, settle timing, axis inversion, or add additional CAD executables under `cad_processes`.

You can open and reload the configuration live from the system tray menu (**Öppna config.json** / **Ladda om config.json**).

```json
{
  "default_profile": "inventor",
  "hotkey": "ctrl+alt+t",
  "beep": true,
  "auto_gestures": true,
  "auto_focus": true,
  "restore_cursor_on_orbit": true,
  "sensitivity": {
    "orbit": 1800.0,
    "pan": 1400.0,
    "pinch_zoom": 16.0
  },
  "deadzones": {
    "pan": 0.015,
    "pinch": 0.02,
    "orbit": 0.012,
    "motion": 0.0008
  }
}
```
