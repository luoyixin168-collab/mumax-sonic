"""Modal synthetic listening comparison, isolated from the active data session."""
import threading
import tkinter as tk
from queue import Empty, SimpleQueue
from tkinter import ttk

from ..audio import AudioConfig, AudioEngine
from ..audio.comparison import BUDGET, GAIN, REFERENCE, SECONDS, compare

CASES = {'单声源移动': 'single', '正负双声源': 'pair', '移动关注区': 'focus'}
CANDIDATES = {'削弱二次谐波': 'reduced', '正负声部频谱对比': 'contrast'}


class ComparisonDialog:
    def __init__(self, app):
        self.app = app
        self.cancel = threading.Event()
        self.messages = SimpleQueue()
        self.running = False
        self.closing = False
        self.window = tk.Toplevel(app.window)
        self.window.title('音色 A/B 对照')
        self.window.transient(app.window)
        self.window.protocol('WM_DELETE_WINDOW', self.close)
        self.window.bind('<Escape>', lambda event: self.stop())
        box = ttk.Frame(self.window, padding=14)
        box.pack(fill='both', expand=True)
        ttk.Label(box, text=f'合成示例 · A 基线 → B 候选 · 各 {SECONDS} 秒').pack(anchor='w')
        ttk.Label(box, text=f'固定参考 {REFERENCE:g} · 总增益 {GAIN} · 按 {BUDGET} 路分摊').pack(anchor='w')
        self.case = self.choice(box, '场景', CASES)
        self.candidate = self.choice(box, '候选 B', CANDIDATES)
        self.note = tk.StringVar(value='无声模式 · 仅演练流程' if app.no_audio else '请先调低系统音量，再开始对照')
        ttk.Label(box, textvariable=self.note, wraplength=380).pack(anchor='w', pady=6)
        buttons = ttk.Frame(box)
        buttons.pack(fill='x')
        self.start_button = ttk.Button(buttons, text='无声演练' if app.no_audio else '开始 A/B', command=self.start)
        self.start_button.pack(side='left')
        self.stop_button = ttk.Button(buttons, text='停止 (Esc)', command=self.stop, state='disabled')
        self.stop_button.pack(side='left', padx=6)
        ttk.Button(buttons, text='关闭', command=self.close).pack(side='right')
        ttk.Label(box, text='试听记录表见 docs/timbre-feedback.md').pack(anchor='w', pady=(8, 0))
        self.window.grab_set()
        self.start_button.focus_set()

    def choice(self, parent, label, values):
        row = ttk.Frame(parent)
        row.pack(fill='x', pady=4)
        ttk.Label(row, text=label, width=8).pack(side='left')
        widget = ttk.Combobox(row, values=list(values), state='readonly', width=25)
        widget.current(0)
        widget.pack(side='left')
        return widget

    def start(self):
        if self.running or self.closing:
            return
        self.running = True
        self.cancel.clear()
        self.start_button.configure(state='disabled')
        self.stop_button.configure(state='normal')
        self.stop_button.focus_set()
        for widget in (self.case, self.candidate):
            widget.configure(state='disabled')
        case, candidate = CASES[self.case.get()], CANDIDATES[self.candidate.get()]
        app = self.app
        device = app.device.get()
        config = AudioConfig(app.dll_path, None if device == '系统默认设备' else device, app.hrtf.get())
        # Transfer the muted device to the worker. The main window reopens
        # its default baseline only on a later explicit request.
        silent = app.no_audio
        engine, app.engine = app.engine, None

        def work():
            try:
                if engine is not None:
                    engine.close()
                compare(case, candidate, None if silent else AudioEngine(),
                        config, self.cancel, self.messages.put)
            except Exception as exc:
                self.messages.put(f'对照失败：{exc}')
            else:
                self.messages.put('已停止' if self.cancel.is_set() else '对照结束')
            finally:
                self.messages.put(None)

        threading.Thread(target=work, name='sonic-comparison', daemon=True).start()
        self.poll()

    def poll(self):
        while True:
            try:
                message = self.messages.get_nowait()
            except Empty:
                self.window.after(40, self.poll)
                return
            if message is None:
                self.running = False
                if self.closing:
                    self.window.destroy()
                    return
                self.start_button.configure(state='normal')
                self.stop_button.configure(state='disabled')
                for widget in (self.case, self.candidate):
                    widget.configure(state='readonly')
                return
            self.note.set(('无声演练 · ' if self.app.no_audio else '') + message)

    def stop(self):
        self.cancel.set()

    def close(self):
        self.closing = True
        self.stop()
        if not self.running:
            self.window.destroy()
