#!/bin/zsh
cd -- "$(dirname -- "$0")" || exit 1

PYTHON=""
for CANDIDATE in \
  /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
  /opt/homebrew/bin/python3 \
  "$(command -v python3)"; do
  if [[ -n "$CANDIDATE" && -x "$CANDIDATE" ]] && "$CANDIDATE" -c 'import sys, tkinter; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then
    PYTHON="$CANDIDATE"
    break
  fi
done

if [[ -z "$PYTHON" ]]; then
  osascript -e 'display alert "需要 Python 3.10 或更新版本" message "请安装带 tkinter 的 Python 3 后重新打开下载器。"' >/dev/null 2>&1
  exit 1
fi

if [[ -d vendor/yt_dlp ]]; then
  export PYTHONPATH="$PWD/vendor${PYTHONPATH:+:$PYTHONPATH}"
  exec "$PYTHON" app.py
fi

if [[ ! -x .venv/bin/python ]]; then
  "$PYTHON" -m venv .venv || exit 1
fi
if ! .venv/bin/python -c 'import yt_dlp, imageio_ffmpeg' >/dev/null 2>&1; then
  .venv/bin/python -m pip install -r requirements.txt || exit 1
fi
exec .venv/bin/python app.py
