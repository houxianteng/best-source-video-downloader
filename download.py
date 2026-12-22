#!/usr/bin/env python3
"""Command-line entry point for the highest available source downloader."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import engine


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="下载网站提供的最高可用画质，不设视频时长上限")
    parser.add_argument("url", help="单个视频或播放列表的网址")
    parser.add_argument("-o", "--output", type=Path, default=Path.home() / "Downloads")
    parser.add_argument("--playlist", action="store_true", help="下载整个播放列表")
    parser.add_argument("--cookies-browser", choices=("chrome", "safari", "firefox", "edge"))
    parser.add_argument("--inspect", action="store_true", help="仅查看单个视频的最高可用源")
    args = parser.parse_args(argv)
    try:
        if args.inspect:
            info = engine.inspect(args.url, cookies_browser=args.cookies_browser)
            print(f"标题：{info.title}")
            print(f"时长：{engine.duration_label(info.duration)}")
            print(f"最高画质：{info.resolution}")
            print(f"格式：{info.details}")
            return 0
        files = engine.download(
            args.url, args.output, playlist=args.playlist,
            cookies_browser=args.cookies_browser,
            report=lambda kind, text: print(("\r" if kind == "progress" else "") + text, end="" if kind == "progress" else "\n", flush=True),
        )
        print(f"\n完成：{len(files)} 个文件。")
        return 0
    except engine.DownloadError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
