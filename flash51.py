"""Windows desktop UI for the Puzhong STC89C52RC programmer."""
import ctypes
import io
import queue
import sys
import threading
import time
import tkinter as tk
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from serial.tools.list_ports import comports
from isp_core import operate, read_hex


class Programmer:
    def __init__(self, root, initial_file=None):
        self.root = root
        self.events = queue.Queue()
        self.cancelled = threading.Event()
        self.busy = False
        self.ports = {}
        self.file = None
        root.title("51 烧录助手 · STC89C52RC")
        root.minsize(615, 480)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.option_add("*Font", ("Microsoft YaHei UI", 10))
        style = ttk.Style(root)
        style.configure("TButton", padding=(8, 4))
        style.configure("Heading.TLabel", font=("Microsoft YaHei UI", 17, "bold"))
        frame = ttk.Frame(root, padding=(22, 16))
        frame.grid(sticky="nsew")
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(9, weight=1)
        ttk.Label(frame, text="STC89C52RC 烧录助手", style="Heading.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 14))
        ttk.Label(frame, text="下载串口").grid(row=1, column=0, sticky="w", padx=(0, 10))
        self.port = ttk.Combobox(frame, state="readonly", width=34)
        self.port.grid(row=1, column=1, sticky="ew")
        self.refresh = ttk.Button(frame, text="刷新串口", command=self.scan)
        self.refresh.grid(row=1, column=2, padx=(8, 0))
        ttk.Label(frame, text="启动方式").grid(row=2, column=0, sticky="w", pady=8)
        self.mode = ttk.Combobox(frame, state="readonly", values=["普中板自动冷启动", "手动开关 POWER1"])
        self.mode.current(0)
        self.mode.grid(row=2, column=1, sticky="ew")
        ttk.Label(frame, text="写入速率").grid(row=3, column=0, sticky="w")
        self.rate = ttk.Combobox(frame, state="readonly", values=["9600", "19200", "38400"])
        self.rate.current(0)
        self.rate.grid(row=3, column=1, sticky="ew")
        ttk.Separator(frame).grid(row=4, column=0, columnspan=3, sticky="ew", pady=12)
        ttk.Label(frame, text="程序文件").grid(row=5, column=0, sticky="w")
        self.filename = tk.StringVar(value="请选择 Keil 生成的 HEX 文件")
        ttk.Entry(frame, textvariable=self.filename, state="readonly").grid(row=5, column=1, sticky="ew")
        self.browse = ttk.Button(frame, text="选择 HEX", command=self.choose)
        self.browse.grid(row=5, column=2, padx=(8, 0))
        actions = ttk.Frame(frame)
        actions.grid(row=6, column=0, columnspan=3, sticky="w", pady=(14, 8))
        self.detect = ttk.Button(actions, text="检测芯片", command=lambda: self.start(False))
        self.detect.pack(side="left")
        self.flash = ttk.Button(actions, text="烧录程序", command=lambda: self.start(True))
        self.flash.pack(side="left", padx=8)
        self.cancel = ttk.Button(actions, text="取消检测", command=self.cancelled.set, state="disabled")
        self.cancel.pack(side="left")
        self.status = tk.StringVar(value="请连接 USB，打开 POWER1。")
        ttk.Label(frame, textvariable=self.status).grid(row=7, column=0, columnspan=3, sticky="w")
        self.bar = ttk.Progressbar(frame, maximum=100)
        self.bar.grid(row=8, column=0, columnspan=3, sticky="ew", pady=(5, 9))
        logs = ttk.Frame(frame)
        logs.grid(row=9, column=0, columnspan=3, sticky="nsew")
        self.log = tk.Text(logs, height=8, width=60, wrap="word", bg="#f6f8fa", relief="flat", padx=8, pady=5, state="disabled")
        scroll = ttk.Scrollbar(logs, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log.pack(fill="both", expand=True)
        self.scan()
        if initial_file:
            self.select(initial_file)
        self.root.after(75, self.poll)

    def scan(self):
        previous = self.port.get()
        devices = sorted(comports(), key=lambda dev: (dev.vid != 0x1a86, dev.device))
        self.ports = {f"{dev.device}  ·  {dev.description}": dev.device for dev in devices}
        self.port.configure(values=list(self.ports))
        self.port.set(previous if previous in self.ports else next(iter(self.ports), ""))
        self.controls()
        if not devices:
            self.status.set("未发现串口。请插入下载 USB 线，再点“刷新串口”。")
        else:
            self.status.set("请连接开发板并打开 POWER1。")

    def controls(self):
        for combo in (self.port, self.mode, self.rate):
            combo.configure(state="disabled" if self.busy else "readonly")
        for button in (self.browse, self.refresh):
            button.configure(state="disabled" if self.busy else "normal")
        ready = bool(self.port.get()) and not self.busy
        self.detect.configure(state="normal" if ready else "disabled")
        self.flash.configure(state="normal" if ready and self.file else "disabled")

    def append(self, message):
        self.log.configure(state="normal")
        self.log.insert("end", time.strftime("%H:%M:%S  ") + message + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def choose(self):
        path = filedialog.askopenfilename(parent=self.root, title="选择程序文件", filetypes=[("Intel HEX", "*.hex *.ihx *.ihex"), ("所有文件", "*.*")])
        if path:
            self.select(path)

    def select(self, path):
        try:
            _, count = read_hex(path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("文件无效", str(exc), parent=self.root)
            return
        self.file = Path(path).resolve()
        self.filename.set(str(self.file))
        self.append(f"{self.file.name} 已通过 HEX 校验，程序数据 {count} 字节。")
        self.controls()

    def start(self, writing):
        if self.busy:
            return
        port = self.ports[self.port.get()]
        rate = int(self.rate.get())
        automatic = self.mode.current() == 0
        data = None
        if writing:
            try:
                data, count = read_hex(self.file)
            except (ValueError, OSError) as exc:
                messagebox.showerror("无法读取 HEX", str(exc), parent=self.root)
                return
            message = f"将覆盖 {port} 上 STC89C52RC 的程序。\n\n{self.file}\n程序数据 {count} 字节\n\n开始烧录？"
            if not messagebox.askyesno("确认烧录", message, parent=self.root):
                return
        self.busy = True
        self.controls()
        self.cancelled.clear()
        self.cancel.configure(state="disabled" if writing else "normal")
        self.bar["value"] = 0
        self.status.set("正在打开串口…")
        threading.Thread(target=self.worker, args=(port, rate, automatic, data), daemon=True).start()

    def worker(self, port, rate, automatic, data):
        def report(line):
            self.events.put(("log", line))
        def progress(pos, total):
            self.events.put(("progress", 100 * pos / total))
        try:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                operate(port, rate, automatic, data, report, progress, self.cancelled.is_set)
            result = "芯片检测成功。" if data is None else "烧录成功，所有写入块均已收到校验应答。"
        except InterruptedError:
            result = "检测已取消。"
        except Exception as exc:
            result = f"操作失败：{exc}"
        self.events.put(("end", result))

    def poll(self):
        while not self.events.empty():
            kind, value = self.events.get_nowait()
            if kind == "progress":
                self.bar["value"] = value
                continue
            self.append(value)
            self.status.set(value if len(value) < 44 else value[:41] + "…")
            if kind == "end":
                self.busy = False
                self.cancel.configure(state="disabled")
                self.controls()
        self.root.after(75, self.poll)

    def close(self):
        if self.busy:
            messagebox.showinfo("操作进行中", "请等待串口操作结束。检测期间可以点击“取消检测”。", parent=self.root)
        else:
            self.root.destroy()


if __name__ == "__main__":
    if sys.platform == "win32":
        ctypes.windll.user32.SetProcessDPIAware()
    window = tk.Tk()
    Programmer(window, sys.argv[1] if len(sys.argv) > 1 else None)
    window.mainloop()
