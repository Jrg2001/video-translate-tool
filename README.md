# video-translate-tool 视频字幕翻译工具

[![tests](https://github.com/Jrg2001/video-translate-tool/actions/workflows/tests.yml/badge.svg)](https://github.com/Jrg2001/video-translate-tool/actions/workflows/tests.yml)

本地运行的视频处理工具，一站式完成 **语音转写 → 字幕翻译 → 生成 SRT → 烧录字幕视频**。

![演示：选择视频和样式，一键处理，在网页里修改字幕并重新生成](docs/images/demo.gif)

<sub>真实运行录制，操作和等待部分有加速。</sub>

- 基于 `faster-whisper` 进行语音识别，自动选择 GPU / CPU
- 基于 DeepSeek API 并发批量翻译字幕
- 按完整句子翻译，并在标点和词语边界处断句、换行
- 支持单语 / 双语字幕、硬字幕 / 软字幕输出
- 可以直接在网页里修改字幕，几秒内重新生成视频
- 提供 Streamlit 网页界面，支持中英文界面切换和字幕样式实时预览

## 效果展示

### 主界面

左侧是字幕预览和处理进度，右侧是任务设置，字幕样式就在预览下方，改动会立即反映到画面上。预览按 FFmpeg 实际渲染的比例绘制，字号和位置与生成的视频基本一致。

![主界面（中文）](docs/images/ui-overview-zh.png)

### 处理完成

进度条按处理步骤分段，完成后可以直接下载视频和字幕，或者展开 **编辑字幕** 修改内容后重新烧录；如果失败，会标出停在哪一步。

![处理完成](docs/images/ui-done-zh.png)

### 高级设置

Whisper 模型、翻译批次与并发数、详细日志默认折叠在 **高级设置** 中。

<details>
<summary>点击展开截图</summary>

![高级设置](docs/images/ui-full-zh.png)

</details>

### 英文界面

点击右上角的 **中文 / English** 即可切换界面语言，已填写的设置和任务结果会保留。**翻译成** 默认与界面语言一致，手动选择后不再随界面改变；预览字幕显示的就是 **翻译成** 的语言。

![主界面（English）](docs/images/ui-overview-en.png)

### 双语字幕输出示例

双语模式下，第一行为原文，第二行为目标语言译文（以下为示意内容）：

```srt
1
00:00:00,000 --> 00:00:03,200
Welcome back to the channel.
欢迎回到本频道。

2
00:00:03,200 --> 00:00:06,800
Today we're going to talk about subtitles.
今天我们来聊聊字幕。
```

## Windows 一键启动

完成下方依赖安装后，双击项目根目录的 **`start.cmd`** 即可启动网页界面，无需输入启动命令。

- 脚本优先使用项目内的 `.venv` / `venv`，否则使用系统的 `python` 或 `py -3`，要求 Python 3.10 或更新版本。
- 浏览器会自动打开；如果未打开，访问 `http://localhost:8501`。
- 使用期间保留命令窗口，关闭窗口即可停止服务。不要重复启动多个窗口。
- 缺少 Python 或依赖时，窗口会保留并显示提示。FFmpeg 和 API Key 仍按下方说明配置。
- 该脚本仅监听本机地址，适合在自己的电脑上使用。

## 界面语言

页面右上角提供 **中文 / English** 切换，默认显示中文。切换后，界面标签、选项、帮助说明、进度状态和下载按钮会同步更新，并保留当前已输入的设置、上传视频和任务结果。界面语言与视频源语言、字幕目标语言相互独立；切换界面语言不会重新运行任务。

`requirements.txt` 固定了经过测试的依赖版本，更新代码后请重新运行 `pip install -r requirements.txt`。底层技术日志、第三方错误和 Streamlit 上传组件内置提示保留原文，便于排查问题。

## 安装

```bash
pip install -r requirements.txt
```

系统 `PATH` 中需要能找到 FFmpeg。

在项目根目录创建 `.env` 文件：

```env
DEEPSEEK_API_KEY=your_api_key_here
```

更换密钥后不用重启，下一次任务会自动使用新的密钥。翻译默认使用 `deepseek-flash` 模型；如果 DeepSeek 以后更换了模型名，可以在 `.env` 中加一行 `DEEPSEEK_MODEL=新模型名`。

首次使用某个 Whisper 模型时会自动下载，默认保存在用户目录的 `.cache/huggingface` 中。想放到其他位置（例如 D 盘），在 `.env` 中加一行 `WHISPER_MODEL_DIR=D:\WhisperModels`；已经下载过的模型会继续使用，不会重复下载。

## Linux 部署

### 系统依赖

```bash
# FFmpeg 和 ffprobe
sudo apt install -y ffmpeg

# 中日韩字体，用于硬字幕渲染
sudo apt install -y fonts-noto-cjk

# 音频解码库
sudo apt install -y libsndfile1
```

### 方式 A：直接部署（单机 / 局域网）

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# 填写 DEEPSEEK_API_KEY

streamlit run app.py --server.port 8501 --server.address 0.0.0.0
```

如需作为常驻后台服务运行，将 `video-translate.service` 复制到 `/etc/systemd/system/`，修改其中的 `User` 和 `WorkingDirectory` 字段，然后执行：

```bash
sudo systemctl daemon-reload
sudo systemctl enable video-translate
sudo systemctl start video-translate
```

### 方式 B：Docker（推荐用于生产环境）

```bash
cp .env.example .env
# 填写 DEEPSEEK_API_KEY

docker compose up -d
```

启动后访问 `http://<服务器IP>:8501`。

输出文件会持久化到宿主机的 `./outputs/` 目录。Whisper 模型权重缓存在 Docker 命名卷中，容器重启后不会丢失。

## 运行方式

### 命令行脚本

```powershell
# 最简用法：自动识别源语言，生成中文硬字幕视频
python transfer_video_burn.py path/to/video.mp4

# 指定目标语言、双语字幕和输出目录
python transfer_video_burn.py path/to/video.mp4 --target-language en --subtitle-mode bilingual --output-dir my_outputs
```

输出默认写入项目目录下的 `outputs/`。运行 `python transfer_video_burn.py --help` 查看全部参数。

### Streamlit 网页界面

```powershell
streamlit run app.py
```

## 任务模式

右侧面板顶部的标签页提供两种任务模式：

### 翻译视频（转写 → 翻译 → 烧录）

默认模式，端到端执行完整流程：

1. **转写**：Whisper 从视频音频中提取语音和逐词时间戳。
2. **翻译**：先把识别结果合并成完整的句子，再由 DeepSeek 以并发批次翻译，避免半句话单独翻译造成的错误。
3. **生成 SRT**：在标点、停顿和词语边界处把句子切分成长度合适的字幕，写入 `.srt` 文件。
4. **烧录**：FFmpeg 渲染带字幕的视频（支持 NVENC 时自动使用 GPU 加速）。

### 烧录已有字幕

完全跳过转写和翻译。适用于手动修改生成的 `.srt` 文件后重新渲染视频，无需重跑整个流程，渲染通常在 10 秒内完成。

**使用流程：**

1. 先运行 **翻译视频**，生成初始的 `.srt` 文件和视频。
2. 在结果面板展开 **编辑字幕**，直接在网页里修改（见下文）；也可以用任意文本编辑器修改 `.srt` 文件。
3. 点击 **重新烧录**，会用修改后的字幕和当前样式替换刚才的视频。软字幕视频对应的按钮是 **更新视频**。

如果页面已经关闭，或者想使用其他字幕文件，可以切换到 **烧录已有字幕**，填写视频和 SRT 路径，字幕内容会显示在预览下方，修改后点击 **开始处理**。SRT 文件支持 UTF-8、UTF-16 和 GBK 编码。

### 编辑字幕

- 双击单元格修改文字或时间，双语字幕的译文和原文各占一列。时间可以简写，如 `1:02.5`。
- 勾选行首的方框可以删除整行，在表格末尾可以新增一行。
- 改动会立即保存到 SRT 文件（统一保存为 UTF-8）。如果时间有误，会提示是哪一条，改正后才保存。
- 视频生成过程中也可以继续修改，会自动用新内容重新生成。
- **撤销全部修改** 会把文件恢复成打开时的内容；关闭或刷新页面后无法再撤销。

### 停止任务

处理过程中其他设置会锁定，避免误操作中断任务。点击 **停止** 可以提前结束，不会留下不完整的视频，也不会再发送新的翻译请求。

停止或失败后再次处理同一个视频，会直接使用已经完成的转写和翻译，从中断的地方继续。这些中间结果保存在系统临时目录的 `video_translate_tool_cache` 中，30 天后自动清理；任务全部完成后再次运行会重新翻译。

## 输入与输出

视频来源支持两种方式：

- **本地路径**
- **上传文件**

**上传文件** 支持最大 2GB 的视频。处理更大的视频或在本机日常使用时，推荐使用 **本地路径**。

重新处理同一个视频时，内容不同的旧字幕会改名保留（如 `example_zh_backup1.srt`），手动修改过的内容不会丢失；视频文件则会被替换。

输出目录在 **保存到** 中填写，也可以点击 **浏览…** 打开系统的文件夹选择对话框。如果当前环境不支持桌面对话框（如服务器部署），请直接填写路径。

## GPU 加速

### Whisper 转写

转写使用 `faster-whisper`，推理引擎为 CTranslate2，不依赖 PyTorch。启动时检测到支持 CUDA 的 GPU 会以 `float16` 模式运行；在 CPU 上则使用 `int8` 量化，速度仍明显快于原版 `openai-whisper`。

### FFmpeg 视频渲染

烧录前会先用 `h264_nvenc`（NVIDIA 硬件编码器）试编码一帧画面。成功就使用 NVENC 进行 GPU 加速渲染，否则使用 `libx264`（CPU）。

2 分钟视频的典型渲染耗时：

| 编码器 | 耗时 |
|---|---|
| `libx264`（CPU） | 约 36 秒 |
| `h264_nvenc`（GPU） | 约 5 秒 |

## 翻译设置

### Whisper 模型

| 模型 | 速度 | 准确度 |
|---|---|---|
| `tiny` | 最快 | 最低 |
| `base` | 快 | 较低 |
| `small` | 均衡（默认） | 良好 |
| `medium` | 慢 | 较好 |
| `large` | 最慢 | 最好 |

### 翻译并发数

控制同时发送给 DeepSeek API 的翻译批次数量，默认为 `3`。数值越大，长视频的翻译耗时越短，但可能触发 API 限流。

### 每批翻译条数

每次翻译请求包含的句子数量，默认为 `10`。

## 语言支持

字幕目标语言支持：

- 简体中文
- 英语
- 日语
- 韩语

界面同时提供 **视频语言** 选项，默认为 **自动识别**，使用 Whisper 的语言检测功能。

- 手动选择的源语言会作为 Whisper 的识别提示。如果与 Whisper 实际检测结果不一致，后续处理以检测结果为准。
- 双语模式下，第一行保留原文字幕，第二行为所选目标语言的译文。
- 源语言与目标语言相同时，双语输出会自动降级为单语字幕，避免重复显示。
- 源语言与目标语言相同时，会跳过翻译步骤，直接使用 Whisper 转写文本，节省 API 费用。
- 软字幕输出会根据所选目标语言写入字幕语言元数据，并保留原视频的所有音轨；原视频自带的字幕轨不会保留。

## 字幕样式

预览下方支持以下字幕样式设置：

- 样式预设（见下表）
- 字体（Windows 默认微软雅黑，其他系统默认 Noto Sans CJK SC），也可以填写自定义字体名称
- 字号
- 底部边距（按 288 高的字幕画布计算，可调范围 10–240）
- 效果：描边、投影或半透明底框
- 文字颜色，以及描边 / 投影 / 底框的颜色
- 视频方向（自动识别横屏 16:9 / 竖屏 9:16，也可以手动切换）
- 原文字号（仅双语字幕）：默认比译文小一号，也可以设为一样大

| 预设 | 样式 | 适合 |
|---|---|---|
| Netflix | 白字，投影 | 影视剧、纪录片 |
| YouTube | 白字，75% 不透明的深色底框 | 画面杂乱或明暗变化大的视频 |
| TikTok | 粗体白字，细黑描边；竖屏时位置更高，避开平台底部的按钮和文案 | 竖屏短视频 |
| 粗描边 | 白字，粗黑描边 | 综艺、游戏录屏 |
| 经典黄字 | 黄字，黑描边 | 怀旧风格，或画面中白色较多的视频 |

以平台命名的预设参考了各平台字幕的常见默认外观，并非官方样式；字号和位置是按观感选定的。

以上设置作用于硬字幕；软字幕的外观由视频播放器决定。

生成硬字幕视频时，过长的字幕会按画面宽度在词语之间自动换行，SRT 文件本身不会改变。

如果所选字体未安装在系统中，FFmpeg 可能会使用其他字体代替。界面提供了适合多语言字幕的常用字体预设，也支持按需填写自定义字体名称。

## 功能一览

- 单语字幕
- 双语字幕（原文在上，译文在下，原文可以小一号）
- 硬字幕视频输出（可用时通过 NVENC 进行 GPU 加速）
- 软字幕视频输出
- 目标语言支持中文、英语、日语、韩语
- faster-whisper 转写，自动选择 GPU / CPU
- 并发批量翻译，减少 API 等待时间
- 在网页里编辑字幕，直接重新渲染，无需重跑完整流程
- 中文 / English 界面切换

## 已知问题

### Docker 中的 GPU 加速

当前 `Dockerfile` 使用轻量基础镜像 `python:3.11-slim`，不包含 CUDA 运行时，因此容器内的 Whisper 转写和 FFmpeg 编码都会在 CPU 上运行。

如需在 Docker 中启用 GPU 加速，请将基础镜像替换为合适的 `nvidia/cuda` 镜像，在宿主机安装 NVIDIA Container Toolkit，并使用 `--gpus all` 运行容器。

这是面向 NVIDIA GPU 服务器环境的计划改进项。

## 运行测试

```bash
python -m unittest discover -s tests
```

测试不需要 API Key 和 Whisper 模型；没有安装 FFmpeg 时会跳过真实渲染的部分。每次推送代码后，GitHub Actions 会在 Linux 的 Python 3.10 和 3.12 上自动运行全部测试。

## 许可证

本项目基于 [MIT License](LICENSE) 开源。
