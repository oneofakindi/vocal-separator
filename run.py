"""一键启动：检查环境 -> 启动 uvicorn -> 打开浏览器。"""
from __future__ import annotations

import threading
import webbrowser

import uvicorn

from core import config
from core.ffmpeg import find_executable

HOST = "127.0.0.1"
PORT = 8765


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

    threading.Timer(1.2, lambda: webbrowser.open(f"http://{HOST}:{PORT}")).start()
    uvicorn.run("app:app", host=HOST, port=PORT, log_level="info")


if __name__ == "__main__":
    main()
