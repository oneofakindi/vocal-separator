# Vocal Separator Studio

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/oneofakindi/vocal-separator)

**在线使用**：[在 GitHub Codespaces 中打开 →](https://codespaces.new/oneofakindi/vocal-separator) — 不用装任何东西，浏览器里直接跑起完整界面，详见下方「在线使用」章节。

本地 AI 人声 / 伴奏分离工作台。上传一首歌，得到**纯伴奏**与**人声**两条独立音轨，附带可复现的质量校验报告。全过程在本机完成，音频不会上传到任何外部服务。

界面为浏览器单页（FastAPI + 原生 HTML/CSS/JS，无 CDN、无前端构建），分离引擎为 [Demucs](https://github.com/facebookresearch/demucs) 的 `htdemucs` 模型。

## 能力

- **不降质的完整链路**：Demucs htdemucs 两轨分离 → 时间轴对齐修正 → libmp3lame 320 kbps + gapless(Xing) 头 → 数值质量校验
- **自动时间轴对齐**：用 FFT 互相关求取输出与源曲的偏移并裁切，解决 MP3 编码前导造成的约 50 ms 错位（用于跟唱 / 对齐视频时不会差半拍）
- **质量报告**：重构相关性、人声/伴奏解耦度、对齐残差、各轨电平，判定 `pass` / `warn`
- **可视化**：拖拽上传、实时进度与日志、三轨试听对比、伴奏波形（可点击跳转）、指标卡片、一键下载
- **可调参数**：模型（`htdemucs` / `htdemucs_ft` / `mdx_extra_q` 等）、shifts、overlap、比特率、CPU/CUDA

### 实测品质基准

以 320 kbps / 44.1 kHz / 立体声 / 3 分 14 秒的流行歌曲为输入，默认参数下的校验结果：

| 指标 | 数值 | 判据 |
| --- | --- | --- |
| `corr(原曲, 伴奏+人声)` | 0.9994 | ≥ 0.99 |
| `corr(伴奏, 人声)` | 0.0488 | ≤ 0.20 |
| `corr(原曲, 伴奏)` | 0.6920 | 参考 |
| 对齐残差 | 0.00 ms | ≤ 1 ms |
| 伴奏电平 | −15.4 dBFS（max −0.2 dBFS，未削波） | 参考 |

工具端到端复现结果：`PASS`，重构相关 `0.99932`、人声/伴奏相关 `0.04843`、对齐残差 `0.00 ms`；出品伴奏与上述已验证文件的相关系数 `0.9984`。

## 快速开始

```bash
pip install -r requirements.txt
python run.py
```

启动后自动打开 `http://127.0.0.1:8765`。

**ffmpeg 是唯一外部依赖**（用于解码与 MP3 编码）：加入 PATH，或设置环境变量指向可执行文件：

```bash
# Windows (PowerShell)
$env:FFMPEG_PATH = "C:\path\to\ffmpeg.exe"
$env:FFPROBE_PATH = "C:\path\to\ffprobe.exe"
python run.py

# Linux / macOS
export FFMPEG_PATH=/usr/bin/ffmpeg
python run.py
```

可选环境变量：`VS_DATA_DIR`（运行时数据目录，默认项目下 `.data/`）、`VS_HOST` / `VS_PORT`（监听地址与端口，默认 `127.0.0.1:8765`）、`VS_OPEN_BROWSER=0`（禁止自动打开浏览器，容器/CI 用）。

> 首次运行会下载 `htdemucs` 模型权重（约 80 MB），缓存在 `~/.cache/torch/hub/checkpoints/`。若 HuggingFace 不可达，Demucs 会自动回退到 `dl.fbaipublicfiles.com`。

## 在线使用（GitHub Codespaces）

**访问链接**：https://codespaces.new/oneofakindi/vocal-separator （仓库地址 https://github.com/oneofakindi/vocal-separator）

点开链接后按 **Create codespace**，后续全自动：

1. 首次创建自动执行 `postCreateCommand`：安装 ffmpeg、**CPU 版 torch**（避免无 GPU 环境拉取数 GB 的 CUDA 依赖）和项目依赖，约 3–5 分钟
2. `postStartCommand` 自动启动服务，8765 端口自动转发
3. 在 **Ports** 面板点 8765 的「在浏览器中打开」（首次通常会自动弹出预览），即进入界面
4. 拖拽上传音频 → 开始分离 → 试听原曲 / 伴奏 / 人声、查看质量指标并下载

> GitHub 不提供常驻的公共访问地址：转发 URL 形如 `https://<codespace-name>-8765.app.github.dev`，随你的 codespace 生成、关闭后失效。所以上面的链接是**一键创建入口**，不是一个永远在线的站点。

容器差异由环境变量处理：`VS_HOST=0.0.0.0`（端口转发必需）、`VS_OPEN_BROWSER=0`（云端不开浏览器）、`FFMPEG_PATH` / `FFPROBE_PATH` 指向 `/usr/bin`。

注意：

- 首次分离会再下载约 80 MB 模型权重，属正常现象
- Codespaces 免费额度为 2 核 CPU，3 分 14 秒的曲子纯 CPU 推理约 1–2 分钟（本机实测 78 秒）
- 音频在 Codespace 容器内处理，不经过第三方分离网站；但 Codespace 本身是 GitHub 的云环境，介意文件上云的话仍建议本地运行
- **GitHub Pages 无法运行本项目**（只托管静态页面，没有 Python 后端）。`docs/ci.yml.example` 是 Actions 自检示例（依赖安装、语法/导入检查、接口健康检查），同样**不提供常驻界面**；GitHub 要求凭据具备 `workflow` scope 才能写入 `.github/workflows/` 下的文件，故以示例形式提供，需要时复制为 `.github/workflows/ci.yml` 即可

## 工作原理

1. **分离**：调用 Demucs `--two-stems=vocals -n htdemucs --mp3 --mp3-bitrate 320`，与已验证链路一致。
   - 输出格式不要改：实测改成 `--float32` WAV 后，两轨相加无法还原原曲（重构相关约 0.777，MP3 路径为 0.9994）。
   - `--shifts` 内部使用 `random.randint` 做随机时间偏移，引擎固定随机种子（默认 0）以保证结果可复现。
2. **对齐与防削波**：把原曲与 `伴奏+人声` 解码为 44.1 kHz 立体声 PCM，用 FFT 互相关求最佳 lag 并精修到单样本，再裁切/补零对齐。这一步消除 Demucs 输出 MP3 约 50 ms 的编码前导。若需要衰减，**两轨施加同一增益**，保持可加性。
3. **编码**：libmp3lame 320 kbps，写 Xing/LAME 头（解码端自动跳过 encoder delay）与 ID3 标签。
4. **校验**：再次解码成品，计算 `corr(原曲, 伴奏+人声)`、`corr(伴奏, 人声)`、残差 lag 与各轨 dBFS，生成 `report.json`。

中间 WAV 分轨默认在完成后清理，可在高级设置中勾选保留。

## API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/config` | 环境状态、可用模型、默认参数 |
| `POST` | `/api/separate` | 上传音频并创建任务（multipart） |
| `GET` | `/api/jobs` | 任务列表 |
| `GET` | `/api/jobs/{id}` | 任务状态、进度、日志、报告 |
| `GET` | `/api/waveform/{id}` | 伴奏波形包络 |
| `GET` | `/media/...` | 试听与下载（支持 Range） |

## 项目结构

```
vocal-separator/
├── app.py                 # FastAPI 服务与接口
├── run.py                 # 一键启动
├── core/
│   ├── config.py          # 配置与默认参数
│   ├── ffmpeg.py          # 解码/编码/探测/互相关/波形
│   ├── engine.py          # 分离流程编排与任务管理
│   └── quality.py         # 质量指标与判定
├── static/                # 单页界面（无外部依赖）
├── .devcontainer/         # Codespaces 一键环境
├── docs/ci.yml.example    # CI 配置示例
├── requirements.txt
└── README.md
```

## 说明

分离结果仅供个人学习、试听与自用（例如制作手机铃声）。请遵守所涉音乐作品的著作权规定，勿用于公开传播或商业用途。
