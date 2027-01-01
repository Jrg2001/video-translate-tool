"""The rows of the subtitle table on the page, and the way back to an SRT file."""

from srt_file import Cue, format_time, parse_time


def rows_from_cues(cues: list[Cue], bilingual: bool) -> list[dict]:
    """Return one row per subtitle; bilingual ones have the original line in its own column."""
    rows = []
    for cue in cues:
        row = {"start": format_time(cue.start), "end": format_time(cue.end)}
        if bilingual:
            source, line_break, translation = cue.text.partition("\n")
            row["source"], row["text"] = (source, translation) if line_break else ("", source)
        else:
            row["text"] = cue.text
        rows.append(row)
    return rows


def apply_changes(rows: list[dict], changes: dict) -> list[dict]:
    """Apply what Streamlit's data editor reports: edited, deleted and added rows."""
    edited, deleted = changes.get("edited_rows", {}), set(changes.get("deleted_rows", []))
    kept = [{**row, **edited.get(index, {})} for index, row in enumerate(rows) if index not in deleted]
    return kept + changes.get("added_rows", [])


def cues_from_rows(rows: list[dict]) -> list[Cue]:
    """Return the subtitles in order of time, without the empty ones; ValueError explains a bad row."""
    cues = []
    for row in rows:
        text = "\n".join((row.get(column) or "") for column in ("source", "text"))
        text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
        if not text:
            continue
        start, end = (parse_time(row.get(column) or "") for column in ("start", "end"))
        if start is None or end is None:
            raise ValueError(f"This subtitle needs a start and end time such as 00:01:02,500: {text.splitlines()[0]}")
        if end <= start:
            raise ValueError(f"This subtitle ends before it starts: {text.splitlines()[0]}")
        cues.append(Cue(start, end, text))
    if not cues:
        raise ValueError("The SRT file contains no subtitles.")
    return sorted(cues, key=lambda cue: cue.start)
