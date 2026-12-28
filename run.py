"""一键启动：检查环境 -> 启动 uvicorn -> 打开浏览器。"""
from __future__ import annotations

import os
import threading
import webbrowser

import uvicorn

from core import config
from core.ffmpeg import find_executable

# 云端/容器环境（Codespaces、CI）需监听 0.0.0.0 才能端口转发，且不应尝试打开浏览器
HOST = os.getenv("VS_HOST", "127.0.0.1")
PORT = int(os.getenv("VS_PORT", "8765"))
OPEN_BROWSER = os.getenv("VS_OPEN_BROWSER", "1") != "0"


def main() -> None:
    ffmpeg = find_executable("ffmpeg")
    print("=" * 58)
    print("  Vocal Separator Studio")
    print("=" * 58)
    print(f"  ffmpeg : {ffmpeg if ffmpeg else '未找到（请设置 FFMPEG_PATH）'}")
    print(f"  数据目录: {config.DATA_DIR}")
    print(f"  界面地址: http://{HOST}:{PORT}")
    print("=" * 58)
    if ffmpeg is None:
        print("  [警告] 缺少 ffmpeg，分离功能不可用，但界面仍可打开。")

    if OPEN_BROWSER:
        threading.Timer(1.2, lambda: webbrowser.open(f"http://{HOST}:{PORT}")).start()
    uvicorn.run("app:app", host=HOST, port=PORT, log_level="info")


if __name__ == "__main__":
    main()
