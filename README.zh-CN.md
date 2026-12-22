# 最高画质视频下载器

这是一个在本机运行的桌面下载器。对支持的网站，它会为每条视频选择网站实际提供的最高可用画质，不限制片长、分辨率或文件大小。音视频分流时用 FFmpeg 合并，**不重新编码**。

通用网站由 [yt-dlp](https://github.com/yt-dlp/yt-dlp) 解析；央视网和 CNTV 单视频页面另用专用解析，检查公开的完整 MP4 和未加密 HLS 源，以避免只拿到低画质播放流。

## 安装与使用

- **Mac：** [下载 ZIP](https://github.com/houxianteng/best-source-video-downloader/archive/refs/heads/main.zip) 并解压；安装带 tkinter 的 Python 3.10 或更新版本，然后双击 `启动下载器.command`。首次启动需要联网，会在本目录的 `.venv` 中安装 `requirements.txt`。
- **Windows：** 安装 Python 3.10 或更新版本并加入 PATH，双击 `启动下载器.bat`。
- **Linux：** 安装 Python 3.10+、tkinter、FFmpeg，执行 `python3 -m venv .venv`、`.venv/bin/pip install -r requirements.txt`、`.venv/bin/python app.py`。

如果 Mac 提示“Apple 无法验证‘启动下载器.command’是否包含恶意软件”，先点“完成”，然后打开“系统设置”→“隐私与安全性”，向下滚动找到这个文件并点“仍要打开”。再次出现提示时点“打开”，按要求输入 Mac 密码。请只在确认文件来自本仓库且未遭篡改时允许打开。参见 [Apple 官方说明](https://support.apple.com/zh-cn/102445)。

粘贴单个视频页面网址，点“解析最高画质”，选择保存文件夹，再点“下载最高画质”。下载播放列表时勾选“下载整个播放列表”；央视网请粘贴单视频页面，以使用专用高清解析。

命令行示例：

```bash
python3 download.py --inspect 'https://example.com/video'
python3 download.py 'https://example.com/video' -o '/保存目录'
python3 download.py 'https://example.com/playlist' --playlist -o '/保存目录'
```

网站需要登录时，可加 `--cookies-browser chrome`、`safari`、`firefox` 或 `edge`，使用您本机浏览器的登录状态。Cookie 只在本机读取，并用于访问原视频网站。

如果 YouTube 显示“Sign in to confirm you're not a bot”，先在浏览器登录 YouTube 并确认这条视频能播放，再在窗口的“本机浏览器登录信息”里选择同一个浏览器，重新点“解析最高画质”。此功能使用 [yt-dlp 的浏览器 Cookie 读取方式](https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp)；若网站仍拒绝访问，下载器无法代替你完成网站验证。

## 画质与适用范围

通用解析采用 `bv*+ba/b`，即选择网站提供的最佳视频和音频，或最佳合并格式。工具不设画质或时长上限，并支持断点续传。央视网模式要求片段时长覆盖整条节目，随后按真实分辨率与码率选最高源。

央视网视频源会抽样检查画面是否可解码。如果下载后的文件存在解码错误，工具会尝试下一个可用的高清源，不会将损坏的文件报告为下载完成。若没有可正常解码的 720p 或更高画质，央视网模式会停止并说明原因。抽样检查无法保证每一帧都没有问题。

没有工具能保证支持**所有**网站、取得网站未公开的 4K 或拍摄母版，也不会绕过 DRM。遇到不支持或受保护的视频，工具会明确报错；不会把低画质放大后称作原片。请仅下载您有权保存的内容。

本项目 Python 源码采用 MIT 许可。第三方组件许可见 [THIRD_PARTY.md](THIRD_PARTY.md)。公开代码仓库不包含第三方二进制文件。
