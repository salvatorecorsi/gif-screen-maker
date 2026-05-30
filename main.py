import ctypes
import json
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

import tkinter as tk
from tkinter import ttk

import mss
import keyboard

try:
    import winsound
except ImportError:
    winsound = None

BASE = Path(__file__).resolve().parent
FFMPEG = BASE / "lib" / "ffmpeg.exe"
CONFIG_PATH = BASE / "config.json"


def enable_dpi_awareness():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def system_dpi():
    hdc = ctypes.windll.user32.GetDC(0)
    dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 88)
    ctypes.windll.user32.ReleaseDC(0, hdc)
    return dpi or 96


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def build_ffmpeg_command(config, width, height, output_path):
    cap = config["capture"]
    exp = config["export"]
    fps = cap["fps"]

    palette = (
        "split[a][b];"
        f"[a]palettegen=max_colors={exp['max_colors']}:stats_mode={exp['stats_mode']}[p];"
        f"[b][p]paletteuse=dither={exp['dither']}"
    )
    pre = []
    if exp.get("scale_width", 0) > 0:
        pre.append(f"scale={exp['scale_width']}:-1:flags=lanczos")
    elif 0 < exp.get("scale_factor", 1) < 1:
        f = exp["scale_factor"]
        pre.append(f"scale=trunc(iw*{f}):trunc(ih*{f}):flags=lanczos")
    if exp.get("grain", 0) > 0:
        flags = "t+u" if exp.get("grain_animated") else "u"
        pre.append(f"noise=alls={exp['grain']}:allf={flags}")
    vf = (",".join(pre) + "," if pre else "") + palette

    return [
        str(FFMPEG), "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-framerate", str(fps),
        "-i", "-",
        "-vf", vf,
        "-loop", str(exp["loop"]),
        *exp.get("extra_ffmpeg_args", []),
        str(output_path),
    ]


class Recorder:
    def __init__(self):
        self.config = load_config()
        with mss.mss() as sct:
            self.monitor = sct.monitors[self.config["monitor"]]
        self.recording = False
        self.stop_event = threading.Event()
        self.toggle_pending = False
        self.capture_thread = None

        self.root = tk.Tk()
        self.root.tk.call("tk", "scaling", system_dpi() / 72.0)
        self.root.title("GIF Screen Maker")
        self.root.attributes("-topmost", True)
        self.root.resizable(False, False)

        self._build_controls()
        self._build_overlay()
        self._bind_hotkey()

        self.root.after(50, self._poll_toggle)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._refresh_overlay()

    def _build_controls(self):
        r = self.config["region"]
        self.var_x = tk.StringVar(value=str(r["x"]))
        self.var_y = tk.StringVar(value=str(r["y"]))
        self.var_w = tk.StringVar(value=str(r["width"]))
        self.var_h = tk.StringVar(value=str(r["height"]))
        for v in (self.var_x, self.var_y, self.var_w, self.var_h):
            v.trace_add("write", lambda *_: self._refresh_overlay())

        frame = ttk.Frame(self.root, padding=12)
        frame.grid()

        fields = [("X", self.var_x), ("Y", self.var_y), ("W", self.var_w), ("H", self.var_h)]
        for i, (label, var) in enumerate(fields):
            ttk.Label(frame, text=label).grid(row=0, column=i * 2, padx=(0, 4))
            ttk.Entry(frame, textvariable=var, width=6).grid(row=0, column=i * 2 + 1, padx=(0, 10))

        ttk.Button(frame, text="Fullscreen", command=self._set_fullscreen).grid(
            row=1, column=0, columnspan=2, sticky="we", pady=(10, 0)
        )
        ttk.Button(frame, text="Draw", command=self._start_draw).grid(
            row=1, column=2, columnspan=2, sticky="we", pady=(10, 0), padx=(0, 10)
        )
        self.toggle_button = ttk.Button(frame, text="Start (F9)", command=self._request_toggle)
        self.toggle_button.grid(row=1, column=4, columnspan=4, sticky="we", pady=(10, 0))

        self.status = ttk.Label(frame, text="Pronto", foreground="#666")
        self.status.grid(row=2, column=0, columnspan=8, sticky="w", pady=(10, 0))

    def _build_overlay(self):
        self.overlay = tk.Toplevel(self.root)
        self.overlay.overrideredirect(True)
        self.overlay.attributes("-topmost", True)
        tc = self.config["overlay"]["transparent_color"]
        self.overlay.attributes("-transparentcolor", tc)
        self.overlay.config(bg=tc)
        self.canvas = tk.Canvas(self.overlay, bg=tc, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)

    def _refresh_overlay(self):
        region = self._read_region()
        if not region:
            return
        x, y, w, h = region
        if w < 2 or h < 2:
            return
        ov = self.config["overlay"]
        self.overlay.geometry(f"{w}x{h}+{x}+{y}")
        self.canvas.delete("all")
        bw = ov["border_width"]
        self.canvas.create_rectangle(
            bw, bw, w - bw, h - bw,
            outline=ov["border_color"], width=bw, fill=ov["transparent_color"],
        )
        self.canvas.create_text(
            8, 8, anchor="nw", text=f"{w}x{h}", fill=ov["border_color"],
            font=("Consolas", 11, "bold"),
        )

    def _resolve(self, raw, reference, offset=0):
        raw = raw.strip()
        if raw.endswith("%"):
            return offset + round(float(raw[:-1]) / 100 * reference)
        return int(raw)

    def _read_region(self):
        mon = self.monitor
        try:
            return (
                self._resolve(self.var_x.get(), mon["width"], mon["left"]),
                self._resolve(self.var_y.get(), mon["height"], mon["top"]),
                self._resolve(self.var_w.get(), mon["width"]),
                self._resolve(self.var_h.get(), mon["height"]),
            )
        except ValueError:
            return None

    def _set_fullscreen(self):
        with mss.mss() as sct:
            self.monitor = sct.monitors[self.config["monitor"]]
        self.var_x.set("0%")
        self.var_y.set("0%")
        self.var_w.set("100%")
        self.var_h.set("100%")

    def _start_draw(self):
        if self.recording:
            return
        with mss.mss() as sct:
            self.monitor = sct.monitors[self.config["monitor"]]
        mon = self.monitor
        self.overlay.withdraw()
        self.draw_rect = None
        self.sel = tk.Toplevel(self.root)
        self.sel.overrideredirect(True)
        self.sel.attributes("-topmost", True)
        self.sel.attributes("-alpha", 0.3)
        self.sel.geometry(f"{mon['width']}x{mon['height']}+{mon['left']}+{mon['top']}")
        self.sel_canvas = tk.Canvas(self.sel, bg="#101010", highlightthickness=0, cursor="crosshair")
        self.sel_canvas.pack(fill="both", expand=True)
        self.sel_canvas.bind("<ButtonPress-1>", self._draw_press)
        self.sel_canvas.bind("<B1-Motion>", self._draw_motion)
        self.sel_canvas.bind("<ButtonRelease-1>", self._draw_release)
        self.sel.bind("<Escape>", lambda _: self._end_draw())
        self.sel.focus_force()

    def _draw_press(self, event):
        self.draw_start = (event.x, event.y)
        if self.draw_rect:
            self.sel_canvas.delete(self.draw_rect)
            self.draw_rect = None

    def _draw_motion(self, event):
        if self.draw_rect:
            self.sel_canvas.delete(self.draw_rect)
        x0, y0 = self.draw_start
        self.draw_rect = self.sel_canvas.create_rectangle(
            x0, y0, event.x, event.y,
            outline=self.config["overlay"]["border_color"], width=2,
        )

    def _draw_release(self, event):
        x0, y0 = self.draw_start
        mon = self.monitor
        x = min(x0, event.x) + mon["left"]
        y = min(y0, event.y) + mon["top"]
        w = abs(event.x - x0)
        h = abs(event.y - y0)
        self._end_draw()
        if w >= 2 and h >= 2:
            self.var_x.set(str(x))
            self.var_y.set(str(y))
            self.var_w.set(str(w))
            self.var_h.set(str(h))

    def _end_draw(self):
        if getattr(self, "sel", None):
            self.sel.destroy()
            self.sel = None
        self.overlay.deiconify()

    def _bind_hotkey(self):
        keyboard.add_hotkey(self.config["hotkey"], self._request_toggle)

    def _request_toggle(self):
        self.toggle_pending = True

    def _poll_toggle(self):
        if self.toggle_pending:
            self.toggle_pending = False
            if self.recording:
                self._stop_recording()
            else:
                self._start_recording()
        self.root.after(50, self._poll_toggle)

    def _beep(self, start):
        if self.config.get("sound") and winsound:
            winsound.Beep(880 if start else 440, 120)

    def _start_recording(self):
        region = self._read_region()
        if not region or region[2] < 2 or region[3] < 2:
            self.status.config(text="Regione non valida", foreground="#c00")
            return
        x, y, w, h = region
        self.recording = True
        self.stop_event.clear()
        self.overlay.withdraw()
        self._show_shade(x, y, w, h)
        self.toggle_button.config(text="Stop (F9)")
        self.status.config(text=f"\u25cf REC  {w}x{h}", foreground="#c00")
        self._beep(True)
        self.capture_thread = threading.Thread(
            target=self._capture_loop, args=(x, y, w, h), daemon=True
        )
        self.capture_thread.start()

    def _stop_recording(self):
        if not self.recording:
            return
        self.status.config(text="Esporto la GIF...", foreground="#a60")
        self.stop_event.set()

    def _capture_loop(self, x, y, w, h):
        cap = self.config["capture"]
        fps = cap["fps"]
        max_frames = int(cap["max_duration_seconds"] * fps) if cap["max_duration_seconds"] else 0
        interval = 1.0 / fps

        out_dir = (BASE / self.config["output"]["directory"]).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        output_path = out_dir / f"{self.config['output']['filename_prefix']}-{stamp}.gif"

        cmd = build_ffmpeg_command(self.config, w, h, output_path)
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )

        region = {"left": x, "top": y, "width": w, "height": h}
        frames = 0
        next_t = time.perf_counter()
        with mss.mss() as sct:
            while not self.stop_event.is_set():
                shot = sct.grab(region)
                try:
                    proc.stdin.write(shot.rgb)
                except (BrokenPipeError, OSError):
                    break
                frames += 1
                if max_frames and frames >= max_frames:
                    break
                next_t += interval
                sleep = next_t - time.perf_counter()
                if sleep > 0:
                    time.sleep(sleep)
                else:
                    next_t = time.perf_counter()

        try:
            proc.stdin.close()
        except OSError:
            pass
        proc.wait()
        self.root.after(0, lambda: self._on_finished(output_path, frames))

    def _show_shade(self, x, y, w, h):
        mon = self.monitor
        ov = self.config["overlay"]
        tc = ov["transparent_color"]
        self.shade = tk.Toplevel(self.root)
        self.shade.overrideredirect(True)
        self.shade.attributes("-topmost", True)
        self.shade.attributes("-alpha", 0.3)
        self.shade.attributes("-transparentcolor", tc)
        self.shade.geometry(f"{mon['width']}x{mon['height']}+{mon['left']}+{mon['top']}")
        canvas = tk.Canvas(self.shade, bg="black", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        rx, ry = x - mon["left"], y - mon["top"]
        canvas.create_rectangle(rx, ry, rx + w, ry + h, fill=tc, outline="")
        canvas.create_rectangle(
            rx - 2, ry - 2, rx + w + 2, ry + h + 2,
            outline=ov["border_color"], width=2,
        )
        self.shade.update_idletasks()

    def _hide_shade(self):
        if getattr(self, "shade", None):
            self.shade.destroy()
            self.shade = None

    def _on_finished(self, output_path, frames):
        self.recording = False
        self._beep(False)
        self._hide_shade()
        self.overlay.deiconify()
        self.toggle_button.config(text="Start (F9)")
        try:
            size_kb = output_path.stat().st_size / 1024
            self.status.config(
                text=f"Salvato: {output_path.name}  ({frames} frame, {size_kb:.0f} KB)",
                foreground="#080",
            )
            subprocess.Popen(["explorer", "/select,", str(output_path)])
            self.root.after(600, self._on_close)
        except OSError:
            self.status.config(text="Errore in esportazione", foreground="#c00")

    def _on_close(self):
        self.stop_event.set()
        try:
            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    enable_dpi_awareness()
    Recorder().run()
