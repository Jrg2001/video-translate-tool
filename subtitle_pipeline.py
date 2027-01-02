import collections
import concurrent.futures
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import openai
from faster_whisper import WhisperModel, decode_audio, download_model
from openai import OpenAI

from job_cache import JobCache
from segmentation import merge_into_sentences, smooth_timing, split_sentence
from srt_file import Cue, format_srt, is_bilingual, parse_srt, prepare_for_burning, read_subtitle_text

# DeepSeek retires model names now and then; set DEEPSEEK_MODEL in .env to switch.
DEFAULT_TRANSLATION_MODEL = "deepseek-flash"


# whisper_prompt is an example of punctuated text in the language. Without it, Whisper often
# leaves out all punctuation in Chinese, Japanese and Korean, or writes Traditional Chinese.
LANGUAGE_CONFIG = {
    "zh": {
        "label": "Chinese (Simplified)",
        "translation_prompt": "natural Simplified Chinese",
        "whisper_prompt": "你好！这是一段简体中文的录音，内容包括：新闻、访谈、讲解等。好的，我们开始吧。",
        "subtitle_language_code": "chi",
    },
    "en": {
        "label": "English",
        "translation_prompt": "natural English",
        "whisper_prompt": "Hello. Today, we will write this down carefully, with punctuation.",
        "subtitle_language_code": "eng",
    },
    "ja": {
        "label": "Japanese",
        "translation_prompt": "natural Japanese",
        "whisper_prompt": "こんにちは。今日は、句読点を付けて、正しく書き起こします。",
        "subtitle_language_code": "jpn",
    },
    "ko": {
        "label": "Korean",
        "translation_prompt": "natural Korean",
        "whisper_prompt": "안녕하세요. 오늘은 문장 부호를 넣어, 정확하게 받아쓰겠습니다.",
        "subtitle_language_code": "kor",
    },
}

FONT_PRESETS = [
    ("Noto Sans CJK SC", "Noto Sans CJK SC"),
    ("Noto Sans CJK JP", "Noto Sans CJK JP"),
    ("Noto Sans CJK KR", "Noto Sans CJK KR"),
    ("Microsoft YaHei", "Microsoft YaHei"),
    ("Microsoft JhengHei", "Microsoft JhengHei"),
    ("SimHei", "SimHei"),
    ("Arial", "Arial"),
    ("Segoe UI", "Segoe UI"),
    ("Custom", None),
]

# FFmpeg silently substitutes a missing font. On Windows a missing Noto Sans CJK
# becomes Microsoft JhengHei, which draws Simplified Chinese with Traditional
# Chinese letterforms, so the default must be a font the system ships with.
DEFAULT_FONT_NAME = "Microsoft YaHei" if os.name == "nt" else "Noto Sans CJK SC"

# FFmpeg draws SRT subtitles on a canvas this high and scales it to the picture.
ASS_CANVAS_HEIGHT = 288
# libass scales fonts by their Windows ascent + descent, so the visible em size is
# smaller than FontSize by a ratio that depends on the font.
DEFAULT_EM_RATIO = 0.691  # Noto Sans CJK
CJK_FALLBACK_EM_RATIO = 0.758  # Microsoft YaHei, used when a Latin font lacks CJK glyphs
FONT_EM_RATIOS = {
    "Microsoft YaHei": 0.758, "Microsoft JhengHei": 0.752, "SimHei": 1.0,
    "Arial": 0.895, "Segoe UI": 0.752,
}
LATIN_ONLY_FONTS = {"Arial", "Segoe UI"}
SIDE_MARGIN = 0.03  # kept free left and right of the subtitles, as a share of the width

# The original line of bilingual subtitles, compared with the translation below it.
SMALL_SOURCE_SCALE = 0.75

# How text is separated from the picture; outline_colour colours all three.
SUBTITLE_EFFECTS = ("outline", "shadow", "box")

# Looks modelled on each platform's default captions, not official styles:
# - Netflix: its Timed Text Style Guide asks for white sans-serif text; the
#   player adds a drop shadow.
# - YouTube: the web player's defaults are white on #080808 at 75% opacity.
# - TikTok: bold white text with a thin dark outline. On portrait video it sits
#   above the bottom 660 of 1920 px, which the app covers with its own controls.
# Sizes and margins are in units of the 288-high canvas FFmpeg uses for SRT.
# portrait_margin_v replaces margin_v on portrait video.
STYLE_PRESETS: dict[str, dict] = {
    "Custom": {},
    "Netflix": {
        "font_size": 20, "margin_v": 24, "portrait_margin_v": 80,
        "effect": "shadow", "outline": 2, "bold": False,
        "primary_colour": "&H00FFFFFF", "outline_colour": "&H00000000",
    },
    "YouTube": {
        "font_size": 17, "margin_v": 16, "portrait_margin_v": 80,
        "effect": "box", "outline": 2, "bold": False,
        "primary_colour": "&H00FFFFFF", "outline_colour": "&H00080808",
    },
    "TikTok": {
        "font_size": 20, "margin_v": 30, "portrait_margin_v": 100,
        "effect": "outline", "outline": 1, "bold": True,
        "primary_colour": "&H00FFFFFF", "outline_colour": "&H00000000",
    },
    "Thick Outline": {
        "font_size": 22, "margin_v": 30, "portrait_margin_v": 80,
        "effect": "outline", "outline": 3, "bold": False,
        "primary_colour": "&H00FFFFFF", "outline_colour": "&H00000000",
    },
    "Classic Yellow": {
        "font_size": 20, "margin_v": 25, "portrait_margin_v": 80,
        "effect": "outline", "outline": 2, "bold": False,
        "primary_colour": "&H0000FFFF", "outline_colour": "&H00000000",
    },
}


WHISPER_LANGUAGE_MAP = {
    "zh": "zh",
    "chinese": "zh",
    "en": "en",
    "english": "en",
    "ja": "ja",
    "japanese": "ja",
    "jp": "ja",
    "ko": "ko",
    "korean": "ko",
}


_KEYS_FROM_ENV_FILE: set[str] = set()


def load_env_file(env_path=".env"):
    """Load .env before each job, so a replaced API key works without a restart.

    Variables set outside the file (Docker, the shell) keep priority.
    """
    if not os.path.exists(env_path):
        return

    with open(env_path, "r", encoding="utf-8") as env_file:
        for raw_line in env_file:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue

            key, value = line.split("=", 1)
            key = key.strip()
            if key not in os.environ or key in _KEYS_FROM_ENV_FILE:
                os.environ[key] = value.strip().strip("\"'")
                _KEYS_FROM_ENV_FILE.add(key)


def describe_translation_error(error: BaseException) -> str:
    """Explain the API problems a user can fix; keep the original text of any other."""
    if isinstance(error, openai.AuthenticationError):
        return "DeepSeek rejected the API key. Check DEEPSEEK_API_KEY in the .env file."
    if isinstance(error, openai.APIStatusError) and error.status_code == 402:
        return "The DeepSeek account has no balance left."
    if isinstance(error, openai.RateLimitError):
        return "DeepSeek is limiting requests. Lower Parallel batches or try again later."
    if isinstance(error, openai.APIConnectionError):  # includes timeouts
        return "Could not reach DeepSeek. Check the network and try again."
    return f"DeepSeek request failed: {error}"


def font_em_ratio(font_name: str, text: str) -> float:
    if font_name in LATIN_ONLY_FONTS and not text.isascii():
        return CJK_FALLBACK_EM_RATIO
    return FONT_EM_RATIOS.get(font_name, DEFAULT_EM_RATIO)


def probe_video(path: str | Path, ffprobe: str = "ffprobe") -> tuple[float | None, tuple[int, int] | None]:
    """Return the duration and the (width, height) as seen by the viewer, or None where unknown."""
    try:
        result = subprocess.run(
            [ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, encoding="utf-8", errors="replace", timeout=10,
        )
        info = json.loads(result.stdout or "{}")
        duration = float(info.get("format", {}).get("duration") or 0) or None
        for stream in info.get("streams", []):
            width, height = stream.get("width"), stream.get("height")
            if stream.get("codec_type") != "video" or not width or not height:
                continue
            # Phones store portrait video sideways, with a note to rotate it.
            rotation = next(
                (data["rotation"] for data in stream.get("side_data_list", []) if "rotation" in data),
                stream.get("tags", {}).get("rotate", 0),
            )
            sideways = round(float(rotation)) % 180 == 90
            return duration, (height, width) if sideways else (width, height)
        return duration, None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None, None


def hex_to_ass_colour(hex_color: str, default: str) -> str:
    if not isinstance(hex_color, str):
        return default

    cleaned = hex_color.strip()
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", cleaned):
        return default

    red = cleaned[1:3]
    green = cleaned[3:5]
    blue = cleaned[5:7]
    return f"&H00{blue.upper()}{green.upper()}{red.upper()}"


@dataclass
class SubtitleStyle:
    font_name: str = DEFAULT_FONT_NAME
    font_size: int = 20
    margin_v: int = 30
    outline: int = 2
    primary_colour: str = "&H00FFFFFF"
    outline_colour: str = "&H00000000"
    effect: str = "outline"
    bold: bool = False
    portrait: bool = False
    source_scale: float = SMALL_SOURCE_SCALE  # size of the original line in bilingual subtitles


@dataclass
class SubtitleJobConfig:
    input_video: str
    source_language: str = "auto"
    target_language: str = "zh"
    subtitle_mode: str = "bilingual"
    render_mode: str = "burned"
    output_dir: Optional[str] = None
    batch_size: int = 10
    translation_workers: int = 3
    verbose: bool = False
    ffmpeg_exe: str = "ffmpeg"
    model_size: str = "small"
    external_srt: Optional[str] = None
    output_video: Optional[str] = None  # burn-only jobs: write (or replace) this file
    style: SubtitleStyle = field(default_factory=SubtitleStyle)


@dataclass
class SubtitleJobResult:
    output_video: Optional[str]
    output_srt: Optional[str]
    logs: list[str]
    success: bool
    error: Optional[str] = None


class SubtitlePipeline:
    def __init__(
        self,
        config: SubtitleJobConfig,
        log_hook: Optional[Callable[[str], None]] = None,
        progress_hook: Optional[Callable[[dict], None]] = None,
    ):
        load_env_file()

        self.config = config
        if self.config.source_language not in {"auto", *LANGUAGE_CONFIG.keys()}:
            self.config.source_language = "auto"
        if self.config.target_language not in LANGUAGE_CONFIG:
            self.config.target_language = "zh"
        self.log_hook = log_hook
        self.progress_hook = progress_hook
        self.logs: list[str] = []
        self.requested_source_language = self._normalize_language_code(self.config.source_language)
        self.detected_source_language: Optional[str] = None
        self.effective_source_language: Optional[str] = None
        self.effective_subtitle_mode = (
            "bilingual" if self.config.subtitle_mode == "bilingual" else "single"
        )
        self.media_duration: Optional[float] = None
        self.frame_size: Optional[tuple[int, int]] = None
        self._last_reported_progress: float = -1.0
        self._stop_translation = threading.Event()

        if not config.external_srt:
            # Full pipeline: translation needs a DeepSeek client
            api_key = os.getenv("DEEPSEEK_API_KEY")
            if not api_key:
                raise ValueError("Missing DEEPSEEK_API_KEY. Configure it in the local .env file.")
            self.client = OpenAI(
                api_key=api_key,
                base_url="https://api.deepseek.com/v1",
                timeout=90,
                max_retries=3,
            )
        else:
            # Burn-only mode: transcription and translation are skipped entirely
            self.client = None
        self.whisper_model = None  # loaded when there is something to transcribe
        self.config.style = self._sanitize_style(config.style)
        self.input_path = Path(config.input_video).resolve()
        self.cache = (
            None if config.external_srt
            else JobCache(self.input_path, config.model_size, config.source_language)
        )
        self.output_video: Optional[str] = None
        self.output_srt: Optional[str] = None

    def _log(self, message: str):
        timestamp = time.strftime("%H:%M:%S")
        stamped = f"[{timestamp}] {message}"
        self.logs.append(stamped)
        if self.log_hook:
            self.log_hook(stamped)

    def _load_whisper(self) -> WhisperModel:
        try:
            import ctranslate2
            device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception:
            device = "cpu"
        compute_type = "float16" if device == "cuda" else "int8"
        return WhisperModel(self._find_whisper_model(), device=device, compute_type=compute_type)

    def _find_whisper_model(self) -> str:
        """Return the model's folder, downloading it to WHISPER_MODEL_DIR if that is set."""
        size = self.config.model_size
        folder = os.getenv("WHISPER_MODEL_DIR") or None
        for cache_dir in dict.fromkeys((folder, None)):  # None is Hugging Face's default folder
            try:
                path = download_model(size, local_files_only=True, cache_dir=cache_dir)
            except Exception:  # not downloaded yet
                continue
            if Path(path, "model.bin").exists():
                return path
        self._log(f" -> Downloading the Whisper {size} model" + (f" to {folder}" if folder else ""))
        return download_model(size, cache_dir=folder)

    def _report_progress(self, stage: str, percent: float, detail: str = "", force: bool = False):
        clamped_percent = max(0.0, min(100.0, float(percent)))
        if (
            self.progress_hook
            and (force or clamped_percent >= 100.0 or self._last_reported_progress < 0 or abs(clamped_percent - self._last_reported_progress) >= 0.5)
        ):
            self.progress_hook(
                {
                    "stage": stage,
                    "percent": clamped_percent,
                    "detail": detail,
                }
            )
            self._last_reported_progress = clamped_percent

    def _report_failure(self, error: Exception) -> None:
        # Forced: the percentage has not changed, which would otherwise be skipped.
        self._report_progress("failed", self._last_reported_progress, str(error), force=True)
        self._log(f"Failed: {error}")

    def _build_output_video_path(self) -> str:
        output_dir = self._resolve_output_dir()
        suffix = f"_{self.config.target_language}"
        if self._is_effective_bilingual():
            suffix += "_bilingual"

        if self.config.render_mode == "burned":
            output_name = f"{self.input_path.stem}{suffix}_burn.mp4"
        else:
            output_name = f"{self.input_path.stem}{suffix}.mkv"
        return str(output_dir / output_name)

    def _build_output_srt_path(self) -> str:
        output_dir = self._resolve_output_dir()
        suffix = f"_{self.config.target_language}"
        if self._is_effective_bilingual():
            suffix += "_bilingual"
        output_name = f"{self.input_path.stem}{suffix}.srt"
        return str(output_dir / output_name)

    def _resolve_output_dir(self) -> Path:
        if self.config.output_dir:
            output_dir = Path(self.config.output_dir).expanduser().resolve()
        else:
            output_dir = self.input_path.parent
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir

    def _resolve_ffprobe_path(self) -> str:
        """Prefer the ffprobe that sits next to a custom ffmpeg_exe."""
        ffmpeg_path = Path(self.config.ffmpeg_exe)
        sibling = ffmpeg_path.with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
        return str(sibling) if ffmpeg_path.parent != Path(".") and sibling.exists() else "ffprobe"

    def _sanitize_style(self, style: SubtitleStyle) -> SubtitleStyle:
        font_name = style.font_name.strip() or DEFAULT_FONT_NAME
        font_size = min(max(int(style.font_size), 12), 40)
        margin_v = min(max(int(style.margin_v), 10), 2000)
        outline = min(max(int(style.outline), 0), 6)
        primary_colour = (
            style.primary_colour
            if re.fullmatch(r"&H[0-9A-Fa-f]{8}", style.primary_colour or "")
            else "&H00FFFFFF"
        )
        outline_colour = (
            style.outline_colour
            if re.fullmatch(r"&H[0-9A-Fa-f]{8}", style.outline_colour or "")
            else "&H00000000"
        )
        return SubtitleStyle(
            font_name=font_name,
            font_size=font_size,
            margin_v=margin_v,
            outline=outline,
            primary_colour=primary_colour.upper(),
            outline_colour=outline_colour.upper(),
            effect=style.effect if style.effect in SUBTITLE_EFFECTS else "outline",
            bold=bool(style.bold),
            portrait=bool(style.portrait),
            source_scale=min(max(float(style.source_scale), 0.5), 1.0),
        )

    def _normalize_text(self, text: str) -> str:
        return " ".join(text.strip().split())

    def _get_language_config(self, language_code: str) -> dict:
        return LANGUAGE_CONFIG.get(language_code, LANGUAGE_CONFIG["zh"])

    def _normalize_language_code(self, raw_language: Optional[str]) -> Optional[str]:
        if not raw_language:
            return None
        normalized = raw_language.strip().lower()
        if not normalized:
            return None
        if normalized in LANGUAGE_CONFIG:
            return normalized
        return WHISPER_LANGUAGE_MAP.get(normalized)

    def _resolve_effective_source_language(self) -> Optional[str]:
        if self.requested_source_language and self.config.source_language != "auto":
            requested_label = self._get_language_config(self.requested_source_language)["label"]
            self._log(
                f" -> User-selected source language hint: {requested_label} ({self.requested_source_language})"
            )
            if self.detected_source_language:
                if self.detected_source_language != self.requested_source_language:
                    detected_label = self._get_language_config(self.detected_source_language)["label"]
                    self._log(
                        f" -> Source language mismatch: user selected {requested_label} "
                        f"({self.requested_source_language}), but Whisper detected {detected_label} "
                        f"({self.detected_source_language})."
                    )
                    self._log(
                        f" -> Using detected source language: {detected_label} ({self.detected_source_language})"
                    )
                    return self.detected_source_language

                self._log(
                    f" -> Using source language: {requested_label} ({self.requested_source_language})"
                )
                return self.requested_source_language

            self._log(
                f" -> Whisper did not return a reliable source language. "
                f"Using user-selected source language: {requested_label} ({self.requested_source_language})"
            )
            return self.requested_source_language

        if self.detected_source_language:
            label = self._get_language_config(self.detected_source_language)["label"]
            self._log(f" -> Using detected source language: {label} ({self.detected_source_language})")
            return self.detected_source_language

        self._log(" -> Source language could not be determined reliably.")
        return None

    def _resolve_effective_subtitle_mode(self) -> str:
        if self.config.subtitle_mode != "bilingual":
            return "single"
        if self.effective_source_language and self.effective_source_language == self.config.target_language:
            self._log(
                f" -> Source language matches target language ({self.config.target_language}). "
                "Bilingual output downgraded to single-language subtitles."
            )
            return "single"
        return "bilingual"

    def _is_effective_bilingual(self) -> bool:
        return self.effective_subtitle_mode == "bilingual"

    def _should_skip_translation(self) -> bool:
        return (
            self.effective_source_language is not None
            and self.effective_source_language == self.config.target_language
        )

    def _build_translation_prompt(self) -> str:
        language_profile = self._get_language_config(self.config.target_language)
        return (
            "You are a video subtitle translator. "
            f"Translate the text into {language_profile['translation_prompt']} "
            "and return only the translation."
        )

    def _get_soft_subtitle_language_code(self) -> str:
        language_profile = self._get_language_config(self.config.target_language)
        return language_profile.get("subtitle_language_code", "und")

    def transcribe(self) -> list[dict]:
        self._log("[Step 1/4] Transcribing audio with Whisper...")
        self._report_progress("transcribe", 5, "Loading Whisper and transcribing audio")
        segments, language = self.cache.segments, self.cache.language
        if segments:
            self._log(" -> Using the transcription saved by an earlier run of this video")
        else:
            segments, language = self._run_whisper()
            self.cache.save_transcription(segments, language)

        # Whisper often stops in the middle of a sentence, which translates badly.
        segments = merge_into_sentences(segments, language)

        self.detected_source_language = self._normalize_language_code(language)
        if self.detected_source_language:
            label = self._get_language_config(self.detected_source_language)["label"]
            self._log(f" -> Detected source language: {label} ({self.detected_source_language})")
        else:
            self._log(" -> Source language detection unavailable")

        self.effective_source_language = self._resolve_effective_source_language()
        self.effective_subtitle_mode = self._resolve_effective_subtitle_mode()
        self.output_video = self._build_output_video_path()
        self.output_srt = self._build_output_srt_path()

        if segments:
            self.media_duration = max(seg["end"] for seg in segments) or None
        self._report_progress("transcribe", 25, f"{len(segments)} sentences")
        self._log(f" -> Transcription complete: {len(segments)} sentences")
        return segments

    def _run_whisper(self) -> tuple[list[dict], str]:
        if self.whisper_model is None:
            self.whisper_model = self._load_whisper()
        audio = decode_audio(str(self.input_path))
        if self.config.source_language != "auto":
            language = self.config.source_language
            label = self._get_language_config(language)["label"]
            self._log(f" -> Using user-selected source language for Whisper: {label} ({language})")
        else:
            self._log(" -> Whisper source language mode: auto detect")
            language = self.whisper_model.detect_language(audio)[0]

        # faster-whisper returns a lazy generator + info object (not a dict)
        segments_iter, info = self.whisper_model.transcribe(
            audio,
            language=language,
            word_timestamps=True,
            initial_prompt=LANGUAGE_CONFIG.get(language, {}).get("whisper_prompt"),
        )

        # Materialise the generator and convert objects -> dicts so the rest
        # of the pipeline works without any further changes.
        segments: list[dict] = []
        for seg in segments_iter:
            words = [
                {"word": w.word, "start": w.start, "end": w.end}
                for w in (seg.words or [])
            ]
            segments.append({
                "start": seg.start,
                "end": seg.end,
                "text": seg.text,
                "words": words,
            })
            # Regular updates also let the UI stop a job while it is transcribing.
            if info.duration:
                done = min(seg.end / info.duration, 1.0)
                self._report_progress("transcribe", 5 + 20 * done, f"{len(segments)} segments")

        return segments, info.language

    def _parse_batch_translation(self, content: str) -> list:
        cleaned = content.strip()
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            cleaned = "\n".join(lines).strip()

        parsed = json.loads(cleaned)
        if not isinstance(parsed, list):
            raise ValueError("Batch translation format error: result is not a JSON array.")
        return parsed

    def _ask_model(self, system_prompt: str, text: str) -> str:
        if self._stop_translation.is_set():
            raise RuntimeError("Translation stopped")
        response = self.client.chat.completions.create(
            model=os.getenv("DEEPSEEK_MODEL") or DEFAULT_TRANSLATION_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text},
            ],
            temperature=0.3,
            # On by default; it is slower, costs more and ignores the temperature.
            extra_body={"thinking": {"type": "disabled"}},
        )
        content = (response.choices[0].message.content or "").strip()
        if not content:
            raise ValueError("DeepSeek returned an empty reply.")
        return content

    def _translate_single(self, text: str) -> str:
        return self._ask_model(self._build_translation_prompt(), text.strip())

    def _match_translations(self, content: str, count: int) -> dict[int, str]:
        """Map item numbers (from 1) to translations, leaving out anything ambiguous.

        Matching by position instead would silently attach translations to the wrong
        lines whenever the model reorders, drops or repeats an item.
        """
        matched: dict[int, str] = {}
        repeated: set[int] = set()
        for item in self._parse_batch_translation(content):
            if not isinstance(item, dict):
                continue
            number, translation = str(item.get("id")), item.get("translation")
            if not number.isdecimal() or not 1 <= int(number) <= count:
                continue
            # A lone "." means the model moved this item's words into a neighbour.
            if not isinstance(translation, str) or not re.search(r"\w", translation):
                continue
            if int(number) in matched:
                repeated.add(int(number))
            matched[int(number)] = translation.strip()
        return {number: text for number, text in matched.items() if number not in repeated}

    def _translate_batch(self, batch_segments: list[dict]) -> tuple[list[str], list[str]]:
        """Return the translations and log notes; runs in a worker, which must not touch the UI."""
        texts = [segment["text"].strip() for segment in batch_segments]
        language_profile = self._get_language_config(self.config.target_language)
        system_prompt = (
            "You are a video subtitle translator. "
            f"Translate the text of each item into {language_profile['translation_prompt']}. "
            "Return only a JSON array with one object per item, holding its id and the translation: "
            '[{"id": 1, "translation": "..."}]. '
            "Items are consecutive subtitles and may stop in the middle of a sentence: use the others as context, "
            "but keep the words of each item in its own translation. "
            "Viewers have little time to read, so prefer short, natural wording without leaving out information. "
            "Do not omit, merge or split items. Do not return Markdown, code fences, or explanations."
        )
        payload = json.dumps(
            [{"id": number, "text": text} for number, text in enumerate(texts, start=1)], ensure_ascii=False,
        )
        notes = []
        try:
            matched = self._match_translations(self._ask_model(system_prompt, payload), len(texts))
        except (ValueError, openai.BadRequestError) as exc:
            notes.append(f"unusable reply ({exc})")
            matched = {}

        missing = [number for number in range(1, len(texts) + 1) if number not in matched]
        if missing:
            notes.append(f"{len(missing)} item(s) translated one by one")
        for number in missing:
            text = texts[number - 1]
            matched[number] = self._translate_single(text) if text else ""
        return [matched[number] for number in range(1, len(texts) + 1)], notes

    def translate(self, segments: list[dict]) -> list[dict]:
        language_label = self._get_language_config(self.config.target_language)["label"]
        self._log(f"[Step 2/4] Translating subtitles in batches to {language_label}...")
        self._report_progress("translate", 25, f"Target language: {language_label}")

        if self._should_skip_translation():
            self._log(
                f" -> Source language matches target language ({self.config.target_language}). "
                "Skipping translation and using Whisper transcript directly."
            )
            self._report_progress("translate", 55, "Translation skipped")
            return [
                {
                    "start": segment["start"],
                    "end": segment["end"],
                    "source_text": self._normalize_text(segment["text"]),
                    "translated_text": self._normalize_text(segment["text"]),
                    "words": segment.get("words", []),
                }
                for segment in segments
            ]

        total_segments = len(segments)
        if total_segments == 0:
            self._log(" -> No speech segments returned by Whisper. Skipping translation.")
            self._report_progress("translate", 55, "No segments")
            return []

        target = self.config.target_language
        translations = {
            index: text for index, text in self.cache.translations(target).items() if index < total_segments
        }
        if translations:
            self._log(f" -> Continuing: {len(translations)} of {total_segments} sentences were already translated")
        pending = [index for index in range(total_segments) if index not in translations]
        size = self.config.batch_size
        batches = [pending[start:start + size] for start in range(0, len(pending), size)]
        if batches:
            self._translate_pending(segments, batches, translations)

        self._report_progress("translate", 55, "Translation complete")
        return [
            {
                "start": segment["start"],
                "end": segment["end"],
                "source_text": self._normalize_text(segment["text"]),
                "translated_text": self._normalize_text(translations[index]),
                "words": segment.get("words", []),
            }
            for index, segment in enumerate(segments)
        ]

    def _translate_pending(
        self, segments: list[dict], batches: list[list[int]], translations: dict[int, str],
    ) -> None:
        """Translate batches of segment indexes concurrently, saving each one as it arrives."""
        workers = min(self.config.translation_workers, len(batches))
        self._log(f" -> {len(batches)} batch(es), {workers} concurrent worker(s)")

        def report(force: bool = False) -> None:
            percent = 25 + 30 * len(translations) / len(segments)
            self._report_progress("translate", percent, f"Batch {finished_batches}/{len(batches)}", force)

        finished_batches = 0
        error: Optional[BaseException] = None
        self._stop_translation.clear()
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=workers)
        futures = {
            executor.submit(self._translate_batch, [segments[index] for index in batch]): batch
            for batch in batches
        }
        try:
            waiting = set(futures)
            while waiting:
                finished, waiting = concurrent.futures.wait(
                    waiting, timeout=0.5, return_when=concurrent.futures.FIRST_COMPLETED,
                )
                for future in finished:
                    if future.exception():
                        # Send nothing more, but keep what the requests under way return.
                        error = error or future.exception()
                        self._stop_translation.set()
                        waiting = {other for other in waiting if not other.cancel()}
                        continue
                    batch = futures[future]
                    texts, notes = future.result()
                    translations.update(zip(batch, texts))
                    self.cache.save_translations(self.config.target_language, translations)
                    finished_batches += 1
                    self._log(
                        f" -> Batch {finished_batches}/{len(batches)} complete,"
                        f" {len(translations)}/{len(segments)} segments translated"
                    )
                    for note in notes:
                        self._log(f"    {note}")
                    if self.config.verbose:
                        for index, text in zip(batch, texts):
                            self._log(f'    {segments[index]["text"]} >>> {text}')
                report(force=True)  # also gives the UI a chance to stop the job while requests run
        finally:
            self._stop_translation.set()
            executor.shutdown(wait=False, cancel_futures=True)
            # Replies that arrived just as the job was stopped are paid for, so keep them too.
            for future, batch in futures.items():
                if future.done() and not future.cancelled() and not future.exception():
                    translations.update(zip(batch, future.result()[0]))
            self.cache.save_translations(self.config.target_language, translations)
        if error:
            raise RuntimeError(describe_translation_error(error)) from error

    def build_subtitle_chunks(self, sentences: list[dict]) -> list[Cue]:
        """Divide translated sentences into timed subtitles."""
        language = self.config.target_language
        chunks: list[dict] = []
        for sentence in sentences:
            chunks.extend(split_sentence(
                sentence, sentence["translated_text"], language, same_text=self._should_skip_translation(),
            ))
        bilingual = self._is_effective_bilingual()
        return [
            Cue(chunk["start"], chunk["end"],
                f'{chunk["source_text"]}\n{chunk["text"]}' if bilingual else chunk["text"])
            for chunk in smooth_timing(chunks)
        ]

    def write_srt(self, cues: list[Cue]) -> str:
        self._log("[Step 3/4] Writing subtitle file...")
        self._report_progress("write_srt", 55, "Writing subtitle file")
        content = format_srt(cues)
        self._keep_previous_srt(content)
        Path(self.output_srt).write_text(content, encoding="utf-8")

        self._log(f" -> Subtitle file written: {self.output_srt}")
        self._report_progress("write_srt", 60, "Subtitle file ready")
        return self.output_srt

    def _keep_previous_srt(self, new_content: str) -> None:
        """Rename an existing, different SRT file: it may hold corrections made by hand."""
        path = Path(self.output_srt)
        if not path.exists() or path.read_text(encoding="utf-8", errors="replace") == new_content:
            return
        number = 1
        while (backup := path.with_name(f"{path.stem}_backup{number}.srt")).exists():
            number += 1
        path.rename(backup)
        self._log(f" -> Kept the previous subtitle file as {backup.name}")

    def _probe_nvenc_available(self) -> bool:
        """Encode one small picture: FFmpeg lists the encoder even where there is no NVIDIA GPU."""
        try:
            result = subprocess.run(
                [self.config.ffmpeg_exe, "-v", "error", "-f", "lavfi", "-i", "color=s=256x256:d=0.1",
                 "-c:v", "h264_nvenc", "-f", "null", "-"],
                capture_output=True, timeout=15,
            )
            return result.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def _canvas_width(self) -> int:
        """Return the canvas width that matches the shape of the picture.

        FFmpeg assumes a 384x288 (4:3) canvas, which makes outlines uneven: on
        portrait video they come out thin at the sides and thick above and below.
        """
        width, height = self.frame_size or ((9, 16) if self.config.style.portrait else (16, 9))
        return round(ASS_CANVAS_HEIGHT * width / height)

    def _fit_to_picture(self, subtitles: str) -> str:
        """Break long lines between words, before FFmpeg breaks them wherever the picture ends."""
        cues = parse_srt(subtitles)
        if not cues:
            return subtitles
        style = self.config.style
        bilingual = Path(self.output_srt).stem.endswith("_bilingual") or is_bilingual(cues)
        em = style.font_size * font_em_ratio(style.font_name, subtitles)
        usable = self._canvas_width() * (1 - 2 * SIDE_MARGIN)
        # text_width() counts half an em as 1. Wide letters such as W and bold text need some room.
        line_width = 2 * usable / em * (0.85 if style.bold else 0.92)
        return prepare_for_burning(cues, line_width, style.source_scale if bilingual else 1.0, style.font_size)

    def _subtitle_style_string(self) -> str:
        style = self.config.style
        colour = style.outline_colour[4:]  # BBGGRR, without the &HAA alpha prefix
        effect = {
            "outline": f"BorderStyle=1,OutlineColour=&H00{colour},Outline={style.outline},Shadow=0",
            # A hairline keeps the lit edge readable on bright pictures.
            "shadow": f"BorderStyle=1,OutlineColour=&H00{colour},Outline=0.4,BackColour=&H30{colour},Shadow=1.2",
            # One box behind all lines, 75% opaque; here Shadow is the padding.
            "box": f"BorderStyle=4,BackColour=&H40{colour},Outline=0,Shadow=2",
        }[style.effect]
        canvas_width = self._canvas_width()
        side_margin = round(canvas_width * SIDE_MARGIN)
        return (
            f"PlayResX={canvas_width},MarginL={side_margin},MarginR={side_margin},"
            f"FontName={style.font_name},"
            f"FontSize={style.font_size},"
            f"Bold={int(style.bold)},"
            f"PrimaryColour={style.primary_colour},"
            f"{effect},"
            f"MarginV={style.margin_v}"
        )

    def render_video(self) -> str:
        output = Path(self.output_video)
        subtitles = read_subtitle_text(self.output_srt)
        if output.exists():
            try:
                output.open("r+b").close()
            except PermissionError:
                raise RuntimeError(
                    "The existing output video is open in another program. Close it and try again."
                ) from None
        duration, self.frame_size = probe_video(self.input_path, self._resolve_ffprobe_path())
        self.media_duration = self.media_duration or duration
        if self.config.render_mode == "burned":
            subtitles = self._fit_to_picture(subtitles)

        # Finish the file before giving it its real name, so stopping or failing
        # neither leaves half a video behind nor damages an earlier one.
        partial = output.with_name(f"{output.stem}.part{output.suffix}")
        try:
            with tempfile.TemporaryDirectory(prefix="video_translate_", ignore_cleanup_errors=True) as folder:
                Path(folder, "subtitles.srt").write_bytes(subtitles.encode("utf-8"))
                self._run_ffmpeg(self._render_command(partial), folder)
            os.replace(partial, output)
        finally:
            partial.unlink(missing_ok=True)
        self._log(f" -> Video output ready: {self.output_video}")
        self._report_progress("done", 100, "Video output ready")
        return self.output_video

    def _render_command(self, output: Path) -> list[str]:
        """Build the FFmpeg command; it reads subtitles.srt from its working folder.

        A fixed relative name needs no escaping inside the filter, whatever
        characters the user's own file names contain.
        """
        command = [
            self.config.ffmpeg_exe,
            "-loglevel", "warning",
            "-progress", "pipe:2",
            "-nostats",
            "-y",
            "-i", str(self.input_path),
        ]
        step = "2/2" if self.config.external_srt else "4/4"
        if self.config.render_mode == "soft":
            self._log(f"[Step {step}] Muxing soft subtitles into video...")
            return [
                *command,
                "-i", "subtitles.srt",
                # Without -map, FFmpeg may pick a subtitle track of the original video.
                "-map", "0:V:0", "-map", "0:a?", "-map", "1:s:0",
                "-c", "copy",
                "-c:s", "srt",
                "-metadata:s:s:0", f"language={self._get_soft_subtitle_language_code()}",
                "-disposition:s:0", "default",
                str(output),
            ]

        self._log(f"[Step {step}] Burning subtitles into video...")
        if self._probe_nvenc_available():
            self._log(" -> Encoder: h264_nvenc (GPU)")
            encoder_args = [
                "-c:v", "h264_nvenc",
                "-preset", "p4",
                "-rc:v", "vbr",
                "-cq:v", "20",
                "-b:v", "0",
            ]
        else:
            self._log(" -> Encoder: libx264 (CPU, no usable NVIDIA GPU)")
            encoder_args = [
                "-c:v", "libx264",
                "-crf", "18",
                "-preset", "medium",
            ]
        return [
            *command,
            "-vf", f"subtitles=subtitles.srt:force_style='{self._subtitle_style_string()}'",
            *encoder_args,
            "-pix_fmt", "yuv420p",  # NVENC cannot encode 10-bit H.264, and few players show it
            "-c:a", "aac",
            "-q:a", "2",
            str(output),
        ]

    def _run_ffmpeg(self, command: list[str], folder: str) -> None:
        self._report_progress("render", 60, "Starting FFmpeg")
        process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            cwd=folder,
        )
        assert process.stderr is not None
        messages: collections.deque[str] = collections.deque(maxlen=15)
        try:
            for raw_line in process.stderr:
                line = raw_line.strip()
                if not line:
                    continue
                if not re.match(r"\w+=", line):  # progress reports are key=value lines
                    messages.append(line)

                current_seconds = None
                if line.startswith("out_time_us="):
                    try:
                        current_seconds = int(line.split("=", 1)[1]) / 1_000_000
                    except ValueError:
                        current_seconds = None
                elif line.startswith("out_time="):
                    time_value = line.split("=", 1)[1]
                    try:
                        hours, minutes, seconds = time_value.split(":")
                        current_seconds = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
                    except ValueError:
                        current_seconds = None

                if current_seconds is not None and self.media_duration:
                    render_fraction = min(max(current_seconds / self.media_duration, 0.0), 1.0)
                    overall_percent = 60 + 40 * render_fraction
                    self._report_progress("render", overall_percent, f"Rendering video ({overall_percent:.0f}%)")
        except BaseException:  # includes Streamlit's stop/rerun signals
            process.kill()
            process.wait()
            raise

        if process.wait() != 0:
            for message in messages:
                self._log(f"FFmpeg: {message}")
            raise RuntimeError("FFmpeg could not render the video.")

    def _run_burn_only(self) -> SubtitleJobResult:
        """Fast path: skip transcription and translation, burn a user-supplied SRT directly."""
        try:
            self._report_progress("start", 0, "Preparing burn-only job")

            srt_path = Path(self.config.external_srt).resolve()
            if not srt_path.exists():
                raise FileNotFoundError(f"SRT file not found: {srt_path}")

            self.output_srt = str(srt_path)

            output_video = (
                Path(self.config.output_video) if self.config.output_video
                else self._resolve_output_dir() / f"{self.input_path.stem}_burn.mp4"
            )
            self.output_video = str(output_video.resolve())

            self._log("[Step 1/2] Using existing subtitle file...")
            self._log(f" -> SRT: {self.output_srt}")
            self._report_progress("write_srt", 50, "Using existing SRT")

            self.render_video()

            self._log("Done: burn-only job completed successfully.")
            return SubtitleJobResult(
                output_video=self.output_video,
                output_srt=self.output_srt,
                logs=self.logs,
                success=True,
            )
        except Exception as exc:
            self._report_failure(exc)
            return SubtitleJobResult(
                output_video=None,
                output_srt=None,
                logs=self.logs,
                success=False,
                error=str(exc),
            )

    def run(self) -> SubtitleJobResult:
        if self.config.external_srt:
            return self._run_burn_only()
        written_srt = None  # not simply "the file exists": that may be from an earlier job
        try:
            self._report_progress("start", 0, "Preparing job")
            segments = self.transcribe()
            if not segments:
                raise ValueError("No speech was found in the video, so there is nothing to subtitle.")
            translated_segments = self.translate(segments)
            subtitle_chunks = self.build_subtitle_chunks(translated_segments)
            written_srt = self.write_srt(subtitle_chunks)
            self.render_video()
            self.cache.clear_translations(self.config.target_language)
            self._log("Done: all steps completed successfully.")
            return SubtitleJobResult(
                output_video=self.output_video,
                output_srt=self.output_srt,
                logs=self.logs,
                success=True,
            )
        except Exception as exc:
            self._report_failure(exc)
            return SubtitleJobResult(
                output_video=None,
                output_srt=written_srt,
                logs=self.logs,
                success=False,
                error=str(exc),
            )


def run_subtitle_job(
    config: SubtitleJobConfig,
    log_hook: Optional[Callable[[str], None]] = None,
    progress_hook: Optional[Callable[[dict], None]] = None,
) -> SubtitleJobResult:
    pipeline = SubtitlePipeline(config, log_hook=log_hook, progress_hook=progress_hook)
    return pipeline.run()
