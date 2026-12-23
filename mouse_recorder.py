import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import json
import time
import threading
import ctypes
from pynput import mouse, keyboard
from pynput.mouse import Button, Controller
import pydirectinput

# ---------- WinAPI: чтение состояния кнопок мыши ----------
user32 = ctypes.windll.user32

VK_LBUTTON = 0x01
VK_RBUTTON = 0x02
VK_MBUTTON = 0x04
VK_XBUTTON1 = 0x05
VK_XBUTTON2 = 0x06


def get_pressed_buttons():
    res = []
    if user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000:
        res.append("left")
    if user32.GetAsyncKeyState(VK_RBUTTON) & 0x8000:
        res.append("right")
    if user32.GetAsyncKeyState(VK_MBUTTON) & 0x8000:
        res.append("middle")
    if user32.GetAsyncKeyState(VK_XBUTTON1) & 0x8000:
        res.append("x1")
    if user32.GetAsyncKeyState(VK_XBUTTON2) & 0x8000:
        res.append("x2")
    return res


# ---------- pydirectinput: настройки для игр ----------
pydirectinput.FAILSAFE = False   # не падать при движении в угол экрана
pydirectinput.PAUSE = 0.005      # пауза между вызовами (по умолчанию 0.1 — слишком медленно)


class MouseRecorderApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Mouse Recorder — дословная запись (игровой режим)")
        self.root.geometry("580x560")

        self.events = []
        self.recording = False
        self.playing = False
        self.start_time = 0.0
        self.listener = None
        self.kb_listener = None
        self.mouse_controller = Controller()
        self.play_thread = None
        self.stop_play_flag = False

        self._lock = threading.Lock()
        self._pending = []

        self._buttons_down = set()
        self._last_recorded_pos = None
        self._last_move_t = 0.0

        # --- GUI ---
        frame = ttk.Frame(root, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)

        self.status_var = tk.StringVar(value="Готов  |  F7 — запись, F8 — стоп, F9 — воспроизведение")
        ttk.Label(frame, textvariable=self.status_var, font=("Arial", 12, "bold")).pack(pady=5)

        self.count_var = tk.StringVar(value="Событий: 0")
        ttk.Label(frame, textvariable=self.count_var).pack()

        self.buttons_var = tk.StringVar(value="Зажато: —")
        ttk.Label(frame, textvariable=self.buttons_var, foreground="#c792ea").pack()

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

        self.interp_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opts, text="Плавная интерполяция движений (drag-safe)", variable=self.interp_var).pack(anchor=tk.W, pady=(6, 0))

        self.delta_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opts, text="Игровой режим: относительные дельты (для drag в играх)", variable=self.delta_var).pack(anchor=tk.W)

        self.move_filter_var = tk.IntVar(value=0)
        ttk.Label(opts, text="Фильтр движений по времени, мс (0 = всё):").pack(anchor=tk.W, pady=(6, 0))
        ttk.Entry(opts, textvariable=self.move_filter_var, width=8).pack(anchor=tk.W)

        log_frame = ttk.LabelFrame(frame, text="События (последние 300)", padding=5)
        log_frame.pack(fill=tk.BOTH, expand=True)
        self.log_text = tk.Text(log_frame, height=10, state=tk.DISABLED)
        self.log_text.pack(fill=tk.BOTH, expand=True)

        self.kb_listener = keyboard.Listener(on_press=self._on_key_press)
        self.kb_listener.daemon = True
        self.kb_listener.start()

        self.root.after(50, self._flush_pending)
        self.root.after(100, self._update_buttons_indicator)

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

    def start_recording(self):
        if self.recording or self.playing:
            return
        self.events = []
        self._pending = []
        self._buttons_down = set()
        self._last_recorded_pos = None
        self._last_move_t = 0.0
        self.update_count()
        self.set_status("● Идёт запись... (F8 — стоп)")
        self.recording = True
        self.rec_btn.config(state=tk.DISABLED)
        self.stop_btn.config(state=tk.NORMAL)
        self.play_btn.config(state=tk.DISABLED)

        self.start_time = time.perf_counter()
        try:
            x, y = self.mouse_controller.position
            btns = get_pressed_buttons()
            self._buttons_down = set(btns)
            self._push_event({"type": "move", "t": 0.0, "x": x, "y": y, "buttons": sorted(self._buttons_down)})
            self._last_recorded_pos = (x, y)
        except Exception:
            pass

        self.listener = mouse.Listener(
            on_move=self._on_move,
            on_click=self._on_click,
            on_scroll=self._on_scroll
        )
        self.listener.start()

    def stop_recording(self):
        if not self.recording:
            return
        self.recording = False
        if self.listener:
            self.listener.stop()
            self.listener = None
        for bname in list(self._buttons_down):
            try:
                self.mouse_controller.release(self._map_button(bname))
            except Exception:
                pass
        self._buttons_down.clear()
        self.set_status(f"Запись остановлена. Событий: {len(self.events)}")
        self.rec_btn.config(state=tk.NORMAL)
        self.stop_btn.config(state=tk.DISABLED)
        if self.events:
            self.play_btn.config(state=tk.NORMAL)

    def _on_move(self, x, y):
        if not self.recording:
            return
        try:
            min_dt_ms = self.move_filter_var.get()
        except Exception:
            min_dt_ms = 0
        now = time.perf_counter() - self.start_time
        if min_dt_ms > 0 and (now - self._last_move_t) * 1000 < min_dt_ms:
            return
        self._last_move_t = now
        self._last_recorded_pos = (x, y)
        pressed_now = set(get_pressed_buttons())
        self._buttons_down = pressed_now
        self._push_event({"type": "move", "t": now, "x": x, "y": y, "buttons": sorted(pressed_now)})

    def _on_click(self, x, y, button, pressed):
        if not self.recording:
            return
        t = time.perf_counter() - self.start_time
        name = button.name if hasattr(button, "name") else str(button)
        if pressed:
            self._buttons_down.add(name)
        else:
            self._buttons_down.discard(name)
        pressed_now = set(get_pressed_buttons())
        if pressed:
            pressed_now.add(name)
        else:
            pressed_now.discard(name)
        self._buttons_down = pressed_now
        self._push_event({
            "type": "click",
            "t": t,
            "x": x,
            "y": y,
            "button": name,
            "pressed": bool(pressed),
            "buttons": sorted(pressed_now),
        })

    def _on_scroll(self, x, y, dx, dy):
        if not self.recording:
            return
        t = time.perf_counter() - self.start_time
        self._push_event({
            "type": "scroll",
            "t": t,
            "x": x,
            "y": y,
            "dx": dx,
            "dy": dy,
            "buttons": sorted(get_pressed_buttons()),
        })

    def update_count(self):
        self.count_var.set(f"Событий: {len(self.events)}")

    def log_event(self, ev):
        line = f"{ev['t']*1000:8.1f}ms  {ev['type']:6}  "
        if ev['type'] == 'move':
            line += f"({ev['x']}, {ev['y']})"
            if ev.get("buttons"):
                line += f"  [{','.join(ev['buttons'])}]"
        elif ev['type'] == 'click':
            line += f"({ev['x']}, {ev['y']}) {ev['button']} {'↓' if ev['pressed'] else '↑'}"
        elif ev['type'] == 'scroll':
            line += f"({ev['x']}, {ev['y']}) dx={ev['dx']} dy={ev['dy']}"
        self.log_text.config(state=tk.NORMAL)
        self.log_text.insert(tk.END, line + "\n")
        if int(self.log_text.index('end-1c').split('.')[0]) > 300:
            self.log_text.delete('1.0', '2.0')
        self.log_text.see(tk.END)
        self.log_text.config(state=tk.DISABLED)

    def start_playback(self):
        if not self.events or self.playing or self.recording:
            return
        for b in ('left', 'right', 'middle'):
            try:
                pydirectinput.mouseUp(button=b)
            except Exception:
                pass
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

        interpolate = self.interp_var.get()
        use_deltas = self.delta_var.get()

        for b in ('left', 'right', 'middle'):
            try:
                pydirectinput.mouseUp(button=b)
            except Exception:
                pass

        start = time.perf_counter()
        prev_pos = None
        prev_event_t = 0.0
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
                    x, y = ev["x"], ev["y"]

                    # синхронизация состояния кнопок
                    want_buttons = set(ev.get("buttons", []))
                    for bname in want_buttons - currently_down:
                        pydirectinput.mouseDown(button=self._map_button_name(bname))
                        currently_down.add(bname)
                    for bname in currently_down - want_buttons:
                        pydirectinput.mouseUp(button=self._map_button_name(bname))
                        currently_down.discard(bname)

                    if use_deltas and prev_pos is not None:
                        # ИГРОВОЙ РЕЖИМ: относительное перемещение через moveRel
                        dx = x - prev_pos[0]
                        dy = y - prev_pos[1]
                        if interpolate:
                            dist = max(abs(dx), abs(dy))
                            if dist > 4:
                                steps = int(dist / 4)
                                for i in range(steps):
                                    if self.stop_play_flag:
                                        break
                                    pydirectinput.moveRel(int(dx / steps), int(dy / steps), relative=True)
                            else:
                                if dx or dy:
                                    pydirectinput.moveRel(int(dx), int(dy), relative=True)
                        else:
                            if dx or dy:
                                pydirectinput.moveRel(int(dx), int(dy), relative=True)
                    else:
                        # ОБЫЧНЫЙ РЕЖИМ: абсолютные координаты
                        if interpolate and prev_pos is not None:
                            px, py = prev_pos
                            dx, dy = x - px, y - py
                            dist = max(abs(dx), abs(dy))
                            if dist > 2:
                                steps = int(dist / 2)
                                for i in range(1, steps + 1):
                                    if self.stop_play_flag:
                                        break
                                    nx = px + dx * i / steps
                                    ny = py + dy * i / steps
                                    pydirectinput.moveTo(int(round(nx)), int(round(ny)))
                        pydirectinput.moveTo(x, y)

                    prev_pos = (x, y)
                    prev_event_t = ev["t"]

                elif t == "click":
                    if not use_deltas:
                        pydirectinput.moveTo(ev["x"], ev["y"])
                    btn = self._map_button_name(ev["button"])
                    if ev["pressed"]:
                        pydirectinput.mouseDown(button=btn)
                        currently_down.add(ev["button"])
                    else:
                        pydirectinput.mouseUp(button=btn)
                        currently_down.discard(ev["button"])
                    prev_pos = (ev["x"], ev["y"])
                    prev_event_t = ev["t"]

                elif t == "scroll":
                    pydirectinput.moveTo(ev["x"], ev["y"])
                    clicks = int(ev["dy"] / 120) if abs(ev["dy"]) >= 120 else (1 if ev["dy"] > 0 else -1)
                    if clicks != 0:
                        pydirectinput.scroll(clicks)
                    prev_pos = (ev["x"], ev["y"])
                    prev_event_t = ev["t"]

        finally:
            for b in ('left', 'right', 'middle'):
                try:
                    pydirectinput.mouseUp(button=b)
                except Exception:
                    pass
            self.root.after(0, self._playback_finished)

    @staticmethod
    def _map_button_name(name):
        mapping = {"left": "left", "right": "right", "middle": "middle", "x1": "left", "x2": "right"}
        return mapping.get(name, "left")

    @staticmethod
    def _map_button(name):
        mapping = {"left": Button.left, "right": Button.right, "middle": Button.middle, "x1": Button.x1, "x2": Button.x2}
        return mapping.get(name, Button.left)

    def _playback_finished(self):
        self.playing = False
        self.set_status("Готов  |  F7 — запись, F8 — стоп, F9 — воспроизведение")
        self.rec_btn.config(state=tk.NORMAL)
        self.play_btn.config(state=tk.NORMAL if self.events else tk.DISABLED)
        self.stop_play_btn.config(state=tk.DISABLED)
        self.stop_play_flag = False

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
            json.dump({"version": 4, "events": self.events}, f, ensure_ascii=False)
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
