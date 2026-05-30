# GIF Screen Maker

A small Windows utility to record a region of the screen and export it as an optimized GIF, powered by ffmpeg. Pick a region (numeric fields, draw, or fullscreen), hit a global hotkey, and get a palette-optimized GIF saved to `exports/`.

Windows only by design: it relies on `ctypes.windll`, `winsound`, and Tk transparent-color overlays.

## Features

- Region selection by numbers (pixels or `%`), interactive draw, or fullscreen
- Live on-screen overlay showing the capture region and its size
- Global hotkey to start/stop (default `F9`)
- Palette generation + dithering, optional downscale and film grain, via ffmpeg
- Everything configurable from `config.json`

## Requirements

- Windows
- Python 3 (with Tk, included in the standard Windows installer)
- ffmpeg (not bundled, see below)
- Python packages: `mss`, `keyboard`

```
pip install -r requirements.txt
```

The `keyboard` package registers a global hotkey and may require running with elevated privileges on some systems.

## ffmpeg

ffmpeg is **not** included in this repo. Download a Windows build (e.g. from [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) or [BtbN](https://github.com/BtbN/FFmpeg-Builds/releases)) and place the executable at:

```
lib/ffmpeg.exe
```

## Usage

```
py main.py
```

or double-click `run.bat`. To launch without a console window use `launch.vbs`, and run `create-shortcut.ps1` to drop a desktop shortcut.

Set the region, press the toggle button or the hotkey to start, press again to stop. The GIF is exported to `exports/` and Explorer opens with the file selected.

## Configuration

All behavior lives in `config.json`:

- `region` / `monitor` — default region and which monitor to capture
- `capture.fps`, `capture.max_duration_seconds` — frame rate and auto-stop
- `export` — `scale_factor` / `scale_width`, `max_colors`, `dither`, `grain`, `loop`, plus `extra_ffmpeg_args` for anything custom
- `output` — destination directory and filename prefix
- `hotkey`, `sound`, `overlay` — hotkey binding, beep on start/stop, overlay colors

## License

[MIT](LICENSE). Note that ffmpeg, which you download separately, is licensed under the GPL/LGPL.
