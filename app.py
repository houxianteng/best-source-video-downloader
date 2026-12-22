#!/usr/bin/env python3
"""Desktop interface for the highest available source downloader."""

from __future__ import annotations

import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import engine


COOKIE_OPTIONS = {
    "不使用浏览器登录信息": None,
    "Chrome": "chrome",
    "Safari": "safari",
    "Firefox": "firefox",
    "Edge": "edge",
}


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("最高画质视频下载器")
        root.geometry("820x600")
        root.minsize(730, 530)
        self.messages: queue.Queue[tuple[str, object]] = queue.Queue()
        self.busy = False
        self.stop_event: threading.Event | None = None
        self.inspection: engine.Inspection | None = None
        self.inspected_url = ""

        main = ttk.Frame(root, padding=20)
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(5, weight=1)

        ttk.Label(main, text="最高画质视频下载器", font=("Helvetica Neue", 21, "bold")).grid(
            row=0, column=0, sticky="w", pady=(0, 5)
        )
        ttk.Label(
            main,
            text="下载网站提供的最高可用画质，不设时长上限；音视频合并不重新编码。",
            foreground="#555555",
        ).grid(row=1, column=0, sticky="w", pady=(0, 17))

        url_box = ttk.LabelFrame(main, text="视频网址", padding=12)
        url_box.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        url_box.columnconfigure(0, weight=1)
        self.url_var = tk.StringVar()
        self.url_entry = ttk.Entry(url_box, textvariable=self.url_var)
        self.url_entry.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self.inspect_button = ttk.Button(url_box, text="解析最高画质", command=self.inspect)
        self.inspect_button.grid(row=0, column=1)

        info_box = ttk.LabelFrame(main, text="视频信息", padding=12)
        info_box.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        info_box.columnconfigure(1, weight=1)
        self.title_var = tk.StringVar(value="粘贴单个视频页面网址后，可先查看将下载的最高画质。")
        self.duration_var = tk.StringVar(value="—")
        self.quality_var = tk.StringVar(value="—")
        self.format_var = tk.StringVar(value="—")
        ttk.Label(info_box, text="标题").grid(row=0, column=0, sticky="nw", padx=(0, 15))
        ttk.Label(info_box, textvariable=self.title_var, wraplength=690).grid(row=0, column=1, sticky="w")
        ttk.Label(info_box, text="时长").grid(row=1, column=0, sticky="w", pady=(7, 0))
        ttk.Label(info_box, textvariable=self.duration_var).grid(row=1, column=1, sticky="w", pady=(7, 0))
        ttk.Label(info_box, text="最高画质").grid(row=2, column=0, sticky="w", pady=(7, 0))
        ttk.Label(info_box, textvariable=self.quality_var, foreground="#176b41").grid(
            row=2, column=1, sticky="w", pady=(7, 0)
        )
        ttk.Label(info_box, text="格式信息").grid(row=3, column=0, sticky="nw", pady=(7, 0))
        ttk.Label(info_box, textvariable=self.format_var, wraplength=690).grid(
            row=3, column=1, sticky="w", pady=(7, 0)
        )

        settings = ttk.LabelFrame(main, text="下载设置", padding=12)
        settings.grid(row=4, column=0, sticky="ew", pady=(0, 12))
        settings.columnconfigure(1, weight=1)
        self.output_var = tk.StringVar(value=str(Path.home() / "Downloads"))
        ttk.Label(settings, text="保存到").grid(row=0, column=0, sticky="w", padx=(0, 12))
        ttk.Entry(settings, textvariable=self.output_var).grid(row=0, column=1, sticky="ew", padx=(0, 10))
        ttk.Button(settings, text="选择文件夹", command=self.choose_folder).grid(row=0, column=2)
        self.playlist_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            settings, text="下载整个播放列表（逐条选择最高画质）",
            variable=self.playlist_var, command=self.playlist_changed,
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(12, 0))
        cookie_frame = ttk.Frame(settings)
        cookie_frame.grid(row=2, column=0, columnspan=3, sticky="w", pady=(12, 0))
        ttk.Label(cookie_frame, text="本机浏览器登录信息").pack(side="left", padx=(0, 10))
        self.cookies_var = tk.StringVar(value="不使用浏览器登录信息")
        ttk.Combobox(
            cookie_frame, textvariable=self.cookies_var,
            values=tuple(COOKIE_OPTIONS), state="readonly", width=25,
        ).pack(side="left")
        ttk.Label(cookie_frame, text="仅在需要登录的网站使用；登录信息不会上传到本工具。", foreground="#555555").pack(
            side="left", padx=(12, 0)
        )

        bottom = ttk.Frame(main)
        bottom.grid(row=5, column=0, sticky="nsew")
        bottom.columnconfigure(0, weight=1)
        bottom.rowconfigure(2, weight=1)
        buttons = ttk.Frame(bottom)
        buttons.grid(row=0, column=0, sticky="ew")
        self.download_button = ttk.Button(buttons, text="下载最高画质", command=self.download)
        self.download_button.pack(side="left")
        self.stop_button = ttk.Button(buttons, text="停止", command=self.stop, state="disabled")
        self.stop_button.pack(side="left", padx=(10, 0))
        ttk.Button(buttons, text="打开保存文件夹", command=self.open_folder).pack(side="left", padx=(10, 0))
        self.status_var = tk.StringVar(value="就绪")
        ttk.Label(buttons, textvariable=self.status_var).pack(side="right")
        self.progress_bar = ttk.Progressbar(bottom, maximum=100)
        self.progress_bar.grid(row=1, column=0, sticky="ew", pady=(12, 12))
        self.log = tk.Text(bottom, height=9, state="disabled", wrap="word")
        self.log.grid(row=2, column=0, sticky="nsew")
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.drain)
        self.url_entry.focus_set()

    def log_line(self, line: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def choose_folder(self) -> None:
        folder = filedialog.askdirectory(initialdir=self.output_var.get() or str(Path.home()))
        if folder:
            self.output_var.set(folder)

    def open_folder(self) -> None:
        path = Path(self.output_var.get()).expanduser()
        if not path.is_dir():
            messagebox.showerror("无法打开", "保存文件夹还不存在。")
            return
        if sys.platform == "darwin":
            command = ["open", str(path)]
        elif os.name == "nt":
            command = ["explorer", str(path)]
        else:
            command = ["xdg-open", str(path)]
        try:
            subprocess.Popen(command)
        except OSError as exc:
            messagebox.showerror("无法打开", str(exc))

    def playlist_changed(self) -> None:
        self.inspection = None
        self.inspected_url = ""
        if self.playlist_var.get():
            self.title_var.set("播放列表模式：下载时逐条选择各视频的最高可用画质。")
            self.duration_var.set("每条视频单独计算")
            self.quality_var.set("逐条选择")
            self.format_var.set("可直接点击“下载最高画质”")
            self.inspect_button.configure(state="disabled")
        else:
            self.title_var.set("粘贴单个视频页面网址后，可先查看将下载的最高画质。")
            self.duration_var.set("—")
            self.quality_var.set("—")
            self.format_var.set("—")
            self.inspect_button.configure(state="normal" if not self.busy else "disabled")

    def _set_busy(self, value: bool) -> None:
        self.busy = value
        self.url_entry.configure(state="disabled" if value else "normal")
        self.inspect_button.configure(state="disabled" if value or self.playlist_var.get() else "normal")
        self.download_button.configure(state="disabled" if value else "normal")
        self.stop_button.configure(state="normal" if value and self.stop_event is not None else "disabled")

    def inspect(self) -> None:
        if self.busy or self.playlist_var.get():
            return
        url = self.url_var.get().strip()
        self._set_busy(True)
        self.status_var.set("正在解析…")
        self.log_line("解析：" + url)
        cookies = COOKIE_OPTIONS[self.cookies_var.get()]

        def run() -> None:
            try:
                info = engine.inspect(url, cookies_browser=cookies)
                self.messages.put(("inspected", (url, info)))
            except Exception as exc:
                self.messages.put(("inspect_error", str(exc)))

        threading.Thread(target=run, daemon=True).start()

    def download(self) -> None:
        if self.busy:
            return
        url = self.url_var.get().strip()
        folder = self.output_var.get().strip()
        if not folder:
            messagebox.showerror("无法下载", "请选择保存文件夹。")
            return
        self.stop_event = threading.Event()
        self._set_busy(True)
        self.progress_bar.configure(value=0)
        self.status_var.set("正在下载…")
        self.log_line("开始下载：" + url)
        cookies = COOKIE_OPTIONS[self.cookies_var.get()]
        inspected = self.inspection if self.inspected_url == url else None
        playlist = self.playlist_var.get()

        def run() -> None:
            try:
                files = engine.download(
                    url, Path(folder), playlist=playlist,
                    cookies_browser=cookies, inspected=inspected, stop=self.stop_event,
                    report=lambda kind, message: self.messages.put((kind, message)),
                )
                self.messages.put(("done", files))
            except engine.DownloadCancelled as exc:
                self.messages.put(("cancelled", str(exc)))
            except Exception as exc:
                self.messages.put(("download_error", str(exc)))

        threading.Thread(target=run, daemon=True).start()

    def stop(self) -> None:
        if self.stop_event:
            self.stop_event.set()
            self.status_var.set("正在停止…")

    def drain(self) -> None:
        try:
            while True:
                kind, payload = self.messages.get_nowait()
                if kind == "inspected":
                    url, info = payload
                    self.inspection = info
                    self.inspected_url = url
                    self.title_var.set(info.title)
                    self.duration_var.set(engine.duration_label(info.duration))
                    self.quality_var.set(info.resolution)
                    self.format_var.set(info.details)
                    self.status_var.set("解析完成")
                    self.log_line(f"最高可用画质：{info.resolution}（{info.backend}）")
                    self._set_busy(False)
                elif kind == "inspect_error":
                    self.status_var.set("解析失败")
                    self.log_line("解析失败：" + str(payload))
                    self._set_busy(False)
                    messagebox.showerror("解析失败", str(payload))
                elif kind == "progress":
                    message = str(payload)
                    self.status_var.set(message[-90:])
                    percent = re.search(r"(\d+(?:\.\d+)?)%", message)
                    count = re.search(r"已完成\s+(\d+)/(\d+)", message)
                    if percent:
                        self.progress_bar.configure(value=float(percent.group(1)))
                    elif count:
                        self.progress_bar.configure(value=100 * int(count.group(1)) / int(count.group(2)))
                elif kind == "log":
                    self.log_line(str(payload))
                elif kind == "saved":
                    self.log_line("已保存：" + str(payload))
                elif kind in ("done", "cancelled", "download_error"):
                    self.stop_event = None
                    self._set_busy(False)
                    if kind == "done":
                        files = payload
                        self.progress_bar.configure(value=100)
                        self.status_var.set("下载完成")
                        self.log_line(f"完成：{len(files)} 个文件。")
                        messagebox.showinfo("下载完成", f"已保存 {len(files)} 个文件到：\n{self.output_var.get()}")
                    elif kind == "cancelled":
                        self.status_var.set("已停止")
                        self.log_line(str(payload))
                    else:
                        self.status_var.set("下载失败")
                        self.log_line("下载失败：" + str(payload))
                        messagebox.showerror("下载失败", str(payload))
        except queue.Empty:
            pass
        self.root.after(100, self.drain)

    def close(self) -> None:
        if self.stop_event:
            self.stop_event.set()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
