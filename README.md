# 拾音 · Kotoba Local

拾音在 Apple Silicon Mac 上把日语录音和视频转成带时间戳的逐字稿。音频、任务、模型和逐字稿均保存在本机。默认使用 Ruby-ASR 1.7B，也可在新建转写时选择 Kotoba-Whisper v2.0。

## 安装和启动

需要原生 arm64 终端、Node.js 24、pnpm 9.15.7、uv，以及 `ffmpeg` 和 `ffprobe`。使用 nvm 时，可以在项目目录运行 `nvm install` 安装并启用 Node.js 24。可以用 `brew install ffmpeg` 安装媒体工具。uv 在项目目录中安装 Python 3.12 并创建虚拟环境。Intel Mac 可以安装界面和 API 依赖，但无法使用 MLX 推理。

```sh
pnpm run setup
pnpm dev
```

启动后，在「模型管理」下载 Ruby-ASR 及配套的时间对齐模型。

默认打开 [http://127.0.0.1:3000](http://127.0.0.1:3000)，API 位于 [http://127.0.0.1:8000](http://127.0.0.1:8000)。当前工作目录的本地 `.env` 使用 Web 端口 **3002**，访问 [http://127.0.0.1:3002](http://127.0.0.1:3002)。如果端口冲突，可以参考 [.env.example](./.env.example) 设置 `KOTOBA_WEB_PORT` 或 `KOTOBA_API_PORT`。启动终端按 **Ctrl+C** 可停止 Web、API 和 Worker。

`pnpm setup` 和 `pnpm doctor` 会优先进入 pnpm 自身的命令。项目脚本使用 **`pnpm run setup`** 和 **`pnpm run doctor`**。

## 转写自己的录音

1. 在「新建转写」中拖入文件，或点击「选择文件」。可导入 MP3、M4A、WAV、AAC、FLAC、MP4、MOV 和 WebM，支持中文、日文及含空格的文件名。
2. 可选填「专有名词与校正」。每行填写一个模型识别提示，或用 `误写→正确写法` 添加精确替换，例如 `藤井風邪→藤井風`。点击「开始转写」后，Worker 提取首条音轨并转换为 16 kHz、单声道、16-bit PCM。上传上限默认为 8 GiB，音轨时长上限默认为 8 小时。
3. 详情页显示真实处理进度和预计剩余时间。转写完成后，可点击时间戳播放、调速、搜索、编辑片段及复制全文。导出支持 TXT 纯文本、TXT 带时间戳、JSON、SRT、VTT 和 Markdown。
4. 在「转写历史」中按文件名查找。已完成的任务可以重新转写。删除记录需确认，随后会删除拾音保存的文件副本、播放音轨和逐字稿。

打开逐字稿详情时，默认开启「分词」和「假名注音」，两项可以独立关闭。分词显示词的边界，注音把本地词典给出的平假名读音显示在含汉字的词上方。罕见人名和多音词仍可能需要人工核对。

点时间戳旁的循环图标即可反复播放该段，前后各留约 0.25 秒并沿用当前倍速。再点一次图标，或在播放器中点「结束循环」，就可以继续顺播。

应用默认一次转写一个任务。长音频以约 24 秒为一块，并在切点前后 2 秒内寻找短暂停顿。每侧最多保留 2 秒上下文。使用词级对齐确定块边界归属，过滤纯标点片段，并处理相邻片段的时间重叠。SQLite 在同一事务中提交片段和对应进度。取消会在当前推理块结束后生效。失败、取消或服务中断后，可以从最后一个已提交的块继续。

## 模型和本地数据

「模型管理」支持下载模型。Kotoba-Whisper 还可手动校验、加载和卸载。首次识别会加载所选模型，后续使用同一模型的任务复用已加载的权重。Kotoba-Whisper 的识别参数是 `language="ja"`、`task="transcribe"`、`temperature=0.0` 和 `condition_on_previous_text=False`。

下载通过 Hugging Face 的 `snapshot_download` 固定到版本 `1a5ac6e52394898ef8996212e849d964e0dfb9ae`，文件约 1.51 GB。下载失败会重试并复用已经校验通过的文件。应用校验权重的 SHA-256、配置的 Git blob 校验值和文件大小。成功后始终按本地路径加载，可断网运行。来源为 [Kotoba-Whisper v2.0 原始模型](https://huggingface.co/kotoba-tech/kotoba-whisper-v2.0) 和 [MLX 社区转换模型](https://huggingface.co/kaiinui/kotoba-whisper-v2.0-mlx)。

可在「模型管理」下载 [Ruby-ASR Verbatim](https://huggingface.co/hshispeech/Ruby-ASR-1.7B) 和配套的 [Qwen3 ForcedAligner 8-bit](https://huggingface.co/mlx-community/Qwen3-ForcedAligner-0.6B-8bit)，共约 5.4 GB。完整性校验通过后，就可以使用默认选中的「Ruby-ASR 1.7B」开始转写。句子时间来自录音对齐，假名优先使用 Ruby-ASR 的输出，未提供读音的位置由 Sudachi 补充。模型和对齐器均可离线运行。任务会保存所选模型，继续或重新转写时沿用该模型。

| 目录 | 内容 |
| --- | --- |
| `data/models/kotoba-whisper-v2.0/` | 权重、配置和校验状态 |
| `data/uploads/` | 导入的原始媒体副本，以 UUID 命名 |
| `data/results/` | 用于播放和续跑的 PCM WAV，约 230 MB / 两小时 |
| `data/database/` | SQLite 任务、进度、逐字稿和修改 |
| `data/temp/` | 转换中间文件与本地测试素材 |

服务只监听回环地址。API 限制浏览器来源，播放接口支持 HTTP Range 请求。FFmpeg 仅能读取本地媒体协议和受支持的容器，运行日志不记录音频内容或逐字稿。

## 开发和验证

| 命令 | 用途 |
| --- | --- |
| `pnpm run setup` | 按锁文件安装依赖并初始化数据目录和 SQLite |
| `pnpm model:download` | 下载或复用已校验的 Kotoba-Whisper 模型 |
| `pnpm dev` | 同时启动 Web、API 和转写 Worker |
| `pnpm run doctor` | 查看硬件、工具版本和模型状态 |
| `pnpm test` | 运行 Python 单元与 API 集成测试 |
| `pnpm check` | 运行前端 ESLint、TypeScript、后端 Ruff、Pyright 和测试 |
| `pnpm build` | 构建前端生产包 |
| `pnpm test:real` | 使用 Kyoko 合成日语样本并在离线模式下运行真实模型 |

真实测试于 2026 年 12 月 13 日在 macOS 26.6.2、Apple M5 Pro 和 24 GB 内存上完成。项目 Python 为 3.12.14，FFmpeg 为 9.0.2，`mlx-whisper` 为 0.4.3。

| 短样本指标 | 测量值 |
| --- | ---: |
| 模型加载，含 Python 推理库导入 | 26.13 秒 |
| 音频时长 | 7.53 秒 |
| 模型已加载后的转写耗时 | 3.03 秒 |
| 实时率 RTF（推理耗时 ÷ 音频时长） | 0.402 |
| 推理进程峰值 RSS | 1,132,118,016 B（约 1.05 GiB） |

真实模型返回了两个片段。识别文本如下，保留模型输出的标点。

```text
00:00:00.000 → 00:00:01.860  皆さんお疲れ様です。
00:00:01.860 → 00:00:07.400  本日の会議では新しいプロジェクトについて話し合いたいと思います。
```

另用一段 7,201 秒的合成音频通过真实 API 测试了转写、取消和恢复。取消时已提交 24 秒，恢复后完成全长，保留了已提交的片段，并识别了 7,191.92 秒后出现的日语。该音频主要由静音和四段合成语音组成，真实会议的耗时和识别准确率随录音而变化。

Python 自动化测试覆盖真实 FFmpeg 视频音轨提取、两小时文件转换、毫秒级时间戳、SRT/VTT、HTTP Range、删除、取消及失败和重启恢复。任务状态测试使用可控推理替身复现中断，真实日语识别由上面的真实模型测试单独验证。

Chrome 联调通过了模型校验、加载和卸载，以及本地导入、真实转写、时间戳跳转、调速、逐字稿搜索与编辑、复制、六种导出、历史搜索、主题切换和确认删除。

后端通过 `TranscriptionProvider` 接入推理引擎。第一版的逐字稿为日语带时间戳的分段文本。
