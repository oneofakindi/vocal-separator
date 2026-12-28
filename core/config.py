"""全局配置。所有路径与默认参数集中在此，便于用环境变量覆盖。"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.getenv("VS_DATA_DIR", ROOT / ".data"))
UPLOAD_DIR = DATA_DIR / "uploads"
OUTPUT_DIR = DATA_DIR / "output"

# 与已验证版本完全一致的默认参数
DEFAULT_MODEL = "htdemucs"
DEFAULT_SHIFTS = 1
DEFAULT_OVERLAP = 0.25
DEFAULT_BITRATE = 320
DEFAULT_DEVICE = "cpu"
# Demucs 的 shifts 使用 random.randint 做随机时间偏移，固定种子保证结果可复现
DEFAULT_SEED = 0

AVAILABLE_MODELS = (
    "htdemucs",
    "htdemucs_ft",
    "htdemucs_6s",
    "mdx",
    "mdx_extra",
    "mdx_extra_q",
    "mdx_q",
)

MAX_UPLOAD_MB = 200
ALLOWED_EXTENSIONS = frozenset({".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".aiff", ".wma"})

for directory in (DATA_DIR, UPLOAD_DIR, OUTPUT_DIR):
    directory.mkdir(parents=True, exist_ok=True)
