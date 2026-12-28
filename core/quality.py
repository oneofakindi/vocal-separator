"""质量校验：把"这一版"的验证指标固化为可复现的报告。

判据来自实测：
  corr(原曲, 伴奏+人声) >= 0.99  两轨相加可还原原曲
  corr(伴奏, 人声)      <= 0.20  人声与伴奏已解耦
  对齐残差              <= 1 ms   与源曲时间轴一致
"""
from __future__ import annotations

import numpy as np

from .ffmpeg import SAMPLE_RATE


def _rms(signal: np.ndarray) -> float:
    return float(np.sqrt(np.mean(signal ** 2)))


def _dbfs(signal: np.ndarray) -> float:
    value = _rms(signal)
    return float(20 * np.log10(value)) if value > 0 else -120.0


def _corr(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.corrcoef(a.ravel(), b.ravel())[0, 1])


def quality_report(
    original: np.ndarray,
    instrumental: np.ndarray,
    vocals: np.ndarray,
    applied_lag: int,
) -> dict:
    """生成质量报告。三个输入必须已在同一时间轴上。"""
    n = min(len(original), len(instrumental), len(vocals))
    o = original[:n]
    i = instrumental[:n]
    v = vocals[:n]

    reconstruction = _corr(o, i + v)
    separation = _corr(i, v)
    lag_ms = abs(applied_lag) / SAMPLE_RATE * 1000

    checks = {
        "reconstruction": reconstruction >= 0.99,
        "separation": separation <= 0.20,
        "alignment": lag_ms <= 1.0,
        "non_silent": _rms(i) > 1e-4,
    }
    verdict = "pass" if all(checks.values()) else "warn"

    return {
        "verdict": verdict,
        "checks": checks,
        "metrics": {
            "corr_reconstruction": round(reconstruction, 5),
            "corr_original_instrumental": round(_corr(o, i), 5),
            "corr_instrumental_vocals": round(separation, 5),
            "alignment_lag_ms": round(lag_ms, 3),
            "duration_s": round(n / SAMPLE_RATE, 3),
            "samples": n,
        },
        "levels_dbfs": {
            "original": round(_dbfs(o), 2),
            "instrumental": round(_dbfs(i), 2),
            "vocals": round(_dbfs(v), 2),
        },
    }
