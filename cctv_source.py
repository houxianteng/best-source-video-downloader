#!/usr/bin/env python3
"""Download complete, public CCTV/CNTV video variants without re-encoding.

Only complete MP4 chapter sets and unencrypted HLS playlists from CCTV's own
playback API are considered.  The first fragment of each set is probed with
FFmpeg to learn its actual resolution.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import html
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
from typing import Callable
import urllib.error
import urllib.parse
import urllib.request


USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
API_URL = "https://vdn.apps.cntv.cn/api/getHttpVideoInfo.do"
QUALITY_LABELS = {"hd": "高清（至少 720p）", "fhd": "全高清（至少 1080p）", "4k": "4K（至少 2160p）"}


class CCTVError(Exception):
    pass


class InvalidMediaError(CCTVError):
    """A source or merged file contains video that FFmpeg cannot decode."""


class Cancelled(CCTVError):
    pass


@dataclasses.dataclass(frozen=True)
class Variant:
    key: str
    urls: tuple[str, ...]
    width: int
    height: int
    bitrate_kbps: int
    duration: float
    container: str = "mp4"

    @property
    def resolution(self) -> str:
        return f"{self.width}×{self.height}"


@dataclasses.dataclass(frozen=True)
class VideoInfo:
    video_id: str
    title: str
    duration: float
    page_url: str
    variants: tuple[Variant, ...]


def format_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def validate_page_url(url: str) -> str:
    url = url.strip()
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    allowed = ("cctv.com", "cctv.cn", "cntv.cn", "cntv.com")
    if parsed.scheme not in ("http", "https") or not any(
        host == domain or host.endswith("." + domain) for domain in allowed
    ):
        raise CCTVError("请输入央视网或 CNTV 的完整视频页面网址。")
    if parsed.username or parsed.password:
        raise CCTVError("网址中不能包含用户名或密码。")
    return url


def ssl_context() -> ssl.SSLContext:
    # Some python.org macOS installers do not ship a configured CA bundle.
    system_bundle = Path("/etc/ssl/cert.pem")
    if sys.platform == "darwin" and system_bundle.is_file():
        return ssl.create_default_context(cafile=str(system_bundle))
    return ssl.create_default_context()


def fetch_bytes(url: str, *, limit: int = 12_000_000, timeout: int = 25) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout, context=ssl_context()) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise CCTVError("页面或接口响应过大，已停止读取。")
    return data


ID_PATTERNS = (
    r"var\s+guid\s*=\s*['\"]([0-9a-fA-F]{32})",
    r"videoCenterId(?:['\"]\s*,|\s*:)\s*['\"]([0-9a-fA-F]{32})",
    r"changePlayer\s*\(\s*['\"]([0-9a-fA-F]{32})",
    r"load[Vv]ideo\s*\(\s*['\"]([0-9a-fA-F]{32})",
    r"var\s+initMyAray\s*=\s*['\"]([0-9a-fA-F]{32})",
    r"var\s+ids\s*=\s*\[['\"]([0-9a-fA-F]{32})",
)


def extract_video_id(page: str, url: str) -> str:
    for pattern in ID_PATTERNS:
        match = re.search(pattern, page)
        if match:
            return match.group(1).lower()
    match = re.search(r"(?:/|=)([0-9a-fA-F]{32})(?:[/?&#]|$)", url)
    if match:
        return match.group(1).lower()
    raise CCTVError("页面中未找到央视网视频编号。请使用单个视频的播放页面网址。")


def complete_chapter_sets(data: dict) -> list[tuple[str, tuple[str, ...], float]]:
    video = data.get("video")
    if not isinstance(video, dict):
        return []
    try:
        total = float(video.get("totalLength") or 0)
    except (TypeError, ValueError):
        total = 0
    if total <= 0:
        return []
    sets = []
    for key, chapters in video.items():
        if not re.fullmatch(r"(?:lowChapters|chapters\d*)", key) or not isinstance(chapters, list) or not chapters:
            continue
        urls = []
        duration = 0.0
        for chapter in chapters:
            if not isinstance(chapter, dict):
                break
            url = chapter.get("url")
            try:
                segment_duration = float(chapter.get("duration") or 0)
            except (TypeError, ValueError):
                break
            if not isinstance(url, str) or not url.startswith(("https://", "http://")) or segment_duration <= 0:
                break
            urls.append(url)
            duration += segment_duration
        if len(urls) != len(chapters):
            continue
        # Never mistake a single preview clip for the complete programme.
        if abs(duration - total) > max(5.0, total * 0.01):
            continue
        sets.append((key, tuple(urls), total))
    return sets


def complete_hls_sets(data: dict) -> list[tuple[str, tuple[str, ...], float]]:
    """Read public, complete, unencrypted HLS playlists from CCTV's API."""
    try:
        total = float(data.get("video", {}).get("totalLength") or 0)
    except (AttributeError, TypeError, ValueError):
        return []
    if total <= 0:
        return []
    manifest = data.get("manifest") if isinstance(data.get("manifest"), dict) else {}
    sources = (
        ("hls", data.get("hls_url")),
        ("hls-h5e", manifest.get("hls_h5e_url")),
    )
    result = []
    for source_name, master_url in sources:
        if not isinstance(master_url, str) or not master_url.startswith(("http://", "https://")):
            continue
        try:
            master = fetch_bytes(master_url, limit=2_000_000).decode("utf-8", "replace")
        except (urllib.error.URLError, TimeoutError, OSError, CCTVError):
            continue
        master_lines = [line.strip() for line in master.splitlines() if line.strip()]
        playlists = []
        for index, line in enumerate(master_lines):
            if line.startswith("#EXT-X-STREAM-INF:"):
                if index + 1 < len(master_lines) and not master_lines[index + 1].startswith("#"):
                    playlists.append((index, urllib.parse.urljoin(master_url, master_lines[index + 1])))
        if not playlists and "#EXTINF:" in master:
            playlists = [(0, master_url)]
        for index, media_url in playlists:
            try:
                media = fetch_bytes(media_url, limit=5_000_000).decode("utf-8", "replace")
            except (urllib.error.URLError, TimeoutError, OSError, CCTVError):
                continue
            if any(tag in media for tag in ("#EXT-X-KEY:", "#EXT-X-MAP:", "#EXT-X-BYTERANGE:", "#EXT-X-DISCONTINUITY")):
                continue
            if "#EXT-X-ENDLIST" not in media:
                continue
            segments = []
            duration = 0.0
            pending = None
            malformed = False
            for line in media.splitlines():
                line = line.strip()
                if line.startswith("#EXTINF:"):
                    try:
                        pending = float(line.split(":", 1)[1].split(",", 1)[0])
                    except (IndexError, ValueError):
                        malformed = True
                        break
                elif line and not line.startswith("#"):
                    if pending is None or pending <= 0:
                        malformed = True
                        break
                    segments.append(urllib.parse.urljoin(media_url, line))
                    duration += pending
                    pending = None
            if malformed or pending is not None or not segments:
                continue
            if abs(duration - total) > max(5.0, total * 0.01):
                continue
            result.append((f"{source_name}-{index}", tuple(segments), total))
    return result


def find_ffmpeg() -> str:
    bundled = Path(__file__).resolve().parent / "bin" / "ffmpeg"
    choices = [os.environ.get("CCTV_FFMPEG"), str(bundled), shutil.which("ffmpeg")]
    try:
        import imageio_ffmpeg
        choices.append(imageio_ffmpeg.get_ffmpeg_exe())
    except (ImportError, RuntimeError):
        pass
    for candidate in choices:
        if not candidate or not Path(candidate).is_file():
            continue
        try:
            result = subprocess.run([candidate, "-version"], capture_output=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0:
            return candidate
    raise CCTVError("找不到可用的 FFmpeg。请安装 FFmpeg，或使用含 bin/ffmpeg 的完整工具包。")


def probe_media(ffmpeg: str, source: str, *, timeout: int = 30) -> tuple[int, int, int, float]:
    try:
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-nostdin", "-i", source],
            capture_output=True, text=True, timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CCTVError(f"无法探测视频源：{exc}") from exc
    details = result.stderr
    video_line = next((line for line in details.splitlines() if "Video:" in line and "Stream #" in line), "")
    resolution = re.search(r"\b(\d{2,5})x(\d{2,5})\b", video_line)
    if not resolution:
        raise CCTVError("无法读取视频分辨率；源可能已失效或受到访问限制。")
    bitrate_match = re.search(r"bitrate:\s*(\d+)\s*kb/s", details)
    duration_match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", details)
    duration = 0.0
    if duration_match:
        h, m, s = duration_match.groups()
        duration = int(h) * 3600 + int(m) * 60 + float(s)
    return int(resolution.group(1)), int(resolution.group(2)), int(bitrate_match.group(1)) if bitrate_match else 0, duration


def verify_video_decodes(
    ffmpeg: str, source: str, *, start: float = 0, seconds: float = 3, timeout: int = 45,
) -> None:
    """Decode a short sample; metadata and duration alone can describe damaged video."""
    command = [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-xerror", "-threads", "2"]
    if start > 0:
        command.extend(["-ss", str(start)])
    command.extend(["-i", str(source), "-t", str(seconds), "-map", "0:v:0", "-an", "-f", "null", "-"])
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InvalidMediaError(f"无法验证视频画面：{exc}") from exc
    if result.returncode:
        detail = next((line.strip() for line in result.stderr.splitlines() if line.strip()), "未知解码错误")
        raise InvalidMediaError(f"视频画面存在解码错误：{detail[:160]}")


def parse_video_data(data: dict, page_url: str, ffmpeg: str) -> VideoInfo:
    if data.get("ack") != "yes" or not isinstance(data.get("video"), dict):
        raise CCTVError("央视网未提供可下载的视频信息。")
    if str(data.get("is_preview", "0")).lower() in ("1", "true"):
        raise CCTVError("央视网只提供预览片段，无法保证完整下载。")
    if str(data.get("is_protected", "0")).lower() in ("1", "true"):
        raise CCTVError("该视频标记为受保护内容，工具不会绕过保护。")
    variants = []
    for key, urls, duration in complete_chapter_sets(data):
        try:
            width, height, bitrate, _ = probe_media(ffmpeg, urls[0])
            verify_video_decodes(ffmpeg, urls[0])
        except CCTVError:
            continue
        variants.append(Variant(key, urls, width, height, bitrate, duration))
    for key, urls, duration in complete_hls_sets(data):
        try:
            width, height, bitrate, _ = probe_media(ffmpeg, urls[0])
            verify_video_decodes(ffmpeg, urls[0])
        except CCTVError:
            continue
        variants.append(Variant(key, urls, width, height, bitrate, duration, "ts"))
    if not variants:
        raise CCTVError("没有找到可访问、时长完整且画面可解码的公开 MP4 或未加密 HLS 视频源。")
    variants.sort(key=lambda item: (min(item.width, item.height), max(item.width, item.height), item.bitrate_kbps), reverse=True)
    return VideoInfo(
        video_id=str(data.get("video_id") or data.get("id") or ""),
        title=html.unescape(str(data.get("title") or "央视网视频")).strip(),
        duration=variants[0].duration,
        page_url=page_url,
        variants=tuple(variants),
    )


def inspect_video(page_url: str, ffmpeg: str | None = None) -> VideoInfo:
    page_url = validate_page_url(page_url)
    ffmpeg = ffmpeg or find_ffmpeg()
    try:
        page = fetch_bytes(page_url).decode("utf-8", "replace")
        video_id = extract_video_id(page, page_url)
        query = urllib.parse.urlencode({
            "pid": video_id,
            "url": page_url,
            "idl": 32,
            "idlr": 32,
            "modifyed": "false",
        })
        data = json.loads(fetch_bytes(API_URL + "?" + query))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise CCTVError(f"读取央视网页面失败：{exc}") from exc
    data["video_id"] = video_id
    return parse_video_data(data, page_url, ffmpeg)


def select_variant(info: VideoInfo, quality: str) -> Variant:
    if quality not in QUALITY_LABELS:
        raise CCTVError("未知画质选项。")
    if quality == "4k":
        eligible = [v for v in info.variants if min(v.width, v.height) >= 2160 and max(v.width, v.height) >= 3840]
    else:
        threshold = 1080 if quality == "fhd" else 720
        eligible = [v for v in info.variants if min(v.width, v.height) >= threshold]
    if not eligible:
        available = "、".join(dict.fromkeys(v.resolution for v in info.variants))
        raise CCTVError(f"该视频没有{QUALITY_LABELS[quality]}的公开源。可用画质：{available}。")
    return eligible[0]


def safe_filename(title: str) -> str:
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title)
    title = re.sub(r"\s+", " ", title).strip(" ._")
    return (title or "央视网视频")[:110]


def _download_segment(url: str, path: Path, stop: threading.Event) -> int:
    if path.is_file() and path.stat().st_size:
        return path.stat().st_size
    part = path.with_name(path.name + ".part")
    for attempt in range(5):
        if stop.is_set():
            raise Cancelled("下载已取消，已完成的片段会保留以便下次续传。")
        existing = part.stat().st_size if part.exists() else 0
        headers = {"User-Agent": USER_AGENT, "Referer": "https://tv.cctv.com/"}
        if existing:
            headers["Range"] = f"bytes={existing}-"
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=40, context=ssl_context()) as response:
                append = existing > 0 and response.status == 206
                mode = "ab" if append else "wb"
                content_length = response.headers.get("Content-Length")
                expected = int(content_length) if content_length and content_length.isdigit() else None
                received = 0
                with part.open(mode) as file:
                    while True:
                        if stop.is_set():
                            raise Cancelled("下载已取消，已完成的片段会保留以便下次续传。")
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        file.write(chunk)
                        received += len(chunk)
                if expected is not None and received != expected:
                    raise OSError(f"片段不完整：收到 {received} 字节，应为 {expected} 字节")
            os.replace(part, path)
            return path.stat().st_size
        except Cancelled:
            raise
        except urllib.error.HTTPError as exc:
            if exc.code == 416 and part.exists():
                part.unlink()
            if attempt == 4:
                raise CCTVError(f"片段下载失败（HTTP {exc.code}）：{url}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt == 4:
                raise CCTVError(f"片段下载失败：{exc}") from exc
        stop.wait(min(2 ** attempt, 8))
    raise CCTVError("片段下载失败。")


def _merge_segments(ffmpeg: str, files: list[Path], target: Path, stop: threading.Event) -> None:
    if len(files) == 1 and files[0].suffix == ".mp4":
        shutil.copyfile(files[0], target)
        return
    parts_dir = files[0].parent
    command = [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y"]
    if len(files) == 1:
        command.extend(["-i", str(files[0])])
    else:
        concat_file = parts_dir / "concat.txt"
        concat_file.write_text("".join(f"file '{file.name}'\n" for file in files), encoding="utf-8")
        command.extend(["-f", "concat", "-safe", "0", "-i", str(concat_file)])
    command.extend(["-c", "copy", str(target)])
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        while process.poll() is None:
            if stop.wait(0.2):
                process.terminate()
                raise Cancelled("合并已取消，已下载片段保留以便重试。")
        details = process.stderr.read() if process.stderr else ""
        if process.returncode:
            raise CCTVError(f"合并视频失败：{details.strip()[-500:]}")
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        if process.stderr:
            process.stderr.close()


def download_video(
    info: VideoInfo,
    variant: Variant,
    output_dir: Path,
    ffmpeg: str | None = None,
    stop: threading.Event | None = None,
    progress: Callable[[int, int, int], None] | None = None,
) -> Path:
    ffmpeg = ffmpeg or find_ffmpeg()
    stop = stop or threading.Event()
    output_dir = Path(output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / f"{safe_filename(info.title)}_{info.video_id[:8]}_{variant.width}x{variant.height}.mp4"
    if target.exists():
        raise CCTVError(f"文件已存在：{target}")
    parts_dir = output_dir / f".{info.video_id}_{variant.key}_segments"
    parts_dir.mkdir(parents=True, exist_ok=True)
    if variant.container not in ("mp4", "ts"):
        raise CCTVError("未知片段格式。")
    files = [parts_dir / f"{index:05d}.{variant.container}" for index in range(1, len(variant.urls) + 1)]
    completed = 0
    total_bytes = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(_download_segment, url, path, stop): path for url, path in zip(variant.urls, files)}
        try:
            for future in concurrent.futures.as_completed(futures):
                total_bytes += future.result()
                completed += 1
                if progress:
                    progress(completed, len(files), total_bytes)
        except Exception:
            stop.set()
            for future in futures:
                future.cancel()
            raise
    if stop.is_set():
        raise Cancelled("下载已取消，已完成的片段会保留以便下次续传。")
    working = target.with_name(target.stem + ".working.mp4")
    if working.exists():
        working.unlink()
    try:
        _merge_segments(ffmpeg, files, working, stop)
        if stop.is_set():
            raise Cancelled("下载已取消，已完成的片段会保留以便下次续传。")
        _, _, _, actual_duration = probe_media(ffmpeg, str(working), timeout=30)
        if actual_duration <= 0 or abs(actual_duration - variant.duration) > max(5.0, variant.duration * 0.01):
            raise CCTVError(
                f"成品时长 {format_duration(actual_duration)} 与源时长 "
                f"{format_duration(variant.duration)} 不符，已保留下载片段供检查。"
            )
        for start in sorted({0.0, actual_duration / 2, max(0.0, actual_duration - 5)}):
            verify_video_decodes(ffmpeg, str(working), start=start)
        os.replace(working, target)
        shutil.rmtree(parts_dir)
        return target
    except InvalidMediaError:
        if working.exists():
            working.unlink()
        shutil.rmtree(parts_dir)
        raise
    except Exception:
        if working.exists():
            working.unlink()
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="央视网完整高清视频下载器")
    subcommands = parser.add_subparsers(dest="command", required=True)
    inspect_command = subcommands.add_parser("inspect", help="查看视频源和真实画质")
    inspect_command.add_argument("url")
    download_command = subcommands.add_parser("download", help="下载满足画质门槛的完整视频")
    download_command.add_argument("url")
    download_command.add_argument("-o", "--output", type=Path, default=Path.home() / "Downloads")
    download_command.add_argument("-q", "--quality", choices=QUALITY_LABELS, default="hd")
    args = parser.parse_args(argv)
    try:
        ffmpeg = find_ffmpeg()
        info = inspect_video(args.url, ffmpeg)
        print(f"标题：{info.title}\n时长：{format_duration(info.duration)}\n视频编号：{info.video_id}")
        for variant in info.variants:
            print(f"  {variant.key}: {variant.resolution} / {variant.bitrate_kbps} kb/s / {len(variant.urls)} 片段")
        if args.command == "download":
            selected = select_variant(info, args.quality)
            print(f"下载画质：{selected.resolution}（不重新编码）", flush=True)
            path = download_video(
                info, selected, args.output, ffmpeg,
                progress=lambda done, total, size: print(f"\r已完成 {done}/{total} 片段，{size / 1048576:.1f} MiB", end="", flush=True),
            )
            print(f"\n已保存：{path}")
        return 0
    except CCTVError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
