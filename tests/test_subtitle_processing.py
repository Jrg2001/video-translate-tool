"""Translations stay with their lines, and any text can be split into timed subtitles."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from srt_file import Cue
from subtitle_pipeline import SubtitleJobConfig, SubtitlePipeline


def make_pipeline(target="zh", source="en", mode="single"):
    config = SubtitleJobConfig(input_video="clip.mp4", external_srt="clip.srt", target_language=target)
    with patch("subtitle_pipeline.load_env_file"):  # tests must not depend on the local .env
        pipeline = SubtitlePipeline(config)
    pipeline.effective_source_language = source
    pipeline.effective_subtitle_mode = mode
    return pipeline


def segment(words, translation, end=4.0):
    step = end / len(words)
    return {
        "start": 0.0, "end": end, "source_text": "".join(words).strip(), "translated_text": translation,
        "words": [{"word": word, "start": i * step, "end": (i + 1) * step} for i, word in enumerate(words)],
    }


class TranslationMatchingTests(unittest.TestCase):
    def translate(self, batch_reply):
        """Translate one/two/three; the batch gets batch_reply, single requests get <text>."""
        pipeline = make_pipeline()
        requests = []

        def create(messages, **_):
            requests.append(messages[1]["content"])
            content = batch_reply if len(requests) == 1 else f"<{requests[-1]}>"
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

        pipeline.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        texts, _ = pipeline._translate_batch([{"text": "one"}, {"text": "two"}, {"text": "three"}])
        return texts, len(requests)

    def reply(self, *items):
        return json.dumps([{"id": number, "translation": text} for number, text in items])

    def test_reordered_reply(self):
        self.assertEqual(self.translate(self.reply((3, "三"), (1, "一"), (2, "二"))), (["一", "二", "三"], 1))

    def test_only_doubtful_items_are_asked_again(self):
        cases = {
            "missing": self.reply((1, "一"), (3, "三")),
            "blank": self.reply((1, "一"), (2, " "), (3, "三")),
            "only punctuation": self.reply((1, "一"), (2, "。"), (3, "三")),
            "repeated": self.reply((1, "一"), (2, "二"), (2, "三"), (3, "三")),
            "unknown number": self.reply((1, "一"), (7, "二"), (3, "三")),
        }
        for name, reply in cases.items():
            self.assertEqual(self.translate(reply), (["一", "<two>", "三"], 2), name)

    def test_unusable_reply(self):
        for reply in ("Sorry, I cannot do that.", "", '{"id": 1}', "[1, 2, 3]"):
            self.assertEqual(self.translate(reply), (["<one>", "<two>", "<three>"], 4), reply)


class SplittingTests(unittest.TestCase):
    def check_times(self, cues):
        self.assertEqual(cues[0].start, 0.0)
        for cue, following in zip(cues, cues[1:]):
            self.assertLess(cue.start, cue.end)
            self.assertLessEqual(cue.end, following.start)

    def test_one_spoken_word_with_a_long_translation(self):
        translation = "国际化是一个非常复杂而且需要长期投入的过程，它涉及语言、文化、法律等许多方面，还有很多事情需要考虑"
        for mode in ("single", "bilingual"):
            cues = make_pipeline(mode=mode).build_subtitle_chunks([segment([" Internationalization"], translation)])
            self.assertGreater(len(cues), 1)
            self.check_times(cues)
            lines = [cue.text.split("\n") for cue in cues]
            self.assertEqual("".join(line[-1] for line in lines), translation)
            if mode == "bilingual":
                self.assertEqual({line[0] for line in lines}, {"Internationalization"})

    def test_korean_keeps_its_spaces(self):
        text = "오늘 날씨가 정말 좋네요, 그래서 우리는 공원에 가서 점심을 먹기로 했습니다."
        cues = make_pipeline("ko").build_subtitle_chunks([segment([" a", " b", " c", " d", " e"], text, 6.0)])
        self.assertGreater(len(cues), 1)
        self.assertEqual(" ".join(cue.text for cue in cues), text)

    def test_source_line_is_spaced_like_its_language(self):
        cases = [
            ("zh", ["今天", "天气", "真的", "很好"], "今天天气真的很好"),
            ("en", [" The", " weather", " is", " nice,", " really"], "The weather is nice, really"),
        ]
        for source, words, expected in cases:
            pipeline = make_pipeline("ko", source, "bilingual")
            cues = pipeline.build_subtitle_chunks([segment(words, "오늘 날씨가 정말 좋네요")])
            self.assertEqual([cue.text for cue in cues], [f"{expected}\n오늘 날씨가 정말 좋네요"])


class WhisperModelFolderTests(unittest.TestCase):
    def find(self, model_dir, available):
        """Look for a model that exists in the cache folders `available`."""
        calls = []

        def download_model(size, local_files_only=False, cache_dir=None):
            calls.append((cache_dir, local_files_only))
            if local_files_only and cache_dir not in available:
                raise FileNotFoundError
            return str(cache_dir)

        with patch.dict("os.environ", {"WHISPER_MODEL_DIR": model_dir}), \
                patch("subtitle_pipeline.download_model", download_model), \
                patch("subtitle_pipeline.Path.exists", return_value=True):
            return make_pipeline()._find_whisper_model(), calls[-1]

    def test_downloads_go_to_the_chosen_folder(self):
        self.assertEqual(self.find("D:/models", []), ("D:/models", ("D:/models", False)))
        self.assertEqual(self.find("", []), ("None", (None, False)))

    def test_models_already_downloaded_are_used_where_they_are(self):
        self.assertEqual(self.find("D:/models", [None]), ("None", (None, True)))
        self.assertEqual(self.find("D:/models", ["D:/models", None]), ("D:/models", ("D:/models", True)))


class EarlierSubtitlesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "clip.srt"

    def test_edited_subtitles_are_kept_when_a_job_runs_again(self):
        pipeline = make_pipeline()
        pipeline.output_srt = str(self.file)
        cues = [Cue(0, 2, "欢迎")]
        pipeline.write_srt(cues)
        written = self.file.read_text(encoding="utf-8")
        pipeline.write_srt(cues)  # identical, nothing to keep
        self.assertEqual(len(list(self.file.parent.iterdir())), 1)
        for number, edited in enumerate(("first edit", "second edit"), start=1):
            self.file.write_text(edited, encoding="utf-8")
            pipeline.write_srt(cues)
            self.assertEqual(self.file.read_text(encoding="utf-8"), written)
            self.assertEqual(self.file.with_name(f"clip_backup{number}.srt").read_text(encoding="utf-8"), edited)


if __name__ == "__main__":
    unittest.main()
