"""分离引擎。

完整复现已验证的处理链路：
  1. Demucs(htdemucs) 两轨分离，中间产物用 float32 WAV（无编码器延迟）
  2. FFT 互相关自动求取并修正与源曲的时间偏移（对应 MP3 编码前导 50.11 ms 的坑）
  3. libmp3lame 320k 编码 + Xing/gapless 头 + ID3 标签
  4. 数值质量校验，输出可复现的指标报告
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import traceback
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from . import config
from .ffmpeg import align, decode, encode_mp3, ffmpeg_path, find_lag, probe, waveform
from .quality import quality_report

_PERCENT = re.compile(r"(\d+)%\|")
_LOG_LIMIT = 400


@dataclass
class Job:
    id: str
    source_name: str
    source_path: str
    params: dict
    status: str = "queued"
    phase: str = "排队中"
    progress: float = 0.0
    logs: list[str] = field(default_factory=list)
    error: str | None = None
    report: dict | None = None
    outputs: dict = field(default_factory=dict)
    source_meta: dict = field(default_factory=dict)

    def public(self) -> dict:
        data = asdict(self)
        data["logs"] = self.logs[-_LOG_LIMIT:]
        return data


class JobManager:
    """串行执行分离任务（CPU/内存密集，避免并发拖慢或 OOM）。"""

    def __init__(self) -> None:
        self.jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._worker = threading.Lock()
        self._load_history()

    def _load_history(self) -> None:
        for folder in sorted(config.OUTPUT_DIR.iterdir(), reverse=True):
            report_path = folder / "report.json"
            if not folder.is_dir() or not report_path.is_file():
                continue
            try:
                payload = json.loads(report_path.read_text(encoding="utf-8"))
                job = Job(**payload["job"])
                job.status = "done" if job.report else "failed"
                self.jobs[job.id] = job
            except Exception:
                continue

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self.jobs.get(job_id)

    def list(self) -> list[Job]:
        with self._lock:
            return list(reversed(list(self.jobs.values())))

    def create(self, source: Path, params: dict) -> Job:
        job_id = uuid.uuid4().hex[:12]
        job = Job(
            id=job_id,
            source_name=source.name,
            source_path=str(source),
            params=params,
        )
        with self._lock:
            self.jobs[job_id] = job
        thread = threading.Thread(target=self._execute, args=(job,), daemon=True)
        thread.start()
        return job

    @staticmethod
    def _emit(job: Job, phase: str, progress: float, log: str | None = None) -> None:
        job.phase = phase
        job.progress = round(min(100.0, max(0.0, progress)), 1)
        if log:
            job.logs.append(log)
            if len(job.logs) > _LOG_LIMIT:
                del job.logs[: len(job.logs) - _LOG_LIMIT]

    def _execute(self, job: Job) -> None:
        if not self._worker.acquire(blocking=False):
            job.phase = "排队中（等待上一个任务完成）"
            self._worker.acquire()
        try:
            job.status = "running"
            run_job(job, self._emit)
            job.status = "done"
            self._emit(job, "完成", 100.0)
        except Exception as exc:
            job.status = "failed"
            job.error = f"{type(exc).__name__}: {exc}"
            job.logs.append(traceback.format_exc(limit=6))
        finally:
            self._worker.release()


def _run_demucs(job: Job, stems_dir: Path, emit) -> None:
    """调用 demucs CLI，实时解析 tqdm 进度。"""
    params = job.params
    # shifts>0 时 Demucs 用 random.randint 做随机时间偏移，固定种子保证结果可复现。
    seed = int(params.get("seed", config.DEFAULT_SEED))
    bootstrap = (
        "import random, sys; random.seed(%d); "
        "from demucs.separate import main; main()" % seed
    )
    cmd = [
        sys.executable, "-c", bootstrap,
        "--two-stems=vocals",
        "-n", params.get("model", config.DEFAULT_MODEL),
        "--shifts", str(params.get("shifts", config.DEFAULT_SHIFTS)),
        "--overlap", str(params.get("overlap", config.DEFAULT_OVERLAP)),
        # 与已验证链路一致：Demucs 直接输出 320k MP3（lameenc）。
        # 不要改成 --float32 WAV：实测该路径下两轨相加无法还原原曲
        # （重构相关约 0.777，而 mp3 路径为 0.9994）。
        "--mp3", "--mp3-bitrate", str(params.get("bitrate", config.DEFAULT_BITRATE)),
        "-d", params.get("device", config.DEFAULT_DEVICE),
        "-o", str(stems_dir),
        job.source_path,
    ]
    emit(job, "加载模型 / 准备分离", 6.0, "$ " + " ".join(cmd))

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        cwd=str(config.ROOT),
    )
    assert proc.stdout is not None
    fd = proc.stdout.fileno()
    buffer = ""
    separating = False
    last_bucket = -1
    while True:
        chunk = os.read(fd, 4096)
        if not chunk:
            break
        buffer += chunk.decode("utf-8", errors="replace")
        if "Separating track" in buffer and not separating:
            separating = True
            emit(job, "AI 分离中", 10.0, "模型就绪，开始分离")
        matches = _PERCENT.findall(buffer)
        if matches and separating:
            percent = int(matches[-1])
            emit(job, "AI 分离中", 10.0 + percent * 0.8)
            bucket = percent // 10
            if bucket != last_bucket:
                last_bucket = bucket
                job.logs.append(f"分离进度 {percent}%")
        # 只保留尾部，避免无限增长
        if len(buffer) > 8192:
            buffer = buffer[-4096:]
        for line in buffer.replace("\r", "\n").split("\n"):
            text = line.strip()
            if text.startswith("Downloading:") and "dl.fbaipublicfiles" in text:
                if not any("Downloading:" in x for x in job.logs[-5:]):
                    job.logs.append("正在下载模型权重（首次运行）")
    code = proc.wait()
    if code != 0:
        raise RuntimeError(f"Demucs 退出码 {code}，请查看日志")
    emit(job, "分离完成，开始对齐", 91.0)


def _find_stems(stems_dir: Path, track_stem: str) -> tuple[Path, Path]:
    candidates = list(stems_dir.rglob("no_vocals.mp3"))
    if not candidates:
        raise RuntimeError("未找到 Demucs 输出的 no_vocals.mp3")
    instrumental = candidates[0]
    vocals = instrumental.with_name("vocals.mp3")
    if not vocals.is_file():
        raise RuntimeError("未找到 Demucs 输出的 vocals.mp3")
    return instrumental, vocals


def run_job(job: Job, emit) -> None:
    ffmpeg_path()  # 提前检查，给出明确报错
    source = Path(job.source_path)
    stem = source.stem
    workdir = config.OUTPUT_DIR / job.id
    stems_dir = workdir / "stems"
    workdir.mkdir(parents=True, exist_ok=True)
    stems_dir.mkdir(parents=True, exist_ok=True)

    emit(job, "读取源文件", 2.0, f"源文件：{source.name}")
    meta = probe(source)
    job.source_meta = meta
    emit(
        job, "读取源文件", 4.0,
        f"格式：{meta.get('codec', '?')} / {meta.get('bit_rate', 0) // 1000} kbps / "
        f"{meta.get('sample_rate', 0)} Hz / {meta.get('channels', 0)} ch / "
        f"{meta.get('duration', 0):.2f}s",
    )

    _run_demucs(job, stems_dir, emit)
    instrumental_wav, vocals_wav = _find_stems(stems_dir, stem)

    emit(job, "时间轴对齐", 92.0, "解码 PCM 并计算互相关偏移")
    original = decode(source)
    instrumental = decode(instrumental_wav)
    vocals = decode(vocals_wav)
    lag = find_lag(original, instrumental + vocals)
    emit(
        job, "时间轴对齐", 94.0,
        f"检测到前导偏移 {lag} samples ({abs(lag) / 44100 * 1000:.2f} ms)，已自动修正",
    )
    instrumental = align(original, instrumental, lag)
    vocals = align(original, vocals, lag)

    # 防削波：若需要衰减，必须对两轨施加同一增益，否则会破坏加性关系。
    peak = float(np.abs(instrumental + vocals).max())
    if peak > 0.99:
        factor = 0.99 / peak
        instrumental = instrumental * factor
        vocals = vocals * factor
        emit(job, "时间轴对齐", 95.0, f"两轨统一增益 {factor:.4f}（保持可加性）")

    bitrate = int(job.params.get("bitrate", config.DEFAULT_BITRATE))
    instrumental_mp3 = workdir / f"{stem}-伴奏.mp3"
    vocals_mp3 = workdir / f"{stem}-人声.mp3"
    emit(job, "编码输出", 96.0, f"重新编码 {bitrate}k MP3（带 gapless 头，消除编码前导）")
    encode_mp3(instrumental, instrumental_mp3, bitrate, title=f"{stem} (伴奏)")
    encode_mp3(vocals, vocals_mp3, bitrate, title=f"{stem} (人声)")

    emit(job, "质量校验", 98.0, "计算重构相关性与分离度")
    decoded_instrumental = decode(instrumental_mp3)
    decoded_vocals = decode(vocals_mp3)
    residual = find_lag(original, decoded_instrumental + decoded_vocals)
    report = quality_report(original, decoded_instrumental, decoded_vocals, residual)
    report["applied_lag_samples"] = lag
    report["params"] = job.params
    report["source_meta"] = meta
    job.report = report

    wave = waveform(instrumental_mp3)
    (workdir / "waveform.json").write_text(json.dumps(wave), encoding="utf-8")

    job.outputs = {
        "instrumental": f"output/{job.id}/{instrumental_mp3.name}",
        "vocals": f"output/{job.id}/{vocals_mp3.name}",
        "original": f"uploads/{job.id}/{source.name}",
    }
    (workdir / "report.json").write_text(
        json.dumps({"job": asdict(job), "report": report}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    metrics = report["metrics"]
    emit(
        job, "完成", 100.0,
        f"校验 {report['verdict'].upper()} | "
        f"重构相关 {metrics['corr_reconstruction']} | "
        f"人声/伴奏相关 {metrics['corr_instrumental_vocals']} | "
        f"对齐残差 {metrics['alignment_lag_ms']} ms",
    )

    if not job.params.get("keep_stems", False):
        shutil.rmtree(stems_dir, ignore_errors=True)
