"""Vocal Separator Studio — FastAPI 服务入口。"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from core import config
from core.engine import JobManager
from core.ffmpeg import find_executable, waveform

app = FastAPI(
    title="Vocal Separator Studio",
    description="本地 AI 人声/伴奏分离工作台（Demucs htdemucs）",
    version="1.0.0",
)
manager = JobManager()
STATIC_DIR = config.ROOT / "static"


def _environment() -> dict:
    ffmpeg = find_executable("ffmpeg")
    return {
        "ffmpeg_ready": ffmpeg is not None,
        "ffmpeg_path": str(ffmpeg) if ffmpeg else "",
        "ffprobe_ready": find_executable("ffprobe") is not None,
    }


@app.get("/api/config")
def get_config():
    return {
        "environment": _environment(),
        "models": list(config.AVAILABLE_MODELS),
        "defaults": {
            "model": config.DEFAULT_MODEL,
            "shifts": config.DEFAULT_SHIFTS,
            "overlap": config.DEFAULT_OVERLAP,
            "bitrate": config.DEFAULT_BITRATE,
            "device": config.DEFAULT_DEVICE,
            "seed": config.DEFAULT_SEED,
        },
        "max_upload_mb": config.MAX_UPLOAD_MB,
        "allowed_extensions": sorted(config.ALLOWED_EXTENSIONS),
    }


@app.post("/api/separate")
async def separate(
    file: UploadFile = File(...),
    model: str = Form(config.DEFAULT_MODEL),
    shifts: int = Form(config.DEFAULT_SHIFTS),
    overlap: float = Form(config.DEFAULT_OVERLAP),
    bitrate: int = Form(config.DEFAULT_BITRATE),
    device: str = Form(config.DEFAULT_DEVICE),
    keep_stems: bool = Form(False),
    seed: int = Form(config.DEFAULT_SEED),
):
    if not _environment()["ffmpeg_ready"]:
        raise HTTPException(400, "未找到 ffmpeg，请设置 FFMPEG_PATH 环境变量后重启服务")
    if model not in config.AVAILABLE_MODELS:
        raise HTTPException(400, f"不支持的模型：{model}")

    filename = Path(file.filename or "").name
    suffix = Path(filename).suffix.lower()
    if suffix not in config.ALLOWED_EXTENSIONS:
        raise HTTPException(400, f"不支持的文件格式：{suffix or '未知'}")

    import uuid
    job_id = uuid.uuid4().hex[:12]
    upload_dir = config.UPLOAD_DIR / job_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    destination = upload_dir / filename

    written = 0
    limit = config.MAX_UPLOAD_MB * 1024 * 1024
    with destination.open("wb") as handle:
        while chunk := await file.read(1024 * 1024):
            written += len(chunk)
            if written > limit:
                handle.close()
                shutil.rmtree(upload_dir, ignore_errors=True)
                raise HTTPException(400, f"文件超过 {config.MAX_UPLOAD_MB} MB 限制")
            handle.write(chunk)
    if written == 0:
        shutil.rmtree(upload_dir, ignore_errors=True)
        raise HTTPException(400, "上传的文件为空")

    params = {
        "model": model,
        "shifts": shifts,
        "overlap": overlap,
        "bitrate": bitrate,
        "device": device,
        "keep_stems": keep_stems,
        "seed": seed,
    }
    job = manager.create(destination, params)
    return {"job_id": job.id}


@app.get("/api/jobs")
def list_jobs():
    return [
        {
            "id": job.id,
            "source_name": job.source_name,
            "status": job.status,
            "phase": job.phase,
            "progress": job.progress,
            "report": job.report,
        }
        for job in manager.list()
    ]


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    job = manager.get(job_id)
    if job is None:
        raise HTTPException(404, "任务不存在")
    return job.public()


@app.get("/api/waveform/{job_id}")
def get_waveform(job_id: str):
    job = manager.get(job_id)
    if job is None:
        raise HTTPException(404, "任务不存在")
    cached = config.OUTPUT_DIR / job_id / "waveform.json"
    if cached.is_file():
        return json.loads(cached.read_text(encoding="utf-8"))
    if not job.outputs.get("instrumental"):
        raise HTTPException(409, "任务尚未产出伴奏")
    return waveform(config.DATA_DIR / job.outputs["instrumental"])


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount("/media", StaticFiles(directory=config.DATA_DIR), name="media")


@app.exception_handler(Exception)
async def unhandled(request, exc):
    return JSONResponse(status_code=500, content={"detail": f"{type(exc).__name__}: {exc}"})
