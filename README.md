# 视频字幕翻译工具

[![tests](https://github.com/Jrg2001/video-translate-tool/actions/workflows/tests.yml/badge.svg)](https://github.com/Jrg2001/video-translate-tool/actions/workflows/tests.yml)

给外语视频配上翻译好的字幕：选一个视频，自动完成 **语音识别 → 翻译 → 生成字幕 → 合成视频**，全程在网页里操作。

![演示：选择视频和样式，一键处理，在网页里修改字幕并重新生成](docs/images/demo.gif)

<sub>真实运行录制，操作和等待部分有加速。</sub>

- **按完整句子翻译**：先把识别结果拼成完整的句子再翻译，并在标点和词语之间断句、换行。
- **翻得不对可以直接改**：在网页里修改字幕，只重新合成视频，不用重新识别和翻译。
- **所见即所得**：5 种字幕样式，支持横屏、竖屏和双语字幕，预览与生成的视频基本一致。
- **中断后接着做**：停止或失败后再次开始，已经完成的识别和翻译不会重做，也不会重复花钱。
- **视频不上传**：语音识别和视频合成都在运行它的电脑上完成，只有识别出的文字会发送给 DeepSeek 翻译。

支持中文、英语、日语、韩语字幕，界面可以切换中文和英文。

## 快速开始（Windows）

**1. 安装 Python、Git 和 FFmpeg。** 在终端里执行，已经装过的可以跳过，装完后重新打开终端：

```powershell
winget install Python.Python.3.12
winget install Git.Git
winget install Gyan.FFmpeg
```

**2. 下载项目并安装依赖：**

```powershell
git clone https://github.com/Jrg2001/video-translate-tool.git
cd video-translate-tool
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

**3. 填写 DeepSeek 密钥。** 在 [DeepSeek 开放平台](https://platform.deepseek.com/api_keys) 创建 API Key（翻译按用量收费），然后复制一份配置文件，把密钥填进去：

```powershell
copy .env.example .env
notepad .env
```

**4. 双击 `start.cmd`。** 浏览器会自动打开，没有打开就访问 `http://localhost:8501`。使用期间不要关闭命令窗口，关闭窗口就是停止服务。

第一次处理视频时会从 Hugging Face 下载语音识别模型，默认的 `small` 约 480 MB。Linux 和 Docker 的安装方法见 [部署到服务器](#部署到服务器)。

## 使用说明

![主界面：左侧是预览和进度，右侧是任务设置](docs/images/ui-overview-zh.png)

<details>
<summary>英文界面</summary>

点击右上角的 **中文 / English** 切换，已填写的设置和任务结果会保留。

![英文界面](docs/images/ui-overview-en.png)

</details>

### 翻译视频

1. 填写视频的本地路径，或者上传文件（最大 2 GB，较大的视频建议直接填写路径）。
2. 选择 **翻译成** 哪种语言，以及单语或双语、硬字幕或软字幕。硬字幕画在画面里，任何播放器都能显示；软字幕是独立轨道，可以在播放器里开关。
3. 在预览下方选择字幕样式，点击 **开始处理**。

完成后可以直接下载视频和字幕文件。处理过程中其他设置会锁定，可以随时 **停止**，不会留下不完整的视频。

### 修改字幕

展开 **编辑字幕**，双击单元格修改文字或时间，改动会立即保存到 SRT 文件。改完点击 **重新烧录**，就会用新字幕和当前样式替换刚才的视频。

![处理完成：下载文件，或者修改字幕后重新烧录](docs/images/ui-done-zh.png)

如果页面已经关闭，或者想用别处的字幕文件，可以切换到 **烧录已有字幕**，填写视频和 SRT 的路径。

<details>
<summary>编辑和文件保存的细节</summary>

- 双语字幕的译文和原文各占一列。时间可以简写，例如 `1:02.5`。
- 勾选行首的方框可以删除整行，在表格末尾可以新增一行。
- 时间有误时会提示是哪一条，改正后才保存。
- 视频生成过程中也可以修改，会自动用新内容重新生成。
- **撤销全部修改** 会把文件恢复成打开时的内容，刷新或关闭页面后无法再撤销。
- 软字幕视频对应的按钮是 **更新视频**。
- SRT 文件支持 UTF-8、UTF-16 和 GBK 编码，修改后统一保存为 UTF-8。
- 重新处理同一个视频时，内容不同的旧字幕会改名保留（如 `example_zh_backup1.srt`），视频文件会被替换。
- 识别和翻译的中间结果保存在系统临时目录的 `video_translate_tool_cache` 中，30 天后自动清理。任务全部完成后再次处理同一个视频，会重新翻译，但不用重新识别。

</details>

### 选择字幕样式

| 预设 | 样式 | 适合 |
|---|---|---|
| Netflix | 白字，投影 | 影视剧、纪录片 |
| YouTube | 白字，75% 不透明的深色底框 | 画面杂乱或明暗变化大的视频 |
| TikTok | 粗体白字，细黑描边；竖屏时位置更高，避开平台底部的按钮和文案 | 竖屏短视频 |
| 粗描边 | 白字，粗黑描边 | 综艺、游戏录屏 |
| 经典黄字 | 黄字，黑描边 | 怀旧风格，或画面中白色较多的视频 |

以平台命名的预设参考了各平台字幕的常见外观，并非官方样式。字体、字号、颜色和位置都可以继续调整。

<details>
<summary>全部设置说明</summary>

**字幕样式**（只作用于硬字幕，软字幕的外观由播放器决定）

- 字体：Windows 默认微软雅黑，其他系统默认 Noto Sans CJK SC，也可以填写其他字体名称。系统没有安装所选字体时，FFmpeg 会换用别的字体。
- 效果：描边、投影或半透明底框，颜色可以单独设置。
- 底部边距：按 288 高的字幕画布计算，范围 10–240。
- 视频方向：自动识别横屏和竖屏，也可以手动切换。
- 原文字号：只用于双语字幕，默认比译文小一号，也可以设为一样大。
- 过长的字幕会按画面宽度自动换行，SRT 文件本身不会改变。

**语言**

- **翻译成** 默认与界面语言一致，手动选择后不再随界面改变。
- **视频语言** 默认自动识别。手动选择后会直接按所选语言识别，不再检测，所以请确认没有选错。
- 视频语言与目标语言相同时会跳过翻译，双语字幕也会自动变成单语。
- 双语字幕的原文在上，译文在下。

**输出**

- 在 **保存到** 中填写输出目录，或者点击 **浏览…** 选择。服务器上无法打开选择窗口，请直接填写路径。
- 软字幕视频会保留原视频的所有音轨，但不保留原来自带的字幕轨。

**高级设置**（[查看截图](docs/images/ui-full-zh.png)）

- Whisper 模型：从 `tiny`、`base`、`small`（默认）、`medium` 到 `large`，越大识别越准，速度越慢。
- 每批翻译条数：每次请求包含的句子数，默认 10。
- 翻译并发数：同时发送的请求数，默认 3。调高可以加快翻译，但可能触发 DeepSeek 限流。

**`.env` 中的可选项**

- `DEEPSEEK_MODEL`：翻译使用的模型，默认 `deepseek-flash`。
- `WHISPER_MODEL_DIR`：语音识别模型的保存位置，例如 `D:\WhisperModels`。默认在用户目录的 `.cache/huggingface` 中，已经下载过的模型会继续使用。

</details>

### 命令行

不需要网页时，可以直接用命令处理，结果默认保存在项目的 `outputs/` 中：

```powershell
.venv\Scripts\python transfer_video_burn.py path/to/video.mp4 --target-language en --subtitle-mode bilingual
```

加上 `--help` 可以查看全部参数。

## 处理速度

一段 2 分 14 秒的 720p 英文视频，使用 `small` 模型，生成中英双语硬字幕，实测耗时：

| 步骤 | 显卡（RTX 2060） | CPU（i7-10875H） |
|---|---|---|
| 语音识别（含加载模型） | 7 秒 | 36 秒 |
| 翻译 | 3 秒 | 2 秒 |
| 合成视频 | 6 秒 | 20 秒 |
| **总计** | **约 16 秒** | **约 58 秒** |

有可用的 NVIDIA 显卡时会自动使用，否则自动改用 CPU。翻译在 DeepSeek 的服务器上进行，耗时取决于网络，与显卡无关。

## 设计与取舍

**断句为什么重做。** Whisper 每隔几秒就切一段，经常切在半句话中间。最初的版本逐段翻译，结果是译文不通顺，字幕也断在奇怪的地方。现在的做法是：

1. 用逐词时间戳把识别结果拼回完整的句子，再交给 DeepSeek 翻译。特别长的句子会先在合适的位置分开。
2. 译文按标点、停顿和词语边界切成长度合适的字幕，用动态规划在各种切法里选出整体最好的一种。

**怎么确认真的变好了。** 只看一两个视频容易误判，所以找了 8 段中、英、日、韩的真实视频（共约 18 分钟，包括新闻、访谈、说明会和科普片），搭配不同的目标语言组成 13 组，新旧两版都统计一遍：

| 指标 | 旧版（533 条字幕） | 新版（513 条字幕） |
|---|---|---|
| 在标点处结束 | 23% | 67% |
| 断在 “的”“the” 这类词后面（只统计中英文） | 39 条 | 14 条 |
| 一闪而过，不到 1 秒 | 39 条 | 3 条 |
| 太长，超出建议宽度 10% 以上 | 59 条 | 27 条 |
| 太快，每秒超过 11 个汉字或 22 个字母 | 56 条 | 42 条 |

最后一项改善有限：说话快的视频，译文也会跟着变密。目前只要求 DeepSeek 用简短的说法，不允许为了缩短而漏掉内容。

**其他取舍：**

- **改字幕不重跑全流程。** 重新识别要等，重新翻译要花钱，所以字幕单独保存成 SRT 文件，修改后只重新合成视频。
- **显卡先试再用。** 有些电脑装了显卡却用不了硬件编码，所以合成前先试编码一帧画面，不成功就改用 CPU。

## 项目结构与测试

| 文件 | 作用 |
|---|---|
| `app.py`、`ui_i18n.py`、`assets/` | 网页界面、中英文文案和样式（Streamlit） |
| `subtitle_pipeline.py` | 主流程：识别（faster-whisper）、翻译（DeepSeek）、合成（FFmpeg） |
| `segmentation.py` | 拼句子、断句和换行 |
| `srt_file.py`、`subtitle_table.py` | 读写 SRT 文件、网页里的字幕表格 |
| `job_cache.py` | 保存中间结果，用于中断后继续 |
| `tests/` | 自动测试 |

运行测试不需要密钥和语音识别模型，没有安装 FFmpeg 时会跳过合成视频的部分：

```powershell
.venv\Scripts\python -m unittest discover -s tests
```

每次推送代码后，GitHub Actions 会在 Linux 的 Python 3.10 和 3.12 上自动运行全部测试，再打包 Docker 镜像，检查镜像能合成视频、能打开网页。`main` 分支全部通过后，会自动发布 [新的镜像](https://github.com/Jrg2001/video-translate-tool/pkgs/container/video-translate-tool)。

## 部署到服务器

> [!WARNING]
> 这个工具没有登录功能。能打开网页的人，都可以消耗你的 DeepSeek 余额，也可以通过填写路径读取服务器上的视频、修改字幕文件。请只在可信的内网中使用，不要直接开放到公网。

**Docker**（只使用 CPU，不支持显卡加速）：

```bash
mkdir video-translate-tool && cd video-translate-tool
curl -O https://raw.githubusercontent.com/Jrg2001/video-translate-tool/main/docker-compose.yml
echo "DEEPSEEK_API_KEY=你的密钥" > .env
docker compose pull && docker compose up -d
```

镜像已经打包好，不需要下载源码，也不用安装 Python 和 FFmpeg。启动后访问 `http://<服务器IP>:8501`。结果保存在 `./outputs/`，语音识别模型保存在 Docker 卷中，重启后不用重新下载。

- **选择视频**：请用 **上传文件**。程序在容器里运行，看不到服务器上的其他文件夹。较大的视频可以先放进 `./outputs/`，再填写路径 `/root/video_translate_outputs/文件名.mp4`。
- **更新版本或修改 `.env`**：再执行一次最后那行命令。
- **查看状态**：`docker compose ps` 显示 `healthy` 表示启动成功，出错时用 `docker compose logs` 查看原因。

<details>
<summary>不使用 Docker，直接在 Linux 上运行</summary>

以 Ubuntu / Debian 为例，需要 Python 3.10 或更新版本：

```bash
sudo apt install -y git python3-venv ffmpeg fonts-noto-cjk
git clone https://github.com/Jrg2001/video-translate-tool.git
cd video-translate-tool
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env   # 填写 DEEPSEEK_API_KEY
.venv/bin/streamlit run app.py --server.address 127.0.0.1
```

这样只有本机能访问。要让内网的其他电脑访问，把 `127.0.0.1` 改成 `0.0.0.0`。

需要开机自动运行时，把 `video-translate.service` 复制到 `/etc/systemd/system/`，按实际情况修改其中的用户名和项目路径，然后执行：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now video-translate
```

</details>

## 常见问题

- **提示找不到 FFmpeg**：安装后要重新打开终端和 `start.cmd`。仍然找不到时，检查 FFmpeg 的 `bin` 目录是否在系统的 `PATH` 中。
- **提示缺少 `cublas64_12.dll` 之类的文件**：显卡识别需要 CUDA 12 的运行库。不想安装的话，在 `.env` 中加一行 `CUDA_VISIBLE_DEVICES=-1`，重新启动后改用 CPU。
- **识别结果不准**：在 **高级设置** 中换用更大的 Whisper 模型，并检查 **视频语言** 是否选对。
- **更换密钥**：修改 `.env` 后不用重启，下一次任务会自动使用新密钥。
- **更新项目**：执行 `git pull`，然后重新安装一次依赖。

## 许可证

本项目基于 [MIT License](LICENSE) 开源。
