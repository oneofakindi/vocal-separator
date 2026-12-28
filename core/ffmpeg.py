"""ffmpeg / ffprobe 封装。

统一以 44.1 kHz / 双声道 / float32 作为内部 PCM 表示，避免不同音频格式
在采样率、声道数上的差异影响分离与校验结果。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np

SAMPLE_RATE = 44100
CHANNELS = 2

_COMMON_DIRS = (
    Path("C:/ffmpeg/bin"),
    Path("C:/Program Files/ffmpeg/bin"),
    Path("C:/ProgramData/chocolatey/bin"),
)


def find_executable(name: str) -> Path | None:
    """按 环境变量 -> PATH -> 常见安装目录 的顺序查找 ffmpeg/ffprobe。"""
    env_key = f"{name.upper()}_PATH"
    env_value = os.getenv(env_key)
    if env_value:
        candidate = Path(env_value)
        if candidate.is_file():
            return candidate

    found = shutil.which(name)
    if found:
        return Path(found)

    exe = f"{name}.exe" if os.name == "nt" else name
    root = Path(__file__).resolve().parents[1]
    for directory in (*_COMMON_DIRS, root / "bin", root / "tools"):
        candidate = directory / exe
        if candidate.is_file():
            return candidate
    return None


def ffmpeg_path() -> Path:
    path = find_executable("ffmpeg")
    if path is None:
        raise RuntimeError(
            "未找到 ffmpeg。请将其加入 PATH，或设置环境变量 FFMPEG_PATH 指向 ffmpeg.exe。"
        )
    return path


def ffprobe_path() -> Path | None:
    return find_executable("ffprobe")


def probe(path: str | Path) -> dict:
    """返回音频的时长、比特率、采样率、声道数等元信息。"""
    exe = ffprobe_path()
    if exe is None:
        return {}
    cmd = [
        str(exe), "-v", "error",
        "-show_entries",
        "format=duration,bit_rate,size:stream=codec_name,sample_rate,channels",
        "-of", "json", str(path),
    ]
    out = subprocess.check_output(cmd, text=True, encoding="utf-8", errors="replace")
    data = json.loads(out)
    fmt = data.get("format", {})
    stream = (data.get("streams") or [{}])[0]
    return {
        "duration": float(fmt.get("duration") or 0),
        "bit_rate": int(fmt.get("bit_rate") or 0),
        "size": int(fmt.get("size") or 0),
        "codec": stream.get("codec_name", ""),
        "sample_rate": int(stream.get("sample_rate") or 0),
        "channels": int(stream.get("channels") or 0),
    }


def decode(path: str | Path) -> np.ndarray:
    """解码任意音频为 (n, 2) 的 float64 PCM，统一到 44.1 kHz 立体声。"""
    cmd = [
        str(ffmpeg_path()), "-v", "error", "-i", str(path),
        "-f", "f32le", "-acodec", "pcm_f32le",
        "-ar", str(SAMPLE_RATE), "-ac", str(CHANNELS), "-",
    ]
    raw = subprocess.check_output(cmd)
    usable = (len(raw) // 4) // CHANNELS * CHANNELS
    pcm = np.frombuffer(raw, dtype="<f4", count=usable).reshape(-1, CHANNELS)
    return pcm.astype(np.float64)


def encode_mp3(
    pcm: np.ndarray,
    dest: str | Path,
    bitrate: int = 320,
    title: str | None = None,
    artist: str | None = None,
) -> None:
    """把 (n, 2) 浮点 PCM 编码为带 gapless(Xing) 头的 MP3。

    写入 Xing/LAME 头是关键：解码端会自动跳过编码器延迟，
    保证成品与源曲在时间轴上严格对齐。
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(ffmpeg_path()), "-y", "-v", "error",
        "-f", "f32le", "-ar", str(SAMPLE_RATE), "-ac", str(CHANNELS), "-i", "-",
        "-c:a", "libmp3lame", "-b:a", f"{bitrate}k", "-write_xing", "1",
        "-id3v2_version", "3",
    ]
    if title:
        cmd += ["-metadata", f"title={title}"]
    if artist:
        cmd += ["-metadata", f"artist={artist}"]
    cmd.append(str(dest))

    data = np.ascontiguousarray(pcm, dtype="<f4").tobytes()
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None
    proc.stdin.write(data)
    proc.stdin.close()
    code = proc.wait()
    if code != 0:
        raise RuntimeError(f"ffmpeg 编码失败，返回码 {code}")


def find_lag(reference: np.ndarray, other: np.ndarray, max_lag_ms: float = 1000) -> int:
    """用 FFT 互相关求 other 相对 reference 的前导样本数。

    返回 L > 0 表示 other 前面多了 L 个样本，裁掉 other[:L] 即可对齐；
    返回 L < 0 表示 other 比 reference 少 L 个样本，需要补零。
    只取前 30 秒计算，足够覆盖 MP3 编码延迟量级（几十毫秒）。
    """
    decimate = 4
    window = min(len(reference), len(other), SAMPLE_RATE * 30)
    x = reference[:window:decimate, 0]
    y = other[:window:decimate, 0]
    if len(x) < 1024 or len(y) < 1024:
        return 0

    size = 1 << int(np.ceil(np.log2(len(x) + len(y))))
    cross = np.fft.irfft(np.fft.rfft(x, size) * np.conj(np.fft.rfft(y, size)), size)
    cross = np.concatenate([cross[-size // 2:], cross[:size // 2]])

    # 归一化：不同 lag 参与求和的样本数不同，未归一化的互相关会偏向 k=0。
    offsets = np.arange(-size // 2, size // 2)
    overlap = np.maximum(1, len(x) - np.abs(offsets))
    cross = cross / overlap

    limit = int(max_lag_ms / 1000 * SAMPLE_RATE / decimate)
    center = size // 2
    lo, hi = center - limit, center + limit
    k_peak = int(np.argmax(np.abs(cross[lo:hi])) + lo - center)
    # cross[k] = sum_n x[n+k] y[n]，主峰出现在 k = -L/decimate，
    # 其中 L 是 other 相对 reference 的前导样本数。
    coarse = -k_peak * decimate

    # 在全采样率下精修，分辨率到 1 个样本；用归一化相关度作为评分。
    fine_window = min(len(reference), len(other), SAMPLE_RATE * 30)

    def score(lag: int) -> float:
        if lag >= 0:
            a = reference[:fine_window, 0]
            b = other[lag:fine_window + lag, 0]
        else:
            a = reference[-lag:fine_window, 0]
            b = other[:fine_window + lag, 0]
        n = min(len(a), len(b))
        if n < 1024:
            return 0.0
        a, b = a[:n], b[:n]
        na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
        return float(np.dot(a, b) / (na * nb)) if na > 0 and nb > 0 else 0.0

    best_value, best_lag = -2.0, 0
    for lag in range(coarse - decimate * 2, coarse + decimate * 2 + 1):
        value = score(lag)
        if value > best_value:
            best_value, best_lag = value, lag
    return best_lag


def align(reference: np.ndarray, other: np.ndarray, lag: int) -> np.ndarray:
    """按 find_lag 的结果裁切/补零，使 other 与 reference 时间轴一致。"""
    if lag > 0:
        return other[lag:]
    if lag < 0:
        pad = np.zeros((-lag, CHANNELS), dtype=other.dtype)
        return np.concatenate([pad, other], axis=0)
    return other


def waveform(path: str | Path, buckets: int = 800) -> dict:
    """计算用于前端绘制的峰值/均方根包络。"""
    pcm = decode(path)
    mono = pcm.mean(axis=1)
    n = len(mono)
    buckets = max(1, min(buckets, n))
    step = n // buckets
    trimmed = mono[:step * buckets].reshape(buckets, step)
    peaks = np.max(np.abs(trimmed), axis=1)
    rms = np.sqrt(np.mean(trimmed ** 2, axis=1))
    scale = float(np.max(peaks)) or 1.0
    return {
        "peaks": np.round(peaks / scale, 4).tolist(),
        "rms": np.round(rms / scale, 4).tolist(),
        "duration": n / SAMPLE_RATE,
    }
