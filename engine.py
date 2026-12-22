"""Highest available source downloader for public video pages.

CCTV pages use the site's complete MP4/HLS lists because its generic yt-dlp
extractor can expose only a low-resolution stream. Other sites use yt-dlp's
best video plus best audio selection. No duration or resolution ceiling is set.
"""

from __future__ import annotations

from dataclasses import dataclass
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from typing import Callable
from urllib.parse import urlparse

import cctv_source


class DownloadError(Exception):
    pass


class DownloadCancelled(DownloadError):
    pass


@dataclass(frozen=True)
class Inspection:
    backend: str
    title: str
    duration: float | None
    resolution: str
    format_id: str
    details: str
    source: object | None = None


def validate_url(url: str) -> str:
    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise DownloadError("请粘贴以 https:// 或 http:// 开头的完整视频网址。")
    if parsed.username or parsed.password:
        raise DownloadError("视频网址不能包含用户名或密码。")
    return url


def is_cctv_page(url: str) -> bool:
    try:
        cctv_source.validate_page_url(url)
    except cctv_source.CCTVError:
        return False
    return True


def _cctv_hd_variants(info: cctv_source.VideoInfo) -> tuple[cctv_source.Variant, ...]:
    variants = tuple(v for v in info.variants if min(v.width, v.height) >= 720)
    if not variants:
        best = info.variants[0].resolution
        raise DownloadError(
            f"该央视网视频没有可正常解码的高清源（至少 720p）；"
            f"最高可用画质为 {best}。已停止，避免输出低画质文件。"
        )
    return variants


def find_ffmpeg() -> str:
    bundled = Path(__file__).resolve().parent / "bin" / "ffmpeg"
    candidates = [os.environ.get("VIDEO_FFMPEG"), str(bundled), shutil.which("ffmpeg")]
    if importlib.util.find_spec("imageio_ffmpeg"):
        try:
            import imageio_ffmpeg
            candidates.append(imageio_ffmpeg.get_ffmpeg_exe())
        except Exception:
            pass
    for candidate in candidates:
        if not candidate or not Path(candidate).is_file():
            continue
        try:
            result = subprocess.run([candidate, "-version"], capture_output=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0:
            return candidate
    raise DownloadError("未找到 FFmpeg。请安装 requirements.txt 中的 imageio-ffmpeg，或在系统中安装 FFmpeg。")


def _yt_env() -> dict[str, str]:
    env = os.environ.copy()
    # python.org's macOS builds may not have a configured default certificate bundle.
    bundle = Path("/etc/ssl/cert.pem")
    if sys.platform == "darwin" and bundle.is_file() and not env.get("SSL_CERT_FILE"):
        env["SSL_CERT_FILE"] = str(bundle)
    return env


def _yt_command(ffmpeg: str, cookies_browser: str | None = None) -> list[str]:
    if importlib.util.find_spec("yt_dlp") is None:
        raise DownloadError("缺少 yt-dlp。请先运行启动脚本安装依赖，或执行 pip install -r requirements.txt。")
    command = [
        sys.executable, "-m", "yt_dlp", "--ignore-config",
        "--ffmpeg-location", ffmpeg,
        "-f", "bv*+ba/b",
    ]
    if cookies_browser:
        command.extend(["--cookies-from-browser", cookies_browser])
    return command


def inspect(url: str, *, cookies_browser: str | None = None, ffmpeg: str | None = None) -> Inspection:
    url = validate_url(url)
    ffmpeg = ffmpeg or find_ffmpeg()
    if is_cctv_page(url):
        try:
            info = cctv_source.inspect_video(url, ffmpeg)
        except cctv_source.CCTVError as exc:
            raise DownloadError(str(exc)) from exc
        best = _cctv_hd_variants(info)[0]
        return Inspection(
            backend="cctv",
            title=info.title,
            duration=info.duration,
            resolution=best.resolution,
            format_id=best.key,
            details=f"{best.bitrate_kbps} kb/s · {len(best.urls)} 个片段 · 不转码",
            source=info,
        )
    command = _yt_command(ffmpeg, cookies_browser)
    command.extend(["--no-playlist", "--skip-download", "--dump-single-json", "--no-warnings", url])
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=120, env=_yt_env())
    except subprocess.TimeoutExpired as exc:
        raise DownloadError("读取页面超时。请检查网络或稍后重试。") from exc
    if result.returncode:
        raise DownloadError(_last_error(result.stderr or result.stdout, cookies_browser))
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise DownloadError("未能解析该网站返回的视频信息。") from exc
    if data.get("_type") == "playlist" or data.get("entries") is not None:
        raise DownloadError("这是播放列表网址；请勾选“下载整个播放列表”后直接开始下载。")
    selected = data.get("requested_formats") or [data]
    video_formats = [item for item in selected if item.get("vcodec") != "none"]
    chosen = max(video_formats or selected, key=lambda item: (item.get("height") or 0, item.get("width") or 0))
    width = chosen.get("width") or data.get("width")
    height = chosen.get("height") or data.get("height")
    if (not width or not height) and chosen.get("url"):
        try:
            width, height, _, _ = cctv_source.probe_media(ffmpeg, chosen["url"], timeout=15)
        except cctv_source.CCTVError:
            pass
    resolution = f"{width}×{height}" if width and height else (chosen.get("resolution") or "网站未标明分辨率")
    format_id = "+".join(str(item.get("format_id") or "?") for item in selected)
    duration = data.get("duration")
    return Inspection(
        backend="yt-dlp",
        title=str(data.get("title") or "未命名视频"),
        duration=float(duration) if isinstance(duration, (int, float)) else None,
        resolution=str(resolution),
        format_id=format_id,
        details=f"格式：{format_id} · 按网站可用源选择最高画质",
    )


def _last_error(output: str, cookies_browser: str | None = None) -> str:
    if "sign in to confirm" in output.lower() and "not a bot" in output.lower():
        if cookies_browser:
            return (
                "YouTube 仍要求登录验证。请确认已在所选浏览器登录 YouTube，"
                "并能在该浏览器正常播放此视频，然后重新解析。网站验证无法由下载器绕过。"
            )
        return (
            "YouTube 要求登录验证。请先在浏览器登录 YouTube，"
            "再在下载器的“本机浏览器登录信息”中选择同一个浏览器，重新解析。"
        )
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    errors = [line for line in lines if "ERROR:" in line]
    return (errors[-1] if errors else (lines[-1] if lines else "下载器未返回错误详情。"))[-800:]


def download(
    url: str,
    output_dir: Path,
    *,
    playlist: bool = False,
    cookies_browser: str | None = None,
    inspected: Inspection | None = None,
    ffmpeg: str | None = None,
    stop: threading.Event | None = None,
    report: Callable[[str, str], None] | None = None,
) -> list[Path]:
    url = validate_url(url)
    ffmpeg = ffmpeg or find_ffmpeg()
    stop = stop or threading.Event()
    output_dir = Path(output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    report = report or (lambda _kind, _message: None)

    if is_cctv_page(url) and playlist:
        raise DownloadError("央视网请提供单个视频页面网址，以确保使用逐条探测到的最高画质。")

    if is_cctv_page(url) and not playlist:
        info = inspected.source if inspected and inspected.backend == "cctv" else None
        if info is None:
            try:
                info = cctv_source.inspect_video(url, ffmpeg)
            except cctv_source.CCTVError as exc:
                raise DownloadError(str(exc)) from exc
        invalid_sources = []
        for best in _cctv_hd_variants(info):
            report("log", f"选择 {best.resolution}，{best.bitrate_kbps} kb/s，{len(best.urls)} 个片段。")
            try:
                path = cctv_source.download_video(
                    info, best, output_dir, ffmpeg, stop,
                    progress=lambda done, total, size: report(
                        "progress", f"已完成 {done}/{total} 个片段，{size / 1048576:.1f} MiB"
                    ),
                )
            except cctv_source.Cancelled as exc:
                raise DownloadCancelled(str(exc)) from exc
            except cctv_source.InvalidMediaError as exc:
                invalid_sources.append(f"{best.resolution}：{exc}")
                report("log", f"该画质源无法正常播放，尝试下一档：{exc}")
                continue
            except cctv_source.CCTVError as exc:
                raise DownloadError(str(exc)) from exc
            report("saved", str(path))
            return [path]
        raise DownloadError("所有公开画质源均无法正常解码：" + "；".join(invalid_sources))

    command = _yt_command(ffmpeg, cookies_browser)
    command.extend([
        "--yes-playlist" if playlist else "--no-playlist",
        "--continue", "--part", "--retries", "10", "--fragment-retries", "10",
        "--concurrent-fragments", "4", "--newline",
        "-P", str(output_dir),
        "-o", "%(title).150B [%(id)s].%(ext)s",
        "--print", "after_move:FINAL_FILE=%(filepath)s",
        url,
    ])
    try:
        process = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, env=_yt_env(),
        )
    except OSError as exc:
        raise DownloadError(f"无法启动 yt-dlp：{exc}") from exc
    finished = threading.Event()

    def watch_cancel() -> None:
        while not finished.wait(0.2):
            if stop.is_set() and process.poll() is None:
                process.terminate()
                return

    threading.Thread(target=watch_cancel, daemon=True).start()
    saved: list[Path] = []
    tail: list[str] = []
    try:
        assert process.stdout is not None
        for raw_line in process.stdout:
            line = raw_line.strip()
            if not line:
                continue
            tail.append(line)
            tail = tail[-12:]
            if line.startswith("FINAL_FILE="):
                path = Path(line[len("FINAL_FILE="):])
                saved.append(path)
                report("saved", str(path))
            elif line.startswith("[download]") and "%" in line:
                report("progress", line)
            else:
                report("log", line)
        code = process.wait()
    finally:
        finished.set()
        if process.stdout:
            process.stdout.close()
        if process.poll() is None:
            process.terminate()
            process.wait()
    if stop.is_set():
        raise DownloadCancelled("下载已停止，已完成的片段会保留以便下次续传。")
    if code:
        raise DownloadError(_last_error("\n".join(tail), cookies_browser))
    return saved


def duration_label(seconds: float | None) -> str:
    return cctv_source.format_duration(seconds) if seconds is not None else "未提供"
