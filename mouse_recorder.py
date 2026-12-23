import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import json
import time
import threading
from pynput import mouse, keyboard
from pynput.mouse import Button, Controller


class MouseRecorderApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Mouse Recorder — детальная запись")
        self.root.geometry("540x490")

        self.events = []
        self.recording = False
        self.playing = False
        self.start_time = 0.0
        self.listener = None
        self.kb_listener = None
        self.mouse_controller = Controller()
        self.play_thread = None
        self.stop_play_flag = False
        self._last_recorded_pos = None

        # --- GUI ---
        frame = ttk.Frame(root, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)

        self.status_var = tk.StringVar(value="Готов  |  F7 — запись, F8 — стоп, F9 — воспроизведение")
        ttk.Label(frame, textvariable=self.status_var, font=("Arial", 12, "bold")).pack(pady=5)

        self.count_var = tk.StringVar(value="Событий: 0")
        ttk.Label(frame, textvariable=self.count_var).pack()

        btn_frame = ttk.Frame(frame)
        btn_frame.pack(pady=10)

        self.rec_btn = ttk.Button(btn_frame, text="● Запись (F7)", command=self.start_recording)
        self.rec_btn.grid(row=0, column=0, padx=5)

        self.stop_btn = ttk.Button(btn_frame, text="■ Стоп (F8)", command=self.stop_recording, state=tk.DISABLED)
        self.stop_btn.grid(row=0, column=1, padx=5)

        self.play_btn = ttk.Button(btn_frame, text="▶ Воспроизвести (F9)", command=self.start_playback, state=tk.DISABLED)
        self.play_btn.grid(row=0, column=2, padx=5)

        self.stop_play_btn = ttk.Button(btn_frame, text="⏹ Стоп воспр.", command=self.stop_playback, state=tk.DISABLED)
        self.stop_play_btn.grid(row=0, column=3, padx=5)

        save_frame = ttk.Frame(frame)
        save_frame.pack(pady=5)
        ttk.Button(save_frame, text="💾 Сохранить", command=self.save_to_file).grid(row=0, column=0, padx=5)
        ttk.Button(save_frame, text="📂 Загрузить", command=self.load_from_file).grid(row=0, column=1, padx=5)

        opts = ttk.LabelFrame(frame, text="Настройки", padding=8)
        opts.pack(fill=tk.X, pady=10)

        self.mode_var = tk.StringVar(value="exact")
        ttk.Radiobutton(opts, text="Точные тайминги", variable=self.mode_var, value="exact").pack(anchor=tk.W)
        ttk.Radiobutton(opts, text="Ускоренно (×2)", variable=self.mode_var, value="fast2").pack(anchor=tk.W)
        ttk.Radiobutton(opts, text="Мгновенно", variable=self.mode_var, value="instant").pack(anchor=tk.W)

        self.move_filter_var = tk.IntVar(value=0)
        ttk.Label(opts, text="Фильтр движений (0 = все, N = только если сдвиг ≥ N px):").pack(anchor=tk.W, pady=(8, 0))
        ttk.Entry(opts, textvariable=self.move_filter_var, width=8).pack(anchor=tk.W)

        log_frame = ttk.LabelFrame(frame, text="События (последние 200)", padding=5)
        log_frame.pack(fill=tk.BOTH, expand=True)
        self.log_text = tk.Text(log_frame, height=10, state=tk.DISABLED)
        self.log_text.pack(fill=tk.BOTH, expand=True)

        # --- Глобальные хоткеи F7 / F8 / F9 ---
        self.kb_listener = keyboard.Listener(on_press=self._on_key_press)
        self.kb_listener.daemon = True
        self.kb_listener.start()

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

    # ---------- Запись ----------
    def start_recording(self):
        if self.recording or self.playing:
            return
        self.events = []
        self._last_recorded_pos = None
        self.update_count()
        self.set_status("● Идёт запись... (F8 — стоп)")
        self.recording = True
        self.rec_btn.config(state=tk.DISABLED)
        self.stop_btn.config(state=tk.NORMAL)
        self.play_btn.config(state=tk.DISABLED)

        self.start_time = time.perf_counter()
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
        self.set_status(f"Запись остановлена. Событий: {len(self.events)}")
        self.rec_btn.config(state=tk.NORMAL)
        self.stop_btn.config(state=tk.DISABLED)
        if self.events:
            self.play_btn.config(state=tk.NORMAL)

    def _on_move(self, x, y):
        if not self.recording:
            return
        try:
            min_delta = self.move_filter_var.get()
        except Exception:
            min_delta = 0
        if self._last_recorded_pos is not None and min_delta > 0:
            lx, ly = self._last_recorded_pos
            if abs(x - lx) < min_delta and abs(y - ly) < min_delta:
                return
        self._last_recorded_pos = (x, y)
        t = time.perf_counter() - self.start_time
        self._add_event({"type": "move", "t": t, "x": x, "y": y})

    def _on_click(self, x, y, button, pressed):
        if not self.recording:
            return
        t = time.perf_counter() - self.start_time
        self._add_event({
            "type": "click",
            "t": t,
            "x": x,
            "y": y,
            "button": button.name if hasattr(button, "name") else str(button),
            "pressed": bool(pressed),
        })

    def _on_scroll(self, x, y, dx, dy):
        if not self.recording:
            return
        t = time.perf_counter() - self.start_time
        self._add_event({"type": "scroll", "t": t, "x": x, "y": y, "dx": dx, "dy": dy})

    def _add_event(self, ev):
        self.events.append(ev)
        self.root.after(0, self._update_ui_event, ev)

    def _update_ui_event(self, ev):
        self.update_count()
        self.log_event(ev)

    def update_count(self):
        self.count_var.set(f"Событий: {len(self.events)}")

    def log_event(self, ev):
        line = f"{ev['t']*1000:8.1f}ms  {ev['type']:6}  "
        if ev['type'] == 'move':
            line += f"({ev['x']}, {ev['y']})"
        elif ev['type'] == 'click':
            line += f"({ev['x']}, {ev['y']}) {ev['button']} {'↓' if ev['pressed'] else '↑'}"
        elif ev['type'] == 'scroll':
            line += f"({ev['x']}, {ev['y']}) dx={ev['dx']} dy={ev['dy']}"
        self.log_text.config(state=tk.NORMAL)
        self.log_text.insert(tk.END, line + "\n")
        if int(self.log_text.index('end-1c').split('.')[0]) > 200:
            self.log_text.delete('1.0', '2.0')
        self.log_text.see(tk.END)
        self.log_text.config(state=tk.DISABLED)

    # ---------- Воспроизведение ----------
    def start_playback(self):
        if not self.events or self.playing or self.recording:
            return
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

    def _playback_worker(self):
        mode = self.mode_var.get()
        speed = 1.0
        if mode == "fast2":
            speed = 2.0
        elif mode == "instant":
            speed = 1000.0

        start = time.perf_counter()
        try:
            for ev in self.events:
                if self.stop_play_flag:
                    break
                if mode != "instant":
                    target = start + ev["t"] / speed
                    now = time.perf_counter()
                    if target > now:
                        time.sleep(target - now)
                self._execute_event(ev)
        finally:
            self.root.after(0, self._playback_finished)

    def _execute_event(self, ev):
        t = ev["type"]
        if t == "move":
            self.mouse_controller.position = (ev["x"], ev["y"])
        elif t == "click":
            self.mouse_controller.position = (ev["x"], ev["y"])
            btn = self._map_button(ev["button"])
            if ev["pressed"]:
                self.mouse_controller.press(btn)
            else:
                self.mouse_controller.release(btn)
        elif t == "scroll":
            self.mouse_controller.position = (ev["x"], ev["y"])
            self.mouse_controller.scroll(ev["dx"], ev["dy"])

    @staticmethod
    def _map_button(name):
        mapping = {
            "left": Button.left,
            "right": Button.right,
            "middle": Button.middle,
        }
        return mapping.get(name, Button.left)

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
            json.dump({"version": 1, "events": self.events}, f, ensure_ascii=False)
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
            for ev in self.events[-200:]:
                self.log_event(ev)
            self.set_status(f"Загружено: {len(self.events)} событий")
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось загрузить файл:\n{e}")

    # ---------- Вспомогательное ----------
    def set_status(self, text):
        self.status_var.set(text)


if __name__ == "__main__":
    root = tk.Tk()
    app = MouseRecorderApp(root)
    root.mainloop()