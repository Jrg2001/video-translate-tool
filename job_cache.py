"""Work saved between runs, so a stopped or failed job can continue where it left off."""

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

CACHE_DIR = Path(tempfile.gettempdir()) / "video_translate_tool_cache"
MAX_AGE_SECONDS = 30 * 24 * 3600
FORMAT_VERSION = 2  # raise when transcription or sentence building changes
SAMPLE_BYTES = 1024 * 1024


def _fingerprint(video: Path) -> str:
    """Identify a video by content, so renaming or uploading it again still matches.

    Hashing all of a large video would be slow; its size plus three samples is enough.
    """
    size = video.stat().st_size
    digest = hashlib.sha256(str(size).encode())
    with video.open("rb") as stream:
        for offset in (0, size // 2, max(size - SAMPLE_BYTES, 0)):
            stream.seek(offset)
            digest.update(stream.read(SAMPLE_BYTES))
    return digest.hexdigest()


class JobCache:
    """The transcription and unfinished translations of one video.

    Problems with the cache are never reported: the job just does the work again.
    """

    def __init__(self, video: Path, model_size: str, source_language: str):
        self.segments: list[dict] | None = None
        self.language: str | None = None
        self._translations: dict[str, dict[str, str]] = {}
        self._path: Path | None = None
        try:
            key = f"{FORMAT_VERSION}|{_fingerprint(video)}|{model_size}|{source_language}"
            self._path = CACHE_DIR / f"{hashlib.sha256(key.encode()).hexdigest()[:32]}.json"
            data = json.loads(self._path.read_text(encoding="utf-8"))
            self.segments, self.language = data["segments"], data["language"]
            self._translations = data["translations"]
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def save_transcription(self, segments: list[dict], language: str | None) -> None:
        self.segments, self.language, self._translations = segments, language, {}
        self._write()

    def translations(self, target_language: str) -> dict[int, str]:
        """Finished translations by segment index."""
        return {int(index): text for index, text in self._translations.get(target_language, {}).items()}

    def save_translations(self, target_language: str, translations: dict[int, str]) -> None:
        self._translations[target_language] = {str(index): text for index, text in translations.items()}
        self._write()

    def clear_translations(self, target_language: str) -> None:
        """Forget a finished job's translations, so running it again translates afresh."""
        if self._translations.pop(target_language, None) is not None:
            self._write()

    def _write(self) -> None:
        if self._path is None or self.segments is None:
            return
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            for old in CACHE_DIR.glob("*.json"):
                if time.time() - old.stat().st_mtime > MAX_AGE_SECONDS:
                    old.unlink()
            partial = self._path.with_suffix(".tmp")
            partial.write_text(json.dumps({
                "segments": self.segments, "language": self.language, "translations": self._translations,
            }, ensure_ascii=False), encoding="utf-8")
            os.replace(partial, self._path)
        except (OSError, TypeError, ValueError):
            pass
