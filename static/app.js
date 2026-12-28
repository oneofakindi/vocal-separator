"use strict";

const $ = (id) => document.getElementById(id);
const el = {
  envBadge: $("envBadge"), envText: $("envText"),
  dropzone: $("dropzone"), fileInput: $("fileInput"), fileName: $("fileName"), fileMeta: $("fileMeta"),
  model: $("model"), bitrate: $("bitrate"), shifts: $("shifts"), overlap: $("overlap"),
  device: $("device"), seed: $("seed"), keepStems: $("keepStems"), startBtn: $("startBtn"),
  progressCard: $("progressCard"), phaseText: $("phaseText"),
  progressFill: $("progressFill"), progressNum: $("progressNum"), logbox: $("logbox"),
  resultCard: $("resultCard"), emptyState: $("emptyState"), verdict: $("verdict"),
  metrics: $("metrics"), wave: $("wave"),
  historyCard: $("historyCard"), historyList: $("historyList"),
};

let selectedFile = null;
let activeJob = null;
let pollTimer = null;
let wavePeaks = null;

const mediaUrl = (path) => "/media/" + path.split("/").map(encodeURIComponent).join("/");
const escapeHtml = (s) => String(s).replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"})[c]);

async function loadConfig() {
  try {
    const cfg = await (await fetch("/api/config")).json();
    el.model.innerHTML = cfg.models.map((m) => `<option value="${m}">${m}</option>`).join("");
    el.model.value = cfg.defaults.model;
    el.bitrate.value = String(cfg.defaults.bitrate);
    el.shifts.value = cfg.defaults.shifts;
    el.overlap.value = cfg.defaults.overlap;
    el.device.value = cfg.defaults.device;
    if (cfg.defaults.seed !== undefined) el.seed.value = cfg.defaults.seed;
    const env = cfg.environment;
    el.envBadge.className = "env-badge " + (env.ffmpeg_ready ? "ok" : "bad");
    el.envText.textContent = env.ffmpeg_ready
      ? `引擎就绪 · ${env.ffmpeg_path}`
      : "未找到 ffmpeg，请设置 FFMPEG_PATH 后重启";
    el.fileMeta.textContent = `最大 ${cfg.max_upload_mb} MB`;
    return cfg;
  } catch (err) {
    el.envText.textContent = "无法连接服务：" + err.message;
    el.envBadge.className = "env-badge bad";
  }
}

function pickFile(file) {
  if (!file) return;
  selectedFile = file;
  el.fileName.textContent = `${file.name} · ${(file.size / 1048576).toFixed(2)} MB`;
  el.dropzone.classList.add("has-file");
  el.startBtn.disabled = false;
}

el.dropzone.addEventListener("click", () => el.fileInput.click());
el.dropzone.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") el.fileInput.click(); });
el.fileInput.addEventListener("change", (e) => pickFile(e.target.files[0]));
["dragenter", "dragover"].forEach((t) => el.dropzone.addEventListener(t, (e) => {
  e.preventDefault(); el.dropzone.classList.add("dragging");
}));
["dragleave", "drop"].forEach((t) => el.dropzone.addEventListener(t, (e) => {
  e.preventDefault(); el.dropzone.classList.remove("dragging");
}));
el.dropzone.addEventListener("drop", (e) => pickFile(e.dataTransfer.files[0]));

el.startBtn.addEventListener("click", async () => {
  if (!selectedFile) return;
  el.startBtn.disabled = true;
  el.progressCard.hidden = false;
  el.resultCard.hidden = true;
  el.emptyState.hidden = true;
  setProgress("上传中", 0, "提交音频文件…");

  const form = new FormData();
  form.append("file", selectedFile);
  form.append("model", el.model.value);
  form.append("shifts", el.shifts.value);
  form.append("overlap", el.overlap.value);
  form.append("bitrate", el.bitrate.value);
  form.append("device", el.device.value);
  form.append("seed", el.seed.value);
  form.append("keep_stems", el.keepStems.checked ? "true" : "false");

  try {
    const res = await fetch("/api/separate", { method: "POST", body: form });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || JSON.stringify(data));
    activeJob = data.job_id;
    setProgress("排队中", 1, `任务 ${activeJob} 已创建`);
    clearInterval(pollTimer);
    pollTimer = setInterval(poll, 600);
    poll();
  } catch (err) {
    setProgress("提交失败", 0, String(err));
    el.startBtn.disabled = false;
  }
});

function setProgress(phase, value, log) {
  el.phaseText.textContent = phase;
  el.progressFill.style.width = value + "%";
  el.progressNum.textContent = value.toFixed(1) + "%";
  if (log) el.logbox.textContent += (el.logbox.textContent ? "\n" : "") + log;
  el.logbox.scrollTop = el.logbox.scrollHeight;
}

async function poll() {
  if (!activeJob) return;
  try {
    const job = await (await fetch(`/api/jobs/${activeJob}`)).json();
    el.phaseText.textContent = job.phase;
    el.progressFill.style.width = job.progress + "%";
    el.progressNum.textContent = job.progress.toFixed(1) + "%";
    el.logbox.textContent = (job.logs || []).join("\n");
    el.logbox.scrollTop = el.logbox.scrollHeight;

    if (job.status === "done") {
      clearInterval(pollTimer); pollTimer = null;
      el.startBtn.disabled = false;
      renderResult(job);
      loadHistory();
    } else if (job.status === "failed") {
      clearInterval(pollTimer); pollTimer = null;
      el.startBtn.disabled = false;
      setProgress("失败", job.progress, (job.error || "未知错误"));
    }
  } catch (err) {
    // 网络抖动时静默重试
  }
}

function renderResult(job) {
  const out = job.outputs || {};
  $("audioOriginal").src = mediaUrl(out.original);
  $("audioInstrumental").src = mediaUrl(out.instrumental);
  $("audioVocals").src = mediaUrl(out.vocals);
  $("dlInstrumental").href = mediaUrl(out.instrumental);
  $("dlVocals").href = mediaUrl(out.vocals);
  $("dlInstrumental").setAttribute("download", out.instrumental.split("/").pop());
  $("dlVocals").setAttribute("download", out.vocals.split("/").pop());

  const r = job.report || {};
  const m = r.metrics || {};
  el.verdict.textContent = r.verdict === "pass" ? "品质校验通过" : (r.verdict === "warn" ? "请留意指标" : "—");
  el.verdict.className = "verdict " + (r.verdict || "");

  const items = [
    ["重构相关性", m.corr_reconstruction, "≥ 0.99", (m.corr_reconstruction || 0) >= 0.99],
    ["人声/伴奏相关", m.corr_instrumental_vocals, "≤ 0.20", (m.corr_instrumental_vocals ?? 1) <= 0.20],
    ["对齐残差", m.alignment_lag_ms, "ms · ≤ 1", (m.alignment_lag_ms ?? 99) <= 1],
    ["时长", m.duration_s, "s", true],
  ];
  el.metrics.innerHTML = items.map(([k, v, sub, good]) =>
    `<div class="metric"><span class="k">${escapeHtml(k)}</span><span class="v ${good ? "good" : "warn"}">${v ?? "—"}<span class="sub">${escapeHtml(sub)}</span></span></div>`
  ).join("");

  el.resultCard.hidden = false;
  fetch(`/api/waveform/${job.id}`).then((r) => r.json()).then((w) => {
    wavePeaks = w.peaks || [];
    drawWave();
  }).catch(() => {});
}

function drawWave(progress = 0) {
  const canvas = el.wave;
  const ratio = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  canvas.width = w * ratio; canvas.height = h * ratio;
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  ctx.clearRect(0, 0, w, h);
  if (!wavePeaks || !wavePeaks.length) return;
  const n = wavePeaks.length, bw = w / n, mid = h / 2;
  for (let k = 0; k < n; k++) {
    const amp = Math.max(1, wavePeaks[k] * (h * 0.44));
    ctx.fillStyle = (k / n) <= progress ? "rgba(76,201,216,.95)" : "rgba(123,140,255,.55)";
    ctx.fillRect(k * bw, mid - amp, Math.max(1, bw - 0.6), amp * 2);
  }
}

el.wave.addEventListener("click", (e) => {
  const audio = $("audioInstrumental");
  if (!audio.duration) return;
  const rect = el.wave.getBoundingClientRect();
  audio.currentTime = ((e.clientX - rect.left) / rect.width) * audio.duration;
});
$("audioInstrumental").addEventListener("timeupdate", (e) => {
  const a = e.target;
  if (a.duration) drawWave(a.currentTime / a.duration);
});
window.addEventListener("resize", () => drawWave());

async function loadHistory() {
  try {
    const jobs = await (await fetch("/api/jobs")).json();
    const done = jobs.filter((j) => j.status === "done" || j.status === "failed");
    if (!done.length) { el.historyCard.hidden = true; return; }
    el.historyCard.hidden = false;
    el.historyList.innerHTML = done.slice(0, 20).map((j) =>
      `<div class="history-item" data-id="${j.id}"><span>${escapeHtml(j.source_name)}</span><span class="st">${j.status === "done" ? "完成" : "失败"}</span></div>`
    ).join("");
    el.historyList.querySelectorAll(".history-item").forEach((node) => {
      node.addEventListener("click", async () => {
        activeJob = node.dataset.id;
        const job = await (await fetch(`/api/jobs/${activeJob}`)).json();
        el.resultCard.hidden = false; el.emptyState.hidden = true;
        el.progressCard.hidden = false;
        setProgress(job.phase, job.progress);
        el.logbox.textContent = (job.logs || []).join("\n");
        if (job.status === "done") renderResult(job);
      });
    });
  } catch (err) { /* 忽略 */ }
}

loadConfig().then(loadHistory);
