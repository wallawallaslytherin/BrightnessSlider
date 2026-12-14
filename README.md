# Brightness Slider

Adjust brightness and blue light from the Windows system tray. Save a comfortable setting for reading, switch to a warmer screen at night, or assign a preset to an app.

**[Download Brightness Slider for Windows x64](https://github.com/wallawallaslytherin/BrightnessSlider/releases/latest/download/BrightnessSlider.exe)**

Save the single executable wherever you like and double-click it. No installer or separate Python installation is needed. Brightness Slider changes the displayed image, not the physical backlight of your monitor.

## Using the tray

- Click the sun icon to show or hide the sliders. Brightness ranges from 10% to 100%.
- Right-click the sun to select a preset or open **Color and settings**. Adjust contrast, saturation, temperature, RGB channels and grayscale there.
- Middle-click the sun to pause or resume the effect. Choose **Exit** from the menu to stop the app and release its display effect.

## Presets

The first launch starts at 100% brightness with no blue light filter. Choose a preset from the drop-down or adjust the sliders and select **Save as…** to create your own.

| Preset | Brightness | Blue light filter |
| --- | ---: | ---: |
| Daylight | 100% | 0% |
| Everyday | 85% | 50% |
| Reading | 70% | 60% |
| Late Night | 45% | 80% |
| Deep Red | 25% | 95% |

Use **Manage** to edit, reorder, import or export presets. In **Shortcuts**, assign a key combination to a preset or action. In **Rules**, select a preset and add a schedule or browse for an application.

Settings and local logs are stored in %LOCALAPPDATA%\BrightnessSlider. To reset everything, exit the app and rename that folder before reopening it.

## Run from source

On Windows x64 with Python installed, open PowerShell in the source folder:

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe brightness.py
~~~

## Build the Windows executable

~~~powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller --onefile --windowed --disable-windowed-traceback --name BrightnessSlider --icon sun.ico brightness.py
~~~

The executable is written to dist\BrightnessSlider.exe.
