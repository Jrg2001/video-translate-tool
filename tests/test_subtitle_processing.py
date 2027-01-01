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

from subtitle_pipeline import SubtitleJobConfig, SubtitlePipeline, read_subtitle_text

SRT = "1\n00:00:00,000 --> 00:00:02,000\n欢迎回到本频道\n"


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
    def check_times(self, chunks, end=4.0):
        self.assertEqual(chunks[0]["start"], 0.0)
        self.assertEqual(chunks[-1]["end"], end)
        for chunk, following in zip(chunks, chunks[1:]):
            self.assertLess(chunk["start"], chunk["end"])
            self.assertLessEqual(chunk["end"], following["start"])

    def test_very_long_words_do_not_hang_or_disappear(self):
        url = "https://example.com/" + "x" * 60
        for text in (url, f"Read more about all of this at {url}", f"{url} {url} and then some more words here"):
            pipeline = make_pipeline("en", "zh")
            chunks = pipeline._group_translation_tokens(pipeline._tokenize_target_text(text))
            self.assertEqual(" ".join(chunks), text)

    def test_one_spoken_word_with_a_long_translation(self):
        translation = "国际化是一个非常复杂而且需要长期投入的过程，它涉及语言、文化、法律等许多方面，还有很多事情需要考虑"
        for mode in ("single", "bilingual"):
            chunks = make_pipeline(mode=mode).build_subtitle_chunks([segment([" Internationalization"], translation)])
            self.assertGreater(len(chunks), 1)
            self.check_times(chunks)
            key = "translated_text" if mode == "bilingual" else "text"
            self.assertEqual("".join(chunk[key] for chunk in chunks), translation)
            if mode == "bilingual":
                self.assertEqual({chunk["source_text"] for chunk in chunks}, {"Internationalization"})

    def test_korean_keeps_its_spaces(self):
        text = "오늘 날씨가 정말 좋네요, 그래서 우리는 공원에 가서 점심을 먹기로 했습니다."
        chunks = make_pipeline("ko").build_subtitle_chunks([segment([" a", " b", " c", " d", " e"], text, 6.0)])
        self.assertGreater(len(chunks), 1)
        self.assertEqual(" ".join(chunk["text"] for chunk in chunks), text)
        self.assertTrue(all(len(chunk["text"]) <= 24 for chunk in chunks))

    def test_punctuation_never_starts_a_line(self):
        pipeline = make_pipeline("ja")
        for length in range(18, 30):
            text = "あ" * length + "、" + "い" * 20 + "。"
            chunks = pipeline._group_translation_tokens(pipeline._tokenize_target_text(text))
            self.assertEqual("".join(chunks), text)
            self.assertFalse([chunk for chunk in chunks if chunk[0] in "、。"], text)

    def test_source_line_is_spaced_like_its_language(self):
        cases = [
            ("zh", ["今天", "天气", "真的", "很好"], "今天天气真的很好"),
            ("en", [" The", " weather", " is", " nice,", " really"], "The weather is nice, really"),
        ]
        for source, words, expected in cases:
            pipeline = make_pipeline("ko", source, "bilingual")
            chunks = pipeline.build_subtitle_chunks([segment(words, "오늘 날씨가 정말 좋네요")])
            self.assertEqual([chunk["source_text"] for chunk in chunks], [expected])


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


class SubtitleFileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "clip.srt"

    def test_common_encodings_are_read(self):
        for encoding in ("utf-8", "utf-8-sig", "gbk", "utf-16"):
            self.file.write_bytes(SRT.encode(encoding))
            self.assertEqual(read_subtitle_text(self.file), SRT, encoding)

    def test_file_without_subtitles_is_explained(self):
        for content in ("", "just some text"):
            self.file.write_text(content, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "contains no subtitles"):
                read_subtitle_text(self.file)

    def test_edited_subtitles_are_kept_when_a_job_runs_again(self):
        pipeline = make_pipeline()
        pipeline.output_srt = str(self.file)
        chunks = [{"start": 0, "end": 2, "text": "欢迎"}]
        pipeline.write_srt(chunks)
        written = self.file.read_text(encoding="utf-8")
        pipeline.write_srt(chunks)  # identical, nothing to keep
        self.assertEqual(len(list(self.file.parent.iterdir())), 1)
        for number, edited in enumerate(("first edit", "second edit"), start=1):
            self.file.write_text(edited, encoding="utf-8")
            pipeline.write_srt(chunks)
            self.assertEqual(self.file.read_text(encoding="utf-8"), written)
            self.assertEqual(self.file.with_name(f"clip_backup{number}.srt").read_text(encoding="utf-8"), edited)


if __name__ == "__main__":
    unittest.main()
