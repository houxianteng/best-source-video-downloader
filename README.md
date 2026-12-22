# Best Source Video Downloader

[简体中文说明](README.zh-CN.md)

A local desktop downloader that selects the highest video quality a supported site exposes for each video. It does not impose a video duration, resolution, or file-size ceiling. It keeps the source video and audio codecs; FFmpeg merges separate streams without re-encoding.

The app uses [yt-dlp](https://github.com/yt-dlp/yt-dlp) for supported sites. CCTV/CNTV video pages use an additional extractor that checks complete public MP4 and unencrypted HLS variants, because the standard extractor may only expose a lower-resolution stream.

## Install and run

- **macOS:** [Download the ZIP](https://github.com/houxianteng/best-source-video-downloader/archive/refs/heads/main.zip) and extract it. Install Python 3.10+ with Tkinter, then double-click `启动下载器.command`. The first run needs an internet connection to install the packages in `requirements.txt` into a local `.venv`.
- **Windows:** Install Python 3.10+ with Tkinter and add Python to PATH, then double-click `启动下载器.bat`.
- **Linux:** Install Python 3.10+, Tkinter, and FFmpeg. Run `python3 -m venv .venv`, `.venv/bin/pip install -r requirements.txt`, then `.venv/bin/python app.py`.

If macOS says it cannot verify `启动下载器.command`, click **Done**, open **System Settings → Privacy & Security**, scroll down, and click **Open Anyway** for this file. Confirm **Open** when prompted. Do this only if you trust the downloaded file. See [Apple's instructions](https://support.apple.com/en-us/102445).

Paste a single video page URL, click **解析最高画质** to check the selected source, choose a folder, and click **下载最高画质**. For playlists, enable **下载整个播放列表** and start the download. CCTV playlist URLs are not processed as playlists; paste individual CCTV video pages to use the higher-quality extractor.

## Command line

```bash
python3 download.py --inspect 'https://example.com/video'
python3 download.py 'https://example.com/video' -o /path/to/videos
python3 download.py 'https://example.com/playlist' --playlist -o /path/to/videos
```

Add `--cookies-browser chrome`, `safari`, `firefox`, or `edge` when the original site requires your own browser login. Cookies stay on your machine and are used only for requests to the video site.

If YouTube reports “Sign in to confirm you're not a bot,” sign in to YouTube in your browser and confirm that the video plays there. Select the same browser under **本机浏览器登录信息** in the app, then inspect again. This uses [yt-dlp's browser cookie support](https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp). The app cannot complete a website's verification on your behalf.

## Quality and limitations

For yt-dlp sites, the format selector is `bv*+ba/b`: best available video plus best available audio, or the best combined source. There is no 720p, 1080p, 4K, duration, or file-size cap in this project. Downloads can resume from partial files. CCTV/CNTV pages are inspected separately; a variant is eligible only when its fragment durations cover the full programme.

CCTV sources are sampled for video decode errors. If a completed file fails a decode sample, the app tries the next available HD source instead of reporting the damaged file as complete. CCTV mode stops when no decodable 720p or higher source exists. Sampling cannot guarantee that every frame is intact.

No downloader can guarantee support for every website, force a site to reveal a higher-quality file, bypass DRM, or obtain a broadcaster's unpublished camera master. The app reports failures instead of claiming that an upscaled or preview file is the original. Use it for media you are permitted to save.

## License

The project's Python source is MIT licensed. yt-dlp and FFmpeg have their own licenses; see [THIRD_PARTY.md](THIRD_PARTY.md). The public source repository does not contain bundled third-party binaries.
