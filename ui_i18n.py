"""Interface translations, independent of subtitle source/target languages."""

import re


ZH_CN = {
    "Video Translate Tool": "视频字幕翻译工具",
    "Local video translation with single or bilingual subtitle output.": "本地视频转写与翻译，支持单语和双语字幕输出。",
    # Job settings
    "Job mode": "任务模式",
    "Translate video": "翻译视频",
    "Burn existing SRT": "烧录已有字幕",
    "Input source": "视频来源",
    "Local path": "本地路径",
    "Upload": "上传文件",
    "Video": "视频",
    "SRT subtitle file": "SRT 字幕文件",
    "Edit the subtitles in any text editor first, then render here.": "可以先用文本编辑器改好字幕，再回来生成视频。",
    "Spoken language": "视频语言",
    "Translate to": "翻译成",
    "Auto detect": "自动识别",
    "Chinese (Simplified)": "简体中文",
    "English": "英语",
    "Japanese": "日语",
    "Korean": "韩语",
    "Same language on both sides: translation is skipped and the output is single-language.": "两种语言相同，将跳过翻译，直接输出单语字幕。",
    "Subtitles": "字幕",
    "Single": "单语",
    "Bilingual": "双语",
    "Output": "输出",
    "Burned": "硬字幕",
    "Soft": "软字幕",
    "Drawn into the picture, so every player shows them.": "字幕直接画进画面，任何播放器都能显示。",
    "A separate track viewers can switch on or off.": "字幕是独立轨道，可以在播放器里开关。",
    "Save to": "保存到",
    "Browse…": "浏览…",
    "The folder picker is unavailable here. Type the path instead.": "当前环境无法打开文件夹选择窗口，请直接填写路径。",
    "Advanced": "高级设置",
    "Whisper model": "Whisper 模型",
    "Larger models are more accurate and slower.": "模型越大识别越准，速度越慢。",
    "Batch size": "每批翻译条数",
    "Parallel batches": "翻译并发数",
    "Batches sent to the API at the same time. Higher is faster but may hit rate limits.": "同时发送的翻译批次数。调高可以加快翻译，但可能触发接口限流。",
    "Show verbose logs": "显示详细日志",
    "Start": "开始处理",
    "Processing…": "处理中…",
    "Stop": "停止",
    # Subtitle style
    "Subtitle style": "字幕样式",
    "Players control how soft subtitles look, so these settings have no effect.": "软字幕的外观由播放器决定，这里的设置不会生效。",
    "Detected a portrait video": "已识别为竖屏视频",
    "Detected a landscape video": "已识别为横屏视频",
    "Video orientation": "视频方向",
    "Landscape 16:9": "横屏 16:9",
    "Portrait 9:16": "竖屏 9:16",
    "Style preset": "样式预设",
    "Custom": "自定义",
    "Thick Outline": "粗描边",
    "Classic Yellow": "经典黄字",
    "Font": "字体",
    "Choose a font installed on this computer. FFmpeg substitutes another font when it is missing.": "请选择本机已安装的字体。缺少该字体时，FFmpeg 会换用其他字体。",
    "Custom font name": "自定义字体名称",
    "Size": "字号",
    "Bottom margin": "底部边距",
    "Text": "文字",
    "Effect": "效果",
    "Outline": "描边",
    "Shadow": "投影",
    "Box": "底框",
    # Progress
    "Not started": "尚未开始",
    "Choose a video, then press Start": "选好视频后点击“开始处理”",
    "Preparing job": "正在准备任务",
    "Transcribe": "转写语音",
    "Translate": "翻译字幕",
    "SRT": "SRT",
    "Render video": "生成视频",
    "Completed": "已完成",
    "Stopped": "已停止",
    "Took {minutes} min {seconds} s": "用时 {minutes} 分 {seconds} 秒",
    "Took {seconds} s": "用时 {seconds} 秒",
    "Could not start": "未能开始",
    "Transcription failed": "转写语音时失败",
    "Translation failed": "翻译字幕时失败",
    "Writing the subtitle file failed": "生成字幕文件时失败",
    "Reading the subtitle file failed": "读取字幕文件时失败",
    "Rendering failed": "生成视频时失败",
    # Results
    "Output files": "输出文件",
    "Download video": "下载视频",
    "Download subtitles": "下载字幕",
    "{label} file not found: {path}": "找不到{label}文件：{path}",
    "Log": "运行日志",
    "Job failed": "任务失败",
    "FFmpeg could not render the video.": "FFmpeg 没有成功生成视频。",
    "The subtitle file was saved. Check the log, then continue from Burn existing SRT without translating again.": "字幕文件已经生成。查看日志里的原因，处理后可以到“烧录已有字幕”里继续，不用重新翻译。",
    "Finished work is saved. Start again to continue from here.": "已完成的部分已经保存，再次点击“开始处理”会接着做，不用从头来。",
    "Changed the style or edited the SRT file? This replaces {name} without transcribing or translating again.": "改了样式或 SRT 字幕？点这里会替换 {name}，不用重新转写和翻译。",
    "Burn again": "重新烧录",
    # Validation
    "Upload a video first.": "请先上传视频。",
    "Unsupported video format: {suffix}": "不支持的视频格式：{suffix}",
    "unknown": "未知",
    "Enter a local video path first.": "请先填写本地视频路径。",
    "Invalid local video path: {error}": "本地视频路径无效：{error}",
    "Local video file not found: {path}": "找不到本地视频文件：{path}",
    "Local video path is not a file: {path}": "本地视频路径不是文件：{path}",
    "Enter an output directory first.": "请先填写输出目录。",
    "Invalid output directory: {error}": "输出目录无效：{error}",
    "Enter the path to your SRT file.": "请填写 SRT 字幕文件路径。",
    "SRT file not found: {path}": "找不到 SRT 字幕文件：{path}",
    # Details reported by subtitle_pipeline
    "Loading Whisper and transcribing audio": "正在加载 Whisper 并转写语音",
    "Translation skipped": "已跳过翻译",
    "No segments": "未检测到语音片段",
    "Translation complete": "翻译完成",
    "Writing subtitle file": "正在生成字幕文件",
    "Subtitle file ready": "字幕文件已生成",
    "Starting FFmpeg": "正在启动 FFmpeg",
    "Video output ready": "视频已生成",
    "Preparing burn-only job": "正在准备已有字幕烧录任务",
    "Using existing SRT": "正在使用已有 SRT 字幕",
    "No speech was found in the video, so there is nothing to subtitle.": "视频里没有识别到语音，无法生成字幕。",
    "The SRT file contains no subtitles.": "这个 SRT 文件里没有字幕内容。",
    "The SRT file's text encoding is not supported. Save it as UTF-8 and try again.": "无法识别这个 SRT 文件的文字编码，请另存为 UTF-8 后重试。",
    "The existing output video is open in another program. Close it and try again.": "原来的输出视频正被其他程序打开，请关闭后重试。",
    "DeepSeek rejected the API key. Check DEEPSEEK_API_KEY in the .env file.": "DeepSeek 不接受当前的 API Key，请检查 .env 文件里的 DEEPSEEK_API_KEY。",
    "The DeepSeek account has no balance left.": "DeepSeek 账户余额不足。",
    "DeepSeek is limiting requests. Lower Parallel batches or try again later.": "DeepSeek 正在限流，请调低“翻译并发数”或稍后重试。",
    "Could not reach DeepSeek. Check the network and try again.": "连接不上 DeepSeek，请检查网络后重试。",
    "Missing DEEPSEEK_API_KEY. Configure it in the local .env file.": "缺少 DEEPSEEK_API_KEY，请在本地 .env 文件中配置。",
}


def translate(message: str, language: str = "zh", **values) -> str:
    """Translate owned UI text; preserve file names and user-supplied values."""
    text = ZH_CN.get(message, message) if language == "zh" else message
    return text.format(**values) if values else text


def translate_detail(message: str, language: str = "zh") -> str:
    """Translate stored progress details at display time, keeping diagnostics intact."""
    if language != "zh":
        return message
    if message in ZH_CN:
        return ZH_CN[message]
    patterns = (
        (r"(\d+) segments", lambda m: f"已识别 {m[1]} 个片段"),
        (r"Batch (\d+)/(\d+)", lambda m: f"翻译批次 {m[1]}/{m[2]}"),
        (r"Target language: (.+)", lambda m: f"目标语言：{translate(m[1], language)}"),
        (r"Rendering video \((\d+)%\)", lambda m: f"正在生成视频（{m[1]}%）"),
        (r"DeepSeek request failed: (.+)", lambda m: f"DeepSeek 请求失败：{m[1]}"),
        (r"SRT file not found: (.+)", lambda m: f"找不到 SRT 字幕文件：{m[1]}"),
    )
    for pattern, render in patterns:
        match = re.fullmatch(pattern, message)
        if match:
            return render(match)
    return message
