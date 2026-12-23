import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import json
import time
import threading
import ctypes
from ctypes import wintypes
from pynput import mouse, keyboard
from pynput.mouse import Button, Controller

# ============================================================
#  WinAPI: SendInput + WH_MOUSE_LL
# ============================================================
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WH_MOUSE_LL = 14
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_XBUTTON1 = 0x0001
WM_XBUTTON2 = 0x0002
LLMHF_INJECTED = 0x00000001

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_XDOWN = 0x0080
MOUSEEVENTF_XUP = 0x0100
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000
XBUTTON1 = 0x0001
XBUTTON2 = 0x0002


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class INPUT(ctypes.Structure):
    class _I(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT)]

    _anonymous_ = ("i",)
    _fields_ = [("type", wintypes.DWORD), ("i", _I)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


def send_input_mouse(dx=0, dy=0, mouseData=0, dwFlags=0):
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.mi.dx = int(dx)
    inp.mi.dy = int(dy)
    inp.mi.mouseData = mouseData
    inp.mi.dwFlags = dwFlags
    inp.mi.time = 0
    inp.mi.dwExtraInfo = None
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def get_pressed_buttons():
    res = []
    if user32.GetAsyncKeyState(0x01) & 0x8000:
        res.append("left")
    if user32.GetAsyncKeyState(0x02) & 0x8000:
        res.append("right")
    if user32.GetAsyncKeyState(0x04) & 0x8000:
        res.append("middle")
    if user32.GetAsyncKeyState(0x05) & 0x8000:
        res.append("x1")
    if user32.GetAsyncKeyState(0x06) & 0x8000:
        res.append("x2")
    return res


class MouseRecorderApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Mouse Recorder — Raw Delta (игровой режим)")
        self.root.geometry("640x620")

        self.events = []
        self.recording = False
        self.playing = False
        self.start_time = 0.0
        self.play_thread = None
        self.stop_play_flag = False

        self._lock = threading.Lock()
        self._pending = []

        self._last_raw_pos = None
        self._buttons_down = set()
        self._hook = None
        self._hook_proc = None
        self._hook_thread = None
        self._hook_ready = threading.Event()
        self._hook_ok = False
        self._pynput_listener = None

        # --- GUI ---
        frame = ttk.Frame(root, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)

        self.status_var = tk.StringVar(value="Готов  |  F7 — запись, F8 — стоп, F9 — воспроизведение")
        ttk.Label(frame, textvariable=self.status_var, font=("Arial", 12, "bold")).pack(pady=5)

        self.count_var = tk.StringVar(value="Событий: 0")
        ttk.Label(frame, textvariable=self.count_var).pack()

        self.buttons_var = tk.StringVar(value="Зажато: —")
        ttk.Label(frame, textvariable=self.buttons_var, foreground="#c792ea").pack()

        self.hook_var = tk.StringVar(value="Хук: не запущен")
        ttk.Label(frame, textvariable=self.hook_var, foreground="#8b93a7").pack()

        btn_frame = ttk.Frame(frame)
        btn_frame.pack(pady=10)

        self.rec_btn = ttk.Button(btn_frame, text="● Запись (F7)", command=self.start_recording)
        self.rec_btn.grid(row=0, column=0, padx=4)

        self.stop_btn = ttk.Button(btn_frame, text="■ Стоп (F8)", command=self.stop_recording, state=tk.DISABLED)
        self.stop_btn.grid(row=0, column=1, padx=4)

        self.play_btn = ttk.Button(btn_frame, text="▶ Воспроизвести (F9)", command=self.start_playback, state=tk.DISABLED)
        self.play_btn.grid(row=0, column=2, padx=4)

        self.stop_play_btn = ttk.Button(btn_frame, text="⏹ Стоп воспр.", command=self.stop_playback, state=tk.DISABLED)
        self.stop_play_btn.grid(row=0, column=3, padx=4)

        save_frame = ttk.Frame(frame)
        save_frame.pack(pady=4)
        ttk.Button(save_frame, text="💾 Сохранить", command=self.save_to_file).grid(row=0, column=0, padx=4)
        ttk.Button(save_frame, text="📂 Загрузить", command=self.load_from_file).grid(row=0, column=1, padx=4)

        opts = ttk.LabelFrame(frame, text="Настройки воспроизведения", padding=8)
        opts.pack(fill=tk.X, pady=8)

        self.mode_var = tk.StringVar(value="exact")
        ttk.Radiobutton(opts, text="Точные тайминги (1:1)", variable=self.mode_var, value="exact").pack(anchor=tk.W)
        ttk.Radiobutton(opts, text="Ускоренно (×2)", variable=self.mode_var, value="fast2").pack(anchor=tk.W)
        ttk.Radiobutton(opts, text="Мгновенно", variable=self.mode_var, value="instant").pack(anchor=tk.W)

        self.raw_delta_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opts, text="Raw Delta (игровой режим, относительные смещения)", variable=self.raw_delta_var).pack(anchor=tk.W, pady=(6, 0))

        self.interp_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts, text="Плавная интерполяция (медленнее)", variable=self.interp_var).pack(anchor=tk.W)

        self.move_filter_var = tk.IntVar(value=0)
        ttk.Label(opts, text="Фильтр движений по времени, мс (0 = всё):").pack(anchor=tk.W, pady=(6, 0))
        ttk.Entry(opts, textvariable=self.move_filter_var, width=8).pack(anchor=tk.W)

        log_frame = ttk.LabelFrame(frame, text="События (последние 300)", padding=5)
        log_frame.pack(fill=tk.BOTH, expand=True)
        self.log_text = tk.Text(log_frame, height=10, state=tk.DISABLED)
        self.log_text.pack(fill=tk.BOTH, expand=True)

        # Хоткеи (pynput) — на уровне приложения
        try:
            self.kb_listener = keyboard.Listener(on_press=self._on_key_press)
            self.kb_listener.daemon = True
            self.kb_listener.start()
        except Exception as e:
            self.set_status(f"Ошибка хоткеев: {e}")

        self.root.after(50, self._flush_pending)
        self.root.after(100, self._update_buttons_indicator)

        # Запуск низкоуровневого хука мыши
        self._start_hook_thread()

    # ---------- Hook ----------
    def _start_hook_thread(self):
        self._hook_ready.clear()
        self._hook_thread = threading.Thread(target=self._hook_loop, daemon=True)
        self._hook_thread.start()
        self._hook_ready.wait(timeout=2)
        if self._hook_ok:
            self.hook_var.set("Хук: WH_MOUSE_LL активен")
        else:
            self.hook_var.set("Хук: не запущен (fallback pynput)")

    def _hook_loop(self):
        try:
            self._hook_proc = HOOKPROC(self._hook_callback)
            self._hook = user32.SetWindowsHookExW(
                WH_MOUSE_LL, self._hook_proc, kernel32.GetModuleHandleW(None), 0
            )
            self._hook_ok = bool(self._hook)
            self._hook_ready.set()
            if not self._hook:
                return
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            self._hook_ok = False
            self._hook_ready.set()

    def _hook_callback(self, nCode, wParam, lParam):
        if nCode >= 0 and self.recording:
            try:
                data = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                if not (data.flags & LLMHF_INJECTED):
                    now = time.perf_counter() - self.start_time
                    x, y = data.pt.x, data.pt.y
                    dx = dy = 0
                    if self._last_raw_pos is not None:
                        dx = x - self._last_raw_pos[0]
                        dy = y - self._last_raw_pos[1]
                    self._last_raw_pos = (x, y)

                    if wParam == WM_MOUSEMOVE:
                        pressed = get_pressed_buttons()
                        self._buttons_down = set(pressed)
                        self._push_event({
                            "type": "move", "t": now, "x": x, "y": y,
                            "dx": dx, "dy": dy, "buttons": sorted(pressed),
                        })
                    elif wParam in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN, WM_XBUTTONDOWN):
                        if wParam == WM_LBUTTONDOWN:
                            bname = "left"
                        elif wParam == WM_RBUTTONDOWN:
                            bname = "right"
                        elif wParam == WM_MBUTTONDOWN:
                            bname = "middle"
                        else:
                            bname = "x1" if (data.mouseData >> 16) == WM_XBUTTON1 else "x2"
                        self._buttons_down.add(bname)
                        self._push_event({"type": "click", "t": now, "x": x, "y": y,
                                          "button": bname, "pressed": True,
                                          "buttons": sorted(self._buttons_down)})
                    elif wParam in (WM_LBUTTONUP, WM_RBUTTONUP, WM_MBUTTONUP, WM_XBUTTONUP):
                        if wParam == WM_LBUTTONUP:
                            bname = "left"
                        elif wParam == WM_RBUTTONUP:
                            bname = "right"
                        elif wParam == WM_MBUTTONUP:
                            bname = "middle"
                        else:
                            bname = "x1" if (data.mouseData >> 16) == WM_XBUTTON1 else "x2"
                        self._buttons_down.discard(bname)
                        self._push_event({"type": "click", "t": now, "x": x, "y": y,
                                          "button": bname, "pressed": False,
                                          "buttons": sorted(self._buttons_down)})
                    elif wParam == WM_MOUSEWHEEL:
                        delta = ctypes.c_short((data.mouseData >> 16) & 0xFFFF).value
                        self._push_event({"type": "scroll", "t": now, "x": x, "y": y,
                                          "dx": 0, "dy": delta,
                                          "buttons": sorted(get_pressed_buttons())})
            except Exception:
                pass
        return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

    # ---------- Хоткеи ----------
    def _on_key_press(self, key):
        try:
            if key == keyboard.Key.f7:
                self.root.after(0, self._hotkey_start_rec)
            elif key == keyboard.Key.f8:
                self.root.after(0, self._hotkey_stop)
            elif key == keyboard.Key.f9:
                self.root.after(0, self._hotkey_start_play)
        except Exception:
            pass

    def _hotkey_start_rec(self):
        if not self.recording and not self.playing:
            self.start_recording()

    def _hotkey_stop(self):
        if self.recording:
            self.stop_recording()
        elif self.playing:
            self.stop_playback()

    def _hotkey_start_play(self):
        if not self.recording and not self.playing and self.events:
            self.start_playback()

    # ---------- Буфер / UI ----------
    def _flush_pending(self):
        with self._lock:
            batch = self._pending
            self._pending = []
        for ev in batch:
            self.log_event(ev)
        if batch:
            self.update_count()
        self.root.after(50, self._flush_pending)

    def _push_event(self, ev):
        with self._lock:
            self.events.append(ev)
            self._pending.append(ev)

    def _update_buttons_indicator(self):
        try:
            pressed = get_pressed_buttons()
            if pressed:
                short = [{"left": "L", "right": "R", "middle": "M", "x1": "X1", "x2": "X2"}[b] for b in pressed]
                self.buttons_var.set("Зажато: " + " ".join(short))
            else:
                self.buttons_var.set("Зажато: —")
        except Exception:
            pass
        self.root.after(100, self._update_buttons_indicator)

    # ---------- Запись ----------
    def start_recording(self):
        if self.recording or self.playing:
            return
        self.events = []
        self._pending = []
        self._buttons_down = set()
        self._last_raw_pos = None
        self.update_count()
        self.set_status("● Идёт запись... (F8 — стоп)")
        self.recording = True
        self.rec_btn.config(state=tk.DISABLED)
        self.stop_btn.config(state=tk.NORMAL)
        self.play_btn.config(state=tk.DISABLED)
        self.start_time = time.perf_counter()

        # если хук не поднялся — fallback на pynput
        if not self._hook_ok:
            try:
                self._pynput_listener = mouse.Listener(
                    on_move=self._fallback_move,
                    on_click=self._fallback_click,
                    on_scroll=self._fallback_scroll,
                )
                self._pynput_listener.start()
            except Exception:
                pass

    def stop_recording(self):
        if not self.recording:
            return
        self.recording = False
        if self._pynput_listener:
            try:
                self._pynput_listener.stop()
            except Exception:
                pass
            self._pynput_listener = None
        self.set_status(f"Запись остановлена. Событий: {len(self.events)}")
        self.rec_btn.config(state=tk.NORMAL)
        self.stop_btn.config(state=tk.DISABLED)
        if self.events:
            self.play_btn.config(state=tk.NORMAL)

    # fallback (если хук не активен)
    def _fallback_move(self, x, y):
        if not self.recording:
            return
        now = time.perf_counter() - self.start_time
        dx = dy = 0
        if self._last_raw_pos is not None:
            dx = x - self._last_raw_pos[0]
            dy = y - self._last_raw_pos[1]
        self._last_raw_pos = (x, y)
        pressed = get_pressed_buttons()
        self._push_event({"type": "move", "t": now, "x": x, "y": y,
                          "dx": dx, "dy": dy, "buttons": sorted(pressed)})

    def _fallback_click(self, x, y, button, pressed):
        if not self.recording:
            return
        now = time.perf_counter() - self.start_time
        name = button.name if hasattr(button, "name") else str(button)
        if pressed:
            self._buttons_down.add(name)
        else:
            self._buttons_down.discard(name)
        self._push_event({"type": "click", "t": now, "x": x, "y": y,
                          "button": name, "pressed": bool(pressed),
                          "buttons": sorted(self._buttons_down)})

    def _fallback_scroll(self, x, y, dx, dy):
        if not self.recording:
            return
        now = time.perf_counter() - self.start_time
        self._push_event({"type": "scroll", "t": now, "x": x, "y": y,
                          "dx": dx, "dy": dy, "buttons": sorted(get_pressed_buttons())})

    def update_count(self):
        self.count_var.set(f"Событий: {len(self.events)}")

    def log_event(self, ev):
        line = f"{ev['t']*1000:8.1f}ms  {ev['type']:6}  "
        if ev['type'] == 'move':
            line += f"({ev['x']}, {ev['y']}) d=({ev.get('dx', 0)}, {ev.get('dy', 0)})"
            if ev.get("buttons"):
                line += f"  [{','.join(ev['buttons'])}]"
        elif ev['type'] == 'click':
            line += f"({ev['x']}, {ev['y']}) {ev['button']} {'↓' if ev['pressed'] else '↑'}"
        elif ev['type'] == 'scroll':
            line += f"({ev['x']}, {ev['y']}) dy={ev['dy']}"
        self.log_text.config(state=tk.NORMAL)
        self.log_text.insert(tk.END, line + "\n")
        if int(self.log_text.index('end-1c').split('.')[0]) > 300:
            self.log_text.delete('1.0', '2.0')
        self.log_text.see(tk.END)
        self.log_text.config(state=tk.DISABLED)

    # ---------- Воспроизведение ----------
    def start_playback(self):
        if not self.events or self.playing or self.recording:
            return
        for flag in (MOUSEEVENTF_LEFTUP, MOUSEEVENTF_RIGHTUP, MOUSEEVENTF_MIDDLEUP):
            send_input_mouse(dwFlags=flag)
        self.playing = True
        self.stop_play_flag = False
        self.set_status("▶ Воспроизведение... (F8 — стоп)")
        self.rec_btn.config(state=tk.DISABLED)
        self.play_btn.config(state=tk.DISABLED)
        self.stop_play_btn.config(state=tk.NORMAL)
        self.stop_btn.config(state=tk.DISABLED)
        self.play_thread = threading.Thread(target=self._playback_worker, daemon=True)
        self.play_thread.start()

    def stop_playback(self):
        if not self.playing:
            return
        self.stop_play_flag = True

    @staticmethod
    def _precise_sleep(target_time):
        while True:
            now = time.perf_counter()
            rem = target_time - now
            if rem <= 0:
                return
            if rem > 0.002:
                time.sleep(rem - 0.001)

    def _playback_worker(self):
        mode = self.mode_var.get()
        speed = 1.0
        if mode == "fast2":
            speed = 2.0
        elif mode == "instant":
            speed = 1000.0
        use_raw = self.raw_delta_var.get()

        start = time.perf_counter()
        currently_down = set()

        try:
            for ev in self.events:
                if self.stop_play_flag:
                    break
                target = start + ev["t"] / speed
                if mode != "instant":
                    self._precise_sleep(target)

                t = ev["type"]

                if t == "move":
                    want = set(ev.get("buttons", ()))
                    if want != currently_down:
                        for bname in want - currently_down:
                            self._send_button(bname, True)
                            currently_down.add(bname)
                        for bname in currently_down - want:
                            self._send_button(bname, False)
                            currently_down.discard(bname)

                    if use_raw:
                        dx = int(ev.get("dx", 0))
                        dy = int(ev.get("dy", 0))
                        if dx or dy:
                            send_input_mouse(dx=dx, dy=dy, dwFlags=MOUSEEVENTF_MOVE)
                    else:
                        sw = user32.GetSystemMetrics(0)
                        sh = user32.GetSystemMetrics(1)
                        nx = int(ev["x"] * 65535 / max(sw - 1, 1))
                        ny = int(ev["y"] * 65535 / max(sh - 1, 1))
                        send_input_mouse(dx=nx, dy=ny, dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE)

                elif t == "click":
                    self._send_button(ev["button"], ev["pressed"])
                    if ev["pressed"]:
                        currently_down.add(ev["button"])
                    else:
                        currently_down.discard(ev["button"])

                elif t == "scroll":
                    delta = int(ev.get("dy", 0))
                    if delta:
                        send_input_mouse(mouseData=ctypes.c_uint32(delta).value, dwFlags=MOUSEEVENTF_WHEEL)

        finally:
            for bname in list(currently_down):
                self._send_button(bname, False)
            self.root.after(0, self._playback_finished)

    @staticmethod
    def _send_button(bname, pressed):
        if bname == "left":
            send_input_mouse(dwFlags=MOUSEEVENTF_LEFTDOWN if pressed else MOUSEEVENTF_LEFTUP)
        elif bname == "right":
            send_input_mouse(dwFlags=MOUSEEVENTF_RIGHTDOWN if pressed else MOUSEEVENTF_RIGHTUP)
        elif bname == "middle":
            send_input_mouse(dwFlags=MOUSEEVENTF_MIDDLEDOWN if pressed else MOUSEEVENTF_MIDDLEUP)
        elif bname == "x1":
            send_input_mouse(mouseData=XBUTTON1, dwFlags=MOUSEEVENTF_XDOWN if pressed else MOUSEEVENTF_XUP)
        elif bname == "x2":
            send_input_mouse(mouseData=XBUTTON2, dwFlags=MOUSEEVENTF_XDOWN if pressed else MOUSEEVENTF_XUP)

    def _playback_finished(self):
        self.playing = False
        self.set_status("Готов  |  F7 — запись, F8 — стоп, F9 — воспроизведение")
        self.rec_btn.config(state=tk.NORMAL)
        self.play_btn.config(state=tk.NORMAL if self.events else tk.DISABLED)
        self.stop_play_btn.config(state=tk.DISABLED)
        self.stop_play_flag = False

    # ---------- Файлы ----------
    def save_to_file(self):
        if not self.events:
            messagebox.showwarning("Нет данных", "Сначала запишите события.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".json",
            filetypes=[("JSON файлы", "*.json"), ("Все файлы", "*.*")]
        )
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"version": 5, "events": self.events}, f, ensure_ascii=False)
        self.set_status(f"Сохранено: {len(self.events)} событий → {path}")

    def load_from_file(self):
        path = filedialog.askopenfilename(
            filetypes=[("JSON файлы", "*.json"), ("Все файлы", "*.*")]
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.events = data.get("events", [])
            self.update_count()
            self.play_btn.config(state=tk.NORMAL if self.events else tk.DISABLED)
            self.log_text.config(state=tk.NORMAL)
            self.log_text.delete("1.0", tk.END)
            self.log_text.config(state=tk.DISABLED)
            for ev in self.events[-300:]:
                self.log_event(ev)
            self.set_status(f"Загружено: {len(self.events)} событий")
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось загрузить файл:\n{e}")

    def set_status(self, text):
        self.status_var.set(text)


if __name__ == "__main__":
    root = tk.Tk()
    app = MouseRecorderApp(root)
    root.mainloop()
