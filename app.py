import base64
import html
import math
import os
import re
import tempfile
import time
from pathlib import Path

import streamlit as st

from segmentation import guess_language
from srt_file import format_srt, is_bilingual, parse_srt, read_subtitle_text
from subtitle_pipeline import (
    ASS_CANVAS_HEIGHT, DEFAULT_FONT_NAME, FONT_PRESETS, LANGUAGE_CONFIG, SMALL_SOURCE_SCALE, STYLE_PRESETS,
    SubtitleJobConfig, SubtitleStyle, font_em_ratio, hex_to_ass_colour, probe_video, run_subtitle_job,
)
from subtitle_table import apply_changes, cues_from_rows, rows_from_cues
from ui_i18n import translate, translate_detail

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
SUPPORTED_VIDEO_EXTENSIONS = (".mp4", ".mkv", ".mov", ".avi", ".webm")

DEFAULT_STATE = {
    "ui_language": "zh",
    "job_mode": "full",
    "input_source": "local_path",
    "local_video_path": "",
    "external_srt_path": "",
    "source_language": "auto",
    "target_language": "zh",
    "subtitle_mode": "single",
    "render_mode": "burned",
    "output_dir": str(Path.home() / "video_translate_outputs"),
    "model_size": "small",
    "batch_size": 10,
    "translation_workers": 3,
    "verbose": False,
    "ui_orientation": "landscape",
    "ui_style_preset": "Custom",
    "ui_font_preset": DEFAULT_FONT_NAME,
    "custom_font_name": "",
    "ui_font_size": 20,
    "ui_bottom_margin": 30,
    "ui_effect": "outline",
    "ui_outline_width": 2,
    "ui_bold": False,
    "ui_text_color": "#FFFFFF",
    "ui_outline_color": "#000000",
    "ui_source_size": "smaller",
    "job_logs": [],
    "job_result": None,
    "job_progress": 0.0,
    "job_progress_stage": "",
    "job_progress_detail": "",
    "job_progress_mode": "full",
    "job_elapsed": None,
    "reburn": None,
    "subtitle_table": None,
    "detected_orientation": None,
    "_last_vid_key": "",
    "_target_chosen": False,
}

# Widgets whose option labels are translated via format_func.
TRANSLATED_CHOICE_STATE_KEYS = (
    "job_mode", "input_source", "source_language", "target_language",
    "subtitle_mode", "render_mode", "ui_style_preset", "ui_font_preset",
    "ui_orientation", "ui_effect", "ui_source_size",
)

JOB_MODES = {"full": "Translate video", "burn_only": "Burn existing SRT"}
INPUT_SOURCES = {"local_path": "Local path", "upload": "Upload"}
SUBTITLE_MODES = {"single": "Single", "bilingual": "Bilingual"}
RENDER_MODES = {"burned": "Burned", "soft": "Soft"}
EFFECTS = {"outline": "Outline", "shadow": "Shadow", "box": "Box"}
SOURCE_SIZES = {"smaller": "Smaller", "same": "Same size"}
ORIENTATIONS = {"landscape": "Landscape 16:9", "portrait": "Portrait 9:16"}

# (label, label when this step fails, start %, end %, relative width). The
# percentages are the ranges subtitle_pipeline reports for each step.
TRANSCRIBE = ("Transcribe", "Transcription failed", 0, 25, 25)
TRANSLATE = ("Translate", "Translation failed", 25, 55, 30)
CHAPTERS = {
    "full": (TRANSCRIBE, TRANSLATE,
             ("SRT", "Writing the subtitle file failed", 55, 60, 7),
             ("Render video", "Rendering failed", 60, 100, 40)),
    "burn_only": (("SRT", "Reading the subtitle file failed", 0, 60, 12),
                  ("Render video", "Rendering failed", 60, 100, 88)),
}

MAX_BOTTOM_MARGIN = 240  # larger values push subtitles off the 288-unit canvas
MAX_SRT_BYTES = 10 * 1024 * 1024
SAMPLE_LINES = {
    "zh": "欢迎回到本频道",
    "en": "Welcome back to the channel",
    "ja": "チャンネルへようこそ",
    "ko": "채널에 오신 것을 환영합니다",
}


def t(message: str, **values) -> str:
    return translate(message, st.session_state.ui_language, **values)


def init_state() -> None:
    for key, value in DEFAULT_STATE.items():
        st.session_state.setdefault(key, list(value) if isinstance(value, list) else value)


def resend(*keys: str) -> None:
    """Make Streamlit send these values to the browser, which otherwise shows what it remembers."""
    for key in keys:
        st.session_state[key] = st.session_state[key]


def keep_alive(*keys: str) -> None:
    """Keep settings of widgets hidden in this run; Streamlit drops them otherwise."""
    resend(*keys)
    st.session_state["_hidden_settings"].update(keys)


def resend_hidden_settings() -> None:
    """Call before drawing widgets: one that appears again would start empty in the browser."""
    resend(*st.session_state.get("_hidden_settings", ()))
    st.session_state["_hidden_settings"] = set()


def on_target_language_change() -> None:
    st.session_state["_target_chosen"] = True


def on_interface_language_change() -> None:
    """Resend selected labels; the default target language follows the interface."""
    state = st.session_state
    # Never override the user's own choice, and never end up with the same
    # language on both sides, which would skip the translation.
    if not state["_target_chosen"] and state.source_language != state.ui_language:
        state.target_language = state.ui_language
    # A new format_func updates options, but the browser can retain the old
    # selected label. Writing the same value back makes Streamlit explicitly
    # send its freshly translated label on the next render.
    resend(*TRANSLATED_CHOICE_STATE_KEYS)


# ── Subtitle style state ──────────────────────────────────────────────────

def ass_to_hex(ass_color: str) -> str:
    """Convert ASS colour token (&H00BBGGRR) to CSS hex (#RRGGBB)."""
    if re.fullmatch(r"&H00[0-9A-Fa-f]{6}", ass_color or ""):
        b, g, r = ass_color[4:6], ass_color[6:8], ass_color[8:10]
        return f"#{r}{g}{b}".upper()
    return "#FFFFFF"


def on_style_preset_change() -> None:
    """Push preset values into session_state so all widgets reflect the new style.

    The font is left alone: it depends on the subtitle language, not on the look.
    """
    preset = STYLE_PRESETS.get(st.session_state.ui_style_preset)
    if not preset:
        return
    apply_layout(preset["font_size"], preset["margin_v"], preset["portrait_margin_v"])
    st.session_state.ui_effect = preset["effect"]
    st.session_state.ui_outline_width = preset["outline"]
    st.session_state.ui_bold = preset["bold"]
    st.session_state.ui_text_color = ass_to_hex(preset["primary_colour"])
    st.session_state.ui_outline_color = ass_to_hex(preset["outline_colour"])


def mark_style_custom() -> None:
    """A manual change means the style no longer matches the chosen preset."""
    st.session_state.ui_style_preset = "Custom"


def apply_layout(font_size: int, margin: int, portrait_margin: int) -> None:
    """Set size and margin for the current orientation; portrait frames fit fewer characters."""
    portrait = st.session_state.ui_orientation == "portrait"
    st.session_state.ui_font_size = round(font_size * 0.75) if portrait else font_size
    st.session_state.ui_bottom_margin = portrait_margin if portrait else margin


def on_orientation_change() -> None:
    if st.session_state.ui_style_preset == "Custom":
        apply_layout(DEFAULT_STATE["ui_font_size"], DEFAULT_STATE["ui_bottom_margin"], 80)
    else:
        on_style_preset_change()


def resolved_font_name() -> str:
    label = st.session_state.ui_font_preset
    if label == "Custom":
        return st.session_state.custom_font_name.strip() or DEFAULT_FONT_NAME
    return dict(FONT_PRESETS).get(label) or DEFAULT_FONT_NAME


def detect_video_orientation(local_path: str | None, uploaded_file) -> str | None:
    """Return 'portrait' or 'landscape' using ffprobe, or None if it cannot tell."""
    def probe(path: str) -> str | None:
        _, frame_size = probe_video(path)
        if not frame_size:
            return None
        return "portrait" if frame_size[1] > frame_size[0] else "landscape"

    try:
        if local_path:
            return probe(local_path)
        content = uploaded_file.getbuffer()
        # The first 10 MB usually describe the video; phones often put that part
        # at the end of the file instead, and then all of it is needed.
        for size in (10 * 1024 * 1024, len(content)):
            with tempfile.NamedTemporaryFile(suffix=Path(uploaded_file.name).suffix, delete=False) as tf:
                tf.write(content[:size])
            try:
                orientation = probe(tf.name)
            finally:
                os.unlink(tf.name)
            if orientation or size >= len(content):
                return orientation
    except Exception:
        pass
    return None


def sync_detected_orientation(uploaded_file) -> None:
    """Probe a newly selected video and adapt the style when its orientation differs."""
    state = st.session_state
    video_key = ""
    local_path = None
    if state.input_source == "upload":
        if uploaded_file is not None:
            video_key = f"upload:{uploaded_file.name}:{uploaded_file.size}"
    else:
        local_path = clean_path(state.local_video_path)
        if local_path:
            video_key = f"local:{local_path}"

    if video_key == state["_last_vid_key"]:
        return
    state["_last_vid_key"] = video_key
    state.detected_orientation = detect_video_orientation(local_path, uploaded_file) if video_key else None
    if state.detected_orientation and state.detected_orientation != state.ui_orientation:
        state.ui_orientation = state.detected_orientation
        on_orientation_change()


# ── Input validation and job request ──────────────────────────────────────

def clean_path(value: str) -> str:
    return value.strip().strip('"').strip("'")


def resolve_input_video_path(
    selected_input_source: str,
    uploaded_video,
    local_path_value: str,
) -> tuple[str | None, str | None]:
    if selected_input_source == "upload":
        if uploaded_video is None:
            return None, t("Upload a video first.")

        suffix = Path(uploaded_video.name).suffix.lower()
        if suffix not in SUPPORTED_VIDEO_EXTENSIONS:
            return None, t("Unsupported video format: {suffix}", suffix=suffix or t("unknown"))

        uploads_dir = Path(tempfile.gettempdir()) / "video_translate_tool_uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        input_path = uploads_dir / uploaded_video.name
        input_path.write_bytes(uploaded_video.getbuffer())
        return str(input_path), None

    raw_path = clean_path(local_path_value)
    if not raw_path:
        return None, t("Enter a local video path first.")

    try:
        resolved_path = Path(raw_path).expanduser().resolve()
    except OSError as exc:
        return None, t("Invalid local video path: {error}", error=exc)

    if not resolved_path.exists():
        return None, t("Local video file not found: {path}", path=resolved_path)
    if not resolved_path.is_file():
        return None, t("Local video path is not a file: {path}", path=resolved_path)
    if resolved_path.suffix.lower() not in SUPPORTED_VIDEO_EXTENSIONS:
        return None, t("Unsupported video format: {suffix}", suffix=resolved_path.suffix or t("unknown"))

    return str(resolved_path), None


def resolve_output_directory(raw_value: str) -> tuple[str | None, str | None]:
    raw_path = raw_value.strip()
    if not raw_path:
        return None, t("Enter an output directory first.")
    try:
        return str(Path(raw_path).expanduser().resolve()), None
    except OSError as exc:
        return None, t("Invalid output directory: {error}", error=exc)


def request_job() -> None:
    """Validate the form, then queue the job for the script run that follows."""
    state = st.session_state
    errors = {}
    input_video, errors["video"] = resolve_input_video_path(
        state.input_source, state.get("uploaded_video"), state.local_video_path,
    )
    output_dir, errors["output"] = resolve_output_directory(state.output_dir)
    external_srt = None
    if state.job_mode == "burn_only":
        external_srt = clean_path(state.external_srt_path)
        if not external_srt:
            errors["srt"] = t("Enter the path to your SRT file.")
        elif not Path(external_srt).exists():
            errors["srt"] = t("SRT file not found: {path}", path=external_srt)
        elif state.subtitle_table and state.subtitle_table["error"]:
            errors["srt"] = t("Correct the subtitle table first.")

    errors = {field: message for field, message in errors.items() if message}
    if errors:
        state["_form_errors"] = errors
        return

    if state.job_mode == "full":
        state["_target_chosen"] = True  # running a job with it confirms the default
    state.reburn = None
    queue_job(state.job_mode, input_video=input_video, output_dir=output_dir, external_srt=external_srt)


def request_reburn() -> None:
    """Put the last result's subtitles into the video again, using the style chosen now."""
    queue_job("burn_only", **st.session_state.reburn)


def queue_job(mode: str, **request) -> None:
    st.session_state.job_progress_mode = mode
    st.session_state["_job_request"] = request


def reset_progress() -> None:
    state = st.session_state
    state.job_logs = []
    state.job_result = None
    state.job_progress = 0.0
    state.job_progress_stage = "start"
    state.job_progress_detail = ""
    state.job_elapsed = None


def browse_output_directory() -> None:
    """Open the local folder picker and store the chosen folder."""
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        selected_dir = filedialog.askdirectory(initialdir=st.session_state.output_dir or None)
        root.destroy()
    except Exception:
        st.session_state["_form_errors"] = {
            "output": t("The folder picker is unavailable here. Type the path instead."),
        }
        return
    if selected_dir:
        st.session_state.output_dir = selected_dir


def build_job_config(request: dict) -> SubtitleJobConfig:
    state = st.session_state
    if state.job_progress_mode == "full":
        options = {
            **request,
            "source_language": state.source_language, "target_language": state.target_language,
            "subtitle_mode": state.subtitle_mode, "render_mode": state.render_mode,
        }
    else:  # the settings on the page may belong to another video; see where state.reburn is set
        options = {"render_mode": "burned", **request}
    return SubtitleJobConfig(
        **options,
        model_size=state.model_size,
        batch_size=state.batch_size,
        translation_workers=state.translation_workers,
        verbose=state.verbose,
        style=SubtitleStyle(
            font_name=resolved_font_name(),
            font_size=state.ui_font_size,
            margin_v=state.ui_bottom_margin,
            outline=state.ui_outline_width,
            primary_colour=hex_to_ass_colour(state.ui_text_color, "&H00FFFFFF"),
            outline_colour=hex_to_ass_colour(state.ui_outline_color, "&H00000000"),
            effect=state.ui_effect,
            bold=state.ui_bold,
            portrait=state.ui_orientation == "portrait",
            source_scale=SMALL_SOURCE_SCALE if state.ui_source_size == "smaller" else 1.0,
        ),
    )


# ── Subtitle table ────────────────────────────────────────────────────────

def current_srt() -> Path | None:
    """Return the subtitle file the page is about: the one to burn, or the last result's."""
    state = st.session_state
    if state.job_mode == "burn_only":
        value = clean_path(state.external_srt_path)
    else:
        value = state.reburn["external_srt"] if state.reburn else ""
    path = Path(value)
    return path if value and path.is_file() and path.stat().st_size <= MAX_SRT_BYTES else None


def load_subtitle_table() -> None:
    """Read the current subtitle file into state.subtitle_table, unless it is there already."""
    state = st.session_state
    path, table = current_srt(), state.subtitle_table
    if path is None:
        state.subtitle_table = None
        return
    changed_at = path.stat().st_mtime_ns
    same_file = table is not None and table["path"] == path and table["changed_at"] == changed_at
    if same_file and table["ui_language"] == state.ui_language:
        return
    try:
        content = path.read_bytes()
        cues = parse_srt(read_subtitle_text(path))
    except (OSError, ValueError):
        cues = []
    if not cues:  # the job itself explains what is wrong with the file
        state.subtitle_table = None
        return
    if same_file:  # many edits must not turn two columns into one
        bilingual = len(table["languages"]) == 2
    else:
        bilingual = path.stem.endswith("_bilingual") or is_bilingual(cues)
    rows = rows_from_cues(cues, bilingual)
    state["_table_number"] = state.get("_table_number", 0) + 1
    state.subtitle_table = {
        "path": path, "changed_at": changed_at,
        # Translated column names make it a new table for the browser, so the rows must be up to date.
        "ui_language": state.ui_language,
        "key": f"subtitle_rows_{state['_table_number']}",
        "rows": rows,
        "languages": [
            guess_language("".join(row[column] for row in rows[:50]))
            for column in (("source", "text") if bilingual else ("text",))
        ],
        "original": table["original"] if same_file else content,
        "edited": table["edited"] if same_file else False,
        "error": None,
    }


def save_subtitle_table() -> None:
    """Write the edited table to its SRT file. The browser keeps the table, so it is not read again."""
    table = st.session_state.subtitle_table
    try:
        cues = cues_from_rows(apply_changes(table["rows"], st.session_state[table["key"]]))
        table["path"].write_text(format_srt(cues), encoding="utf-8")
    except (OSError, ValueError) as exc:
        table["error"] = str(exc)
    else:
        table.update(error=None, edited=True, changed_at=table["path"].stat().st_mtime_ns)


def restore_subtitles() -> None:
    table = st.session_state.subtitle_table
    try:
        table["path"].write_bytes(table["original"])
    except OSError as exc:  # e.g. locked by another program
        table["error"] = str(exc)
    else:
        st.session_state.subtitle_table = None


# ── HTML fragments ────────────────────────────────────────────────────────

def page_style() -> str:
    """Static stylesheet plus the two values CSS cannot know on its own."""
    scene = base64.b64encode((ASSETS_DIR / "preview-scene.svg").read_bytes()).decode("ascii")
    css = (ASSETS_DIR / "ui.css").read_text(encoding="utf-8")
    model = f"Whisper {st.session_state.model_size}" if st.session_state.job_mode == "full" else ""
    return (
        f'<style>:root{{--scene:url("data:image/svg+xml;base64,{scene}");'
        f'--advanced-summary:"{model}"}}\n{css}</style>'
    )


def preview_lines() -> list[str]:
    state = st.session_state
    if state.job_mode != "full":
        languages = state.subtitle_table["languages"] if state.subtitle_table else [state.ui_language]
        return [SAMPLE_LINES[language] for language in languages]
    target = state.target_language
    source = state.source_language
    if source == "auto":
        source = "zh" if target == "en" else "en"
    if state.subtitle_mode == "bilingual" and source != target:
        return [SAMPLE_LINES[source], SAMPLE_LINES[target]]
    return [SAMPLE_LINES[target]]


def outline_shadows(width: float) -> str:
    """CSS text shadows forming a rounded outline; text strokes would get spiky corners."""
    offsets = [
        (radius * math.cos(math.tau * step / steps), radius * math.sin(math.tau * step / steps))
        for radius, steps in ((width, 32), (width / 2, 16)) for step in range(steps)
    ]
    return ",".join(f"calc({x:.2f} * var(--u)) calc({y:.2f} * var(--u)) 0 var(--stroke)" for x, y in offsets)


def preview_html(soft: bool) -> str:
    state = st.session_state
    if soft:  # the player decides; show a typical default
        font, size, margin, outline, fill, stroke = DEFAULT_FONT_NAME, 18, 20, 1, "#FFFFFF", "#000000"
        effect, bold = "outline", False
    else:
        font, size, margin = resolved_font_name(), state.ui_font_size, state.ui_bottom_margin
        outline, fill, stroke = state.ui_outline_width, state.ui_text_color, state.ui_outline_color
        effect, bold = state.ui_effect, state.ui_bold

    lines = preview_lines()
    spans = []
    for index, line in enumerate(lines):
        css = f"--k:{font_em_ratio(font, line)}"
        if len(lines) == 2 and index == 0 and state.ui_source_size == "smaller" and not soft:
            css += f";--size:{round(size * SMALL_SOURCE_SCALE)}"
        spans.append(f'<span style="{css}">{html.escape(line)}</span>')

    css_font = re.sub(r"[^\w .\-]", "", font)  # free text from the custom font field
    return (
        f'<div class="vt-screen vt-{state.ui_orientation}"><div class="vt-backdrop"></div><div class="vt-frame">'
        f'<div class="vt-subs vt-{effect}{" vt-bold" if bold else ""}" style="--u:calc(100cqh / {ASS_CANVAS_HEIGHT});--size:{size};--margin:{margin};'
        f"--outline:{outline_shadows(0.4 if effect == 'shadow' else outline)};--fill:{fill};--stroke:{stroke};--font:'{css_font}'\"><div>{''.join(spans)}</div></div></div></div>"
    )


def format_elapsed(seconds: float) -> str:
    minutes, seconds = divmod(round(seconds), 60)
    if minutes:
        return t("Took {minutes} min {seconds} s", minutes=minutes, seconds=seconds)
    return t("Took {seconds} s", seconds=seconds)


def progress_html(running: bool) -> str:
    """Status line plus one progress segment per pipeline step."""
    state = st.session_state
    stage, percent = state.job_progress_stage, state.job_progress
    detail = translate_detail(state.job_progress_detail, state.ui_language)
    chapters = CHAPTERS[state.job_progress_mode if stage else state.job_mode]
    current = next((chapter for chapter in chapters if percent < chapter[3]), chapters[-1])

    if stage == "render":
        detail = ""  # only repeats the label and the percentage

    shown_percent = f"{percent:.0f}%"
    if not stage:
        label, detail, shown_percent = t("Not started"), t("Choose a video, then press Start"), ""
    elif stage == "done":
        label = t("Completed")
        detail = format_elapsed(state.job_elapsed) if state.job_elapsed is not None else detail
    elif stage == "failed":
        label, detail, shown_percent = t(current[1] if percent > 0 else "Could not start"), "", ""
    elif not running:
        label = t("Stopped")
    elif stage == "start":
        label = t("Preparing job")
        detail = ""
    else:
        label = t(current[0])

    segments = []
    for chapter in chapters:
        name, _, start, end, width = chapter
        filled = max(0.0, min(1.0, (percent - start) / (end - start)))
        status = "done" if filled >= 1 else ""
        if chapter is current and stage == "failed" and percent > 0:
            filled, status = 1, "failed"
        elif chapter is current and running:
            status = "active"
        segments.append(
            f'<div class="vt-chapter {status}" style="flex-grow:{width}">'
            f'<i style="--f:{filled:.3f}"></i><span>{html.escape(t(name))}</span></div>'
        )
    return (
        f'<div class="vt-deck"><div class="vt-status" role="status"><div><b>{html.escape(label)}</b>'
        f'<span class="vt-detail">{html.escape(detail)}</span></div><div class="vt-percent">{shown_percent}</div></div>'
        f'<div class="vt-chapters">{"".join(segments)}</div></div>'
    )


def human_file_size(size_bytes: int) -> str:
    units = ["B", "KB", "MB", "GB"]
    size = float(size_bytes)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} {unit}"
        size /= 1024


# ── Result panel ──────────────────────────────────────────────────────────

def render_result_file(label: str, path_value: str | None, mime: str) -> None:
    if not path_value:
        return
    file_path = Path(path_value).resolve()
    if not file_path.exists():
        st.warning(t("{label} file not found: {path}", label=t(label), path=file_path))
        return

    kind = file_path.suffix.lstrip(".").upper()
    with st.container(key=f"result_file_{label.lower()}"):
        st.html(
            f'<div class="vt-file"><div class="vt-ext vt-{kind.lower()}">{html.escape(kind)}</div><div>'
            f"<p>{html.escape(file_path.name)}</p>"
            f"<p>{human_file_size(file_path.stat().st_size)} · {html.escape(str(file_path.parent))}</p></div></div>"
        )
        st.download_button(
            t(f"Download {label.lower()}"),
            data=file_path.read_bytes,  # read on click, not on every rerun
            file_name=file_path.name,
            mime=mime,
            key=f"download_{file_path}",
        )


def render_job_summary() -> None:
    state = st.session_state
    result = state.job_result
    if result and result["success"]:
        st.subheader(t("Output files"), anchor=False)
        render_result_file("Video", result["output_video"], "video/mp4")
        render_result_file("Subtitles", result["output_srt"], "application/x-subrip")
    elif result:
        st.error(translate_detail(result["error"] or "Job failed", state.ui_language))
        if state.job_progress_mode == "full":
            if result["output_srt"]:
                st.caption(t("The subtitle file was saved. Check the log, then continue from Burn existing SRT without translating again."))
            elif state.job_progress >= 25:  # transcription is complete
                st.caption(t("Finished work is saved. Start again to continue from here."))


def render_subtitle_table(running: bool) -> None:
    table = st.session_state.subtitle_table
    columns = {
        "start": st.column_config.TextColumn(t("Start time"), width=112),
        "end": st.column_config.TextColumn(t("End time"), width=112),
        "source": st.column_config.TextColumn(t("Original")),
        "text": st.column_config.TextColumn(t("Translation" if "source" in table["rows"][0] else "Subtitle text")),
    }
    with st.expander(t("Edit subtitles"), key="subtitle_editor"):
        # Not disabled during a job: the browser would show the text from before the edits. An edit made
        # now, or arriving just after the click that started the job, makes the job start over.
        st.data_editor(
            table["rows"], key=table["key"], column_config=columns, num_rows="dynamic", hide_index=True,
            # Narrow windows cut off the last column, and it is the translation that needs editing.
            column_order=[column for column in ("start", "end", "text", "source") if column in table["rows"][0]],
            placeholder="", on_change=save_subtitle_table,
        )
        with st.container(key="subtitle_editor_foot"):
            if table["error"]:
                st.error(t("Not saved.") + " " + translate_detail(table["error"], st.session_state.ui_language))
            elif running:
                st.caption(t("Editing now starts the video over with the new subtitles."))
            else:
                st.caption(t(
                    "Double-click a cell to edit it, tick a row to delete it, or add one at the end. "
                    "Changes are saved to {name} right away.", name=table["path"].name,
                ))
            st.button(t("Undo all changes"), key="restore_subtitles", on_click=restore_subtitles,
                      disabled=running or not (table["edited"] or table["error"]))


def render_result_panel(running: bool):
    """Show the last result, or return a placeholder for the log of the running job.

    The summary, the subtitle table, the burn-again row and the log always fill the same four
    slots. If one moved between runs, the browser could keep showing its old copy as well.
    """
    state = st.session_state
    result, table = state.job_result, state.subtitle_table
    can_reburn = (
        bool(state.reburn) and not running and Path(state.reburn["input_video"]).exists()
        and current_srt() == Path(state.reburn["external_srt"])
    )
    if not (running or result or table or can_reburn or state.job_logs):
        return None

    if result:
        with st.container(key="result_summary"):
            render_job_summary()
    else:
        st.empty()

    if table:
        render_subtitle_table(running)
    else:
        st.empty()

    if can_reburn:
        soft = state.reburn.get("render_mode") == "soft"
        with st.container(key="reburn"):
            st.caption(t(
                "Edited the subtitles? This updates {name} without transcribing or translating again." if soft
                else "Changed the style or the subtitles? This replaces {name} without transcribing or translating again.",
                name=Path(state.reburn["output_video"]).name,
            ))
            st.button(t("Update video" if soft else "Burn again"), key="reburn_job", on_click=request_reburn,
                      disabled=bool(table and table["error"]))
    else:
        st.empty()

    if not (running or result or state.job_logs):
        return None

    # The browser remembers a closed expander, so a failure gets its own, opened one.
    failed = bool(result) and not result["success"]
    with st.expander(t("Log"), expanded=state.verbose or failed, key="job_log_failed" if failed else "job_log"):
        log_placeholder = st.empty()
    if state.job_logs:
        log_placeholder.code("\n".join(state.job_logs), language="text")
    return log_placeholder


# ── Page ──────────────────────────────────────────────────────────────────

init_state()
resend_hidden_settings()
st.set_page_config(page_title=t("Video Translate Tool"), page_icon=str(ASSETS_DIR / "icon.svg"), layout="wide")
st.html(page_style())

# The request stays until the job is finished or stopped. Should anything else rerun the script,
# such as an edit in the subtitle table that arrives late, the job simply starts over.
if st.session_state.get("stop_job"):  # the button was just clicked
    st.session_state.pop("_job_request", None)
job_request = st.session_state.get("_job_request")
running = job_request is not None
if running:
    reset_progress()
form_errors = st.session_state.pop("_form_errors", {})


def choice(label: str, options: dict[str, str], key: str, **kwargs) -> str:
    kwargs.setdefault("disabled", running)
    labels = {value: t(text) for value, text in options.items()}
    return st.segmented_control(
        t(label), list(options), format_func=labels.get, key=key, required=True, **kwargs,
    )


def field_error(field: str) -> None:
    if field in form_errors:
        st.error(form_errors[field])


with st.container(key="page_header"):
    st.title(t("Video Translate Tool"), anchor=False)
    st.caption(t("Local video translation with single or bilingual subtitle output."))
    st.segmented_control(
        "界面语言 / Language",
        ["zh", "en"],
        format_func={"zh": "中文", "en": "English"}.get,
        key="ui_language",
        on_change=on_interface_language_change,
        required=True,
        disabled=running,
        label_visibility="collapsed",
    )

# assets/ui.css places these four areas on a grid and reorders them on phones.
with st.container(key="workspace"):
    stage_area = st.container(key="stage", gap=None)
    result_area = st.container(key="result")
    job_area = st.container(key="job")
    style_area = st.container(key="style")

# ── Job settings ──────────────────────────────────────────────────────────
uploaded_file = None
with job_area:
    job_mode = choice("Job mode", JOB_MODES, "job_mode", label_visibility="collapsed")

    with st.container(key="video_field", gap="xsmall"):
        input_source = choice("Input source", INPUT_SOURCES, "input_source", label_visibility="collapsed")
        if input_source == "upload":
            keep_alive("local_video_path")
            uploaded_file = st.file_uploader(
                t("Video"),
                type=[ext.lstrip(".") for ext in SUPPORTED_VIDEO_EXTENSIONS],
                key="uploaded_video",
                disabled=running,
            )
        else:
            st.text_input(
                t("Video"), key="local_video_path", placeholder="D:/videos/example.mp4", disabled=running,
            )
        field_error("video")

    if job_mode == "burn_only":
        keep_alive("source_language", "target_language", "subtitle_mode", "render_mode",
                   "model_size", "batch_size", "translation_workers")
        with st.container(key="srt_field", gap="xsmall"):
            st.text_input(
                t("SRT subtitle file"), key="external_srt_path",
                placeholder="D:/videos/example_zh.srt", disabled=running,
            )
            field_error("srt")
            st.caption(t("The subtitles appear below the preview, where you can edit them first."))
    else:
        keep_alive("external_srt_path")
        with st.container(key="language_field", gap="xsmall"):
            language_labels = {code: t(config["label"]) for code, config in LANGUAGE_CONFIG.items()}
            language_labels["auto"] = t("Auto detect")
            with st.container(key="language_pair"):
                source_language = st.selectbox(
                    t("Spoken language"),
                    ["auto", *LANGUAGE_CONFIG],
                    format_func=language_labels.get,
                    key="source_language",
                    disabled=running,
                )
                target_language = st.selectbox(
                    t("Translate to"),
                    list(LANGUAGE_CONFIG),
                    format_func=language_labels.get,
                    key="target_language",
                    on_change=on_target_language_change,
                    disabled=running,
                )
            if source_language == target_language:
                st.caption(t("Same language on both sides: translation is skipped and the output is single-language."))

        with st.container(key="output_field", gap="xsmall"):
            with st.container(key="output_pair"):
                choice("Subtitles", SUBTITLE_MODES, "subtitle_mode", width="stretch")
                render_mode = choice("Output", RENDER_MODES, "render_mode", width="stretch")
            st.caption(t(
                "A separate track viewers can switch on or off." if render_mode == "soft"
                else "Drawn into the picture, so every player shows them."
            ))

    with st.container(key="folder_field", gap="xsmall"):
        with st.container(key="folder_pair"):
            st.text_input(t("Save to"), key="output_dir", disabled=running)
            st.button(t("Browse…"), key="browse_output_directory", on_click=browse_output_directory, disabled=running)
        field_error("output")

    with st.expander(t("Advanced"), key="advanced"):
        if job_mode == "full":
            st.selectbox(
                t("Whisper model"), ["tiny", "base", "small", "medium", "large"],
                key="model_size", disabled=running,
                help=t("Larger models are more accurate and slower."),
            )
            with st.container(key="translation_pair"):
                st.slider(t("Batch size"), 1, 20, key="batch_size", disabled=running)
                st.slider(
                    t("Parallel batches"), 1, 10, key="translation_workers", disabled=running,
                    help=t("Batches sent to the API at the same time. Higher is faster but may hit rate limits."),
                )
        st.checkbox(t("Show verbose logs"), key="verbose", disabled=running)

    st.button(
        t("Processing…" if running else "Start"),
        type="primary", key="start_job", width="stretch", on_click=request_job, disabled=running,
    )
    if running:
        st.button(t("Stop"), type="tertiary", key="stop_job", width="stretch")

sync_detected_orientation(uploaded_file)
load_subtitle_table()
soft_subtitles = job_mode == "full" and st.session_state.render_mode == "soft"
style_locked = running or soft_subtitles

# ── Subtitle style ────────────────────────────────────────────────────────
with style_area:
    with st.container(key="style_header"):
        st.subheader(t("Subtitle style"), anchor=False)
        if soft_subtitles:
            st.caption(t("Players control how soft subtitles look, so these settings have no effect."))
        elif st.session_state.detected_orientation:
            st.caption(t(
                "Detected a portrait video" if st.session_state.detected_orientation == "portrait"
                else "Detected a landscape video"
            ))
        choice("Video orientation", ORIENTATIONS, "ui_orientation",
               on_change=on_orientation_change, label_visibility="collapsed")

    choice("Style preset", {name: name for name in STYLE_PRESETS}, "ui_style_preset",
           on_change=on_style_preset_change, disabled=style_locked, width="stretch", label_visibility="collapsed")

    with st.container(key="style_controls"):
        font_labels = {label: t(label) for label, _ in FONT_PRESETS}
        font_preset = st.selectbox(
            t("Font"), list(font_labels), format_func=font_labels.get, key="ui_font_preset",
            disabled=style_locked,
            help=t("Choose a font installed on this computer. FFmpeg substitutes another font when it is missing."),
        )
        st.slider(t("Size"), 12, 40, key="ui_font_size", on_change=mark_style_custom, disabled=style_locked)
        st.slider(t("Bottom margin"), 10, MAX_BOTTOM_MARGIN, key="ui_bottom_margin",
                  on_change=mark_style_custom, disabled=style_locked)
        effect = choice("Effect", EFFECTS, "ui_effect", on_change=mark_style_custom, disabled=style_locked)
        st.color_picker(t("Text"), key="ui_text_color", on_change=mark_style_custom, disabled=style_locked)
        st.color_picker(t(EFFECTS[effect]), key="ui_outline_color", on_change=mark_style_custom, disabled=style_locked)
        if font_preset == "Custom":
            st.text_input(t("Custom font name"), key="custom_font_name", disabled=style_locked)
        else:
            keep_alive("custom_font_name")
        if len(preview_lines()) == 2:
            choice("Original line", SOURCE_SIZES, "ui_source_size", disabled=style_locked)
        else:
            keep_alive("ui_source_size")

# ── Preview, progress and results ─────────────────────────────────────────
with stage_area:
    st.html(preview_html(soft_subtitles))
    progress_placeholder = st.empty()
progress_placeholder.html(progress_html(running))

with result_area:
    log_placeholder = render_result_panel(running)

if running:
    def append_log(message: str) -> None:
        st.session_state.job_logs.append(message)
        log_placeholder.code("\n".join(st.session_state.job_logs), language="text")

    def append_progress(update: dict) -> None:
        st.session_state.job_progress = max(0.0, min(100.0, float(update.get("percent", 0.0))))
        st.session_state.job_progress_stage = str(update.get("stage", "") or "")
        st.session_state.job_progress_detail = str(update.get("detail", "") or "")
        progress_placeholder.html(progress_html(running=True))

    started_at = time.monotonic()
    try:
        result = run_subtitle_job(build_job_config(job_request), log_hook=append_log, progress_hook=append_progress)
        st.session_state.job_result = {
            "success": result.success,
            "output_video": result.output_video,
            "output_srt": result.output_srt,
            "error": result.error,
        }
    except Exception as exc:  # e.g. a missing API key, raised before the pipeline's own handling
        st.session_state.job_logs.append(f"Failed: {exc}")
        st.session_state.job_progress_stage = "failed"
        st.session_state.job_result = {
            "success": False, "output_video": None, "output_srt": None, "error": str(exc),
        }
    st.session_state.job_elapsed = time.monotonic() - started_at
    job_result = st.session_state.job_result
    if job_result["output_srt"] and st.session_state.job_progress_mode == "full":
        st.session_state.external_srt_path = job_result["output_srt"]
    if job_result["success"]:
        st.session_state.reburn = {
            **job_request,
            "external_srt": job_result["output_srt"],
            "output_video": job_result["output_video"],
        }
        if st.session_state.job_progress_mode == "full":
            st.session_state.reburn["render_mode"] = st.session_state.render_mode
            st.session_state.reburn["target_language"] = st.session_state.target_language
    del st.session_state["_job_request"]
    st.rerun()  # unlock the form and show the result
