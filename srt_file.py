"""Read, write and prepare SRT subtitle files."""

import codecs
import re
from dataclasses import dataclass
from pathlib import Path

from segmentation import divide_text, guess_language, text_width

_TIME = r"(\d+):(\d{1,2}):(\d{1,2})[,.](\d{1,3})"
_TIME_LINE = re.compile(rf"^[ \t]*{_TIME}[ \t]*-->[ \t]*{_TIME}.*$", re.MULTILINE)


@dataclass
class Cue:
    start: float
    end: float
    text: str  # lines separated by \n; bilingual subtitles have the original first


def read_subtitle_text(path: str | Path) -> str:
    """Read an SRT file saved as UTF-8, UTF-16 or GBK. FFmpeg itself only accepts UTF-8."""
    data = Path(path).read_bytes()
    is_utf16 = data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    for encoding in ("utf-16",) if is_utf16 else ("utf-8-sig", "gb18030"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("The SRT file's text encoding is not supported. Save it as UTF-8 and try again.")
    if "-->" not in text:
        raise ValueError("The SRT file contains no subtitles.")
    return text


def _seconds(hours: str, minutes: str, seconds: str, fraction: str) -> float:
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + int(fraction.ljust(3, "0")) / 1000


def parse_srt(text: str) -> list[Cue]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    matches = list(_TIME_LINE.finditer(text))
    cues = []
    for match, following in zip(matches, [*matches[1:], None]):
        body = text[match.end():following.start() if following else len(text)].split("\n")
        # Directly above the next time stands the number of that subtitle.
        if following and body[-2].strip().isdigit():
            body[-2] = ""
        lines = [line.strip() for line in body if line.strip()]
        cues.append(Cue(_seconds(*match.groups()[:4]), _seconds(*match.groups()[4:]), "\n".join(lines)))
    return cues


def format_time(seconds: float) -> str:
    milliseconds = round(max(seconds, 0) * 1000)
    minutes, milliseconds = divmod(milliseconds, 60_000)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{milliseconds // 1000:02d},{milliseconds % 1000:03d}"


def parse_time(text: str) -> float | None:
    """Parse a time typed by hand, such as 00:01:02,500 or 1:02.5."""
    match = re.fullmatch(r"(?:(\d+):)?(\d{1,2}):(\d{1,2})(?:[,.](\d{1,3}))?", text.strip().replace("：", ":"))
    if not match or int(match[2]) > 59 or int(match[3]) > 59:
        return None
    return _seconds(match[1] or "0", match[2], match[3], match[4] or "0")


def format_srt(cues: list[Cue]) -> str:
    return "".join(
        f"{number}\n{format_time(cue.start)} --> {format_time(cue.end)}\n{cue.text}\n\n"
        for number, cue in enumerate(cues, start=1)
    )


def is_bilingual(cues: list[Cue]) -> bool:
    """Whether most subtitles are two lines in different scripts, rather than one wrapped text."""
    pairs = [cue.text.split("\n") for cue in cues if cue.text]
    different = sum(
        len(lines) == 2 and guess_language(lines[0]) != guess_language(lines[1]) for lines in pairs
    )
    return bool(pairs) and 2 * different >= len(pairs)


def prepare_for_burning(cues: list[Cue], line_width: float, source_scale: float, font_size: int) -> str:
    """Return SRT text with long lines broken to fit the picture.

    FFmpeg would break a long line wherever the picture ends, even inside a Chinese word.
    `line_width` is in the units of text_width(). A `source_scale` below 1 draws the first
    line of bilingual subtitles smaller.
    """
    prepared = []
    for cue in cues:
        lines = []
        for index, line in enumerate(cue.text.split("\n")):
            scale = source_scale if index == 0 and "\n" in cue.text else 1.0
            fitting = int(line_width / scale)
            parts = [line]
            if text_width(line) > fitting and "<" not in line and "{" not in line:
                parts = divide_text(line, guess_language(line), fitting)
            broken = "\n".join(parts)
            lines.append(broken if scale == 1.0 else f'<font size="{round(font_size * scale)}">{broken}</font>')
        prepared.append(Cue(cue.start, cue.end, "\n".join(lines)))
    return format_srt(prepared)
