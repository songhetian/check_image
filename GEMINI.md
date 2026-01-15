# GEMINI.md - Project Context: Desktop Monitor Tool

## Project Overview
This project is a **Desktop Monitor Tool** (实时桌面监控工具) developed in Python. It provides a real-time monitoring system that watches the user's desktop for specific visual triggers (target images). When a trigger is detected, the tool can play alert sounds and potentially automate desktop interactions.

### Main Technologies
- **Language:** Python 3
- **GUI Framework:** `tkinter` with `ttkthemes` (Arc theme) for a modern look.
- **Image Processing:** `opencv-python` (OpenCV) for template matching and `Pillow` for image handling.
- **Automation:** `pyautogui` for taking screenshots and potentially performing clicks.
- **Audio:** `pygame` for playing alert sounds.
- **System Tray:** `pystray` for background operation and easy access.
- **Concurrency:** `threading` to keep the GUI responsive while monitoring in the background.

### Architecture
- **GUI Thread:** Handles user interaction, configuration settings, and log display.
- **Monitoring Thread:** Runs a loop that periodically captures the screen, performs template matching against a target image, and triggers alerts if a match is found.
- **Configuration:** Settings (target image path, sound path, intervals) are persisted in `config.json`.

---

## Building and Running

### Prerequisites
- Python 3.6 or higher.
- Dependencies listed in `requirements.txt`.

### Running the Project
1. **Easy Start (Windows):**
   - Double-click `启动桌面监控工具.bat`. This script will automatically check for Python, install missing dependencies, and launch the application.
2. **Manual Start:**
   ```bash
   pip install -r requirements.txt
   python DesktopMonitor.py
   ```

### Building the Executable (Inferred)
The project appears to use `PyInstaller` for packaging, as evidenced by the `output/` directory structure.
To build the executable:
```bash
# Example command (verify specific needs)
pyinstaller --noconsole --name "DesktopMonitor" DesktopMonitor.py
```

---

## Key Files
- `DesktopMonitor.py`: Core application logic and UI implementation.
- `启动桌面监控工具.bat`: Convenience launcher for Windows users.
- `config.json` / `config_sample.json`: Configuration storage.
- `requirements.txt`: List of Python libraries required.
- `output/`: Contains the pre-built Windows executable.
- `DesktopMonitor.ahk`: AutoHotkey script (currently empty, possibly for future automation extensions).

---

## Development Conventions
- **UI Consistency:** Uses `ttkthemes` (Arc) for all standard widgets.
- **Thread Safety:** All heavy monitoring tasks must be run in separate threads to avoid freezing the `tkinter` main loop.
- **Error Handling:** Extensive use of `try...except` blocks in the monitoring loop and GUI handlers, with errors reported via the UI's log tab.
- **Configuration:** Always use `load_config()` and `save_config()` to maintain consistency between the UI state and `config.json`.
- **Localization:** UI labels and logs are primarily in Chinese.
