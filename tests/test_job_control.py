"""A job must report progress, stop promptly when interrupted, and resume its work."""

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import httpx
import openai

import subtitle_pipeline
from subtitle_pipeline import SubtitleJobConfig, SubtitlePipeline


class StopRequested(BaseException):
    """Like Streamlit's stop/rerun signals, this is not an Exception."""


class JobTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        cache = patch("job_cache.CACHE_DIR", self.folder / "cache")
        audio = patch("subtitle_pipeline.decode_audio")
        for patcher in (cache, audio):
            patcher.start()
            self.addCleanup(patcher.stop)

    def pipeline(self, progress_hook, **config):
        config = SubtitleJobConfig(
            input_video=str(self.folder / "clip.mp4"), output_dir=str(self.folder), **config,
        )
        with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "test"}), \
                patch("subtitle_pipeline.OpenAI"), patch("subtitle_pipeline.load_env_file"):
            pipeline = SubtitlePipeline(config, progress_hook=progress_hook)
        pipeline.whisper_model = MagicMock()
        pipeline.whisper_model.detect_language.return_value = ("en", 1.0, [])
        return pipeline

    def whisper_result(self, duration):
        consumed = []

        def segments():
            for index in range(4):
                consumed.append(index)
                yield SimpleNamespace(start=index * 10, end=(index + 1) * 10, text="hi", words=[])

        return consumed, (segments(), SimpleNamespace(language="en", duration=duration))


class JobControlTests(JobTestCase):
    def test_transcription_reports_progress_for_each_segment(self):
        updates = []
        pipeline = self.pipeline(updates.append)
        _, pipeline.whisper_model.transcribe.return_value = self.whisper_result(duration=40)
        self.assertEqual(len(pipeline.transcribe()), 4)
        self.assertEqual([update["percent"] for update in updates], [5, 10, 15, 20, 25])

    def test_transcription_without_known_duration_still_completes(self):
        updates = []
        pipeline = self.pipeline(updates.append)
        _, pipeline.whisper_model.transcribe.return_value = self.whisper_result(duration=0)
        self.assertEqual(len(pipeline.transcribe()), 4)
        self.assertEqual([update["percent"] for update in updates], [5, 25])

    def test_stop_during_transcription_skips_the_remaining_audio(self):
        def hook(update):
            if update["percent"] >= 10:
                raise StopRequested

        pipeline = self.pipeline(hook)
        consumed, pipeline.whisper_model.transcribe.return_value = self.whisper_result(duration=40)
        with self.assertRaises(StopRequested):
            pipeline.transcribe()
        self.assertEqual(consumed, [0])

    def test_stop_during_rendering_kills_ffmpeg(self):
        def hook(update):
            if update["percent"] > 60:
                raise StopRequested

        pipeline = self.pipeline(hook, external_srt=str(self.folder / "clip.srt"))
        pipeline.media_duration = 10
        pipeline.output_srt = str(self.folder / "clip.srt")
        Path(pipeline.output_srt).write_text("1\n00:00:00,000 --> 00:00:01,000\nHi\n", encoding="utf-8")
        earlier_video = self.folder / "clip_burn.mp4"
        earlier_video.write_bytes(b"earlier video")
        pipeline.output_video = str(self.folder / "clip_burn.mp4")
        process = MagicMock(stderr=iter(["out_time_us=5000000\n", "out_time_us=6000000\n"]))
        with patch("subtitle_pipeline.subprocess.Popen", return_value=process), \
                patch.object(pipeline, "_probe_nvenc_available", return_value=False), \
                self.assertRaises(StopRequested):
            pipeline.render_video()
        process.kill.assert_called_once()
        process.wait.assert_called_once()
        self.assertEqual(earlier_video.read_bytes(), b"earlier video")
        self.assertEqual([path.name for path in self.folder.glob("*.mp4")], ["clip_burn.mp4"])


class ResumeTests(JobTestCase):
    """Work finished before a stop or a failure is used by the next run."""

    SEGMENTS = [{"start": i, "end": i + 1, "text": f"line {i}", "words": []} for i in range(18)]

    def setUp(self):
        super().setUp()
        (self.folder / "clip.mp4").write_bytes(b"some video")

    def answer(self, pipeline, reply):
        """Answer API calls with reply(texts) and return the list of requested texts."""
        requests = []

        def create(messages, **_):
            content = messages[1]["content"]
            items = json.loads(content) if content.startswith("[") else [{"id": 1, "text": content}]
            requests.append([item["text"] for item in items])
            reply(requests[-1])
            result = json.dumps([{"id": item["id"], "translation": item["text"].upper()} for item in items])
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=result))])

        pipeline.client.chat.completions.create = create
        return requests

    def translate(self, pipeline):
        return [item["translated_text"] for item in pipeline.translate(self.SEGMENTS)]

    def test_second_run_reuses_the_transcription(self):
        first = self.pipeline(None)
        _, first.whisper_model.transcribe.return_value = self.whisper_result(duration=40)
        segments = first.transcribe()
        second = self.pipeline(None, target_language="ja")
        self.assertEqual(second.transcribe(), segments)
        second.whisper_model.transcribe.assert_not_called()
        self.assertEqual(second.effective_source_language, "en")
        # Another model or another video has to be transcribed anew.
        self.assertIsNone(self.pipeline(None, model_size="medium").cache.segments)
        (self.folder / "clip.mp4").write_bytes(b"other video")
        self.assertIsNone(self.pipeline(None).cache.segments)

    def test_failed_translation_continues_with_the_missing_batches(self):
        first = self.pipeline(None, batch_size=6, translation_workers=1)
        first.cache.save_transcription(self.SEGMENTS, "en")

        def fail_on_second_batch(texts):
            if texts[0] == "line 6":
                raise openai.APIConnectionError(request=httpx.Request("POST", "http://test"))

        requests = self.answer(first, fail_on_second_batch)
        with self.assertRaisesRegex(RuntimeError, "Could not reach DeepSeek"):
            self.translate(first)
        self.assertLessEqual(len(requests), 3)

        second = self.pipeline(None, batch_size=6, translation_workers=1)
        requests = self.answer(second, lambda texts: None)
        self.assertEqual(self.translate(second), [f"LINE {i}" for i in range(18)])
        self.assertNotIn("line 0", sum(requests, []))
        self.assertIn("line 6", sum(requests, []))

        # A finished job does not pin its translations for ever.
        second.cache.clear_translations("zh")
        self.assertEqual(self.pipeline(None).cache.translations("zh"), {})

    def test_stop_during_translation_sends_no_further_requests(self):
        started = threading.Event()

        def hook(update):
            if started.is_set():
                raise StopRequested

        def slow(texts):
            started.set()
            time.sleep(0.8)

        pipeline = self.pipeline(hook, batch_size=1, translation_workers=3)
        requests = self.answer(pipeline, slow)
        begin = time.monotonic()
        with self.assertRaises(StopRequested):
            self.translate(pipeline)
        self.assertLess(time.monotonic() - begin, 0.75)
        time.sleep(1)
        self.assertLessEqual(len(requests), 3)

    def test_replies_arriving_during_a_stop_are_kept(self):
        replied = threading.Event()

        def hook(update):
            if replied.wait(0.5):
                time.sleep(0.1)
                raise StopRequested

        pipeline = self.pipeline(hook, batch_size=6, translation_workers=1)
        pipeline.cache.save_transcription(self.SEGMENTS, "en")

        def reply(texts):
            if replied.is_set():
                time.sleep(0.5)
            replied.set()

        self.answer(pipeline, reply)
        with self.assertRaises(StopRequested):
            self.translate(pipeline)
        self.assertEqual(len(self.pipeline(None).cache.translations("zh")), 6)

    def test_failure_is_reported_even_without_new_progress(self):
        updates = []
        pipeline = self.pipeline(updates.append)
        pipeline.cache.save_transcription(self.SEGMENTS, "en")

        def reject(texts):
            raise openai.APIConnectionError(request=httpx.Request("POST", "http://test"))

        self.answer(pipeline, reject)
        (self.folder / "clip_zh.srt").write_text("from an earlier job", encoding="utf-8")
        result = pipeline.run()
        self.assertIsNone(result.output_srt)
        self.assertEqual(result.error, "Could not reach DeepSeek. Check the network and try again.")
        self.assertEqual((updates[-1]["stage"], updates[-1]["percent"]), ("failed", 25))

    def test_damaged_cache_is_ignored(self):
        pipeline = self.pipeline(None)
        pipeline.cache.save_transcription(self.SEGMENTS, "en")
        for file in (self.folder / "cache").iterdir():
            file.write_text("{broken", encoding="utf-8")
        self.assertIsNone(self.pipeline(None).cache.segments)


class EnvFileTests(unittest.TestCase):
    def test_replaced_key_is_used_but_outside_variables_win(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch.dict("os.environ", {"VT_OUTSIDE": "shell"}), \
                patch("subtitle_pipeline._KEYS_FROM_ENV_FILE", set()):
            file = Path(folder) / ".env"
            for value in ("old", "new"):
                file.write_text(f'VT_KEY="{value}"\nVT_OUTSIDE=file\n', encoding="utf-8")
                subtitle_pipeline.load_env_file(str(file))
                self.assertEqual(subtitle_pipeline.os.environ["VT_KEY"], value)
                self.assertEqual(subtitle_pipeline.os.environ["VT_OUTSIDE"], "shell")


if __name__ == "__main__":
    unittest.main()
