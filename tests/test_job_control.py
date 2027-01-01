"""A job must report progress and stop promptly when the UI interrupts it."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from subtitle_pipeline import SubtitleJobConfig, SubtitlePipeline


class StopRequested(BaseException):
    """Like Streamlit's stop/rerun signals, this is not an Exception."""


class JobControlTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def pipeline(self, progress_hook, **config):
        config = SubtitleJobConfig(
            input_video=str(self.folder / "clip.mp4"), output_dir=str(self.folder), **config,
        )
        with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "test"}), \
                patch("subtitle_pipeline.OpenAI"), patch("subtitle_pipeline.WhisperModel"):
            return SubtitlePipeline(config, progress_hook=progress_hook)

    def whisper_result(self, duration):
        consumed = []

        def segments():
            for index in range(4):
                consumed.append(index)
                yield SimpleNamespace(start=index * 10, end=(index + 1) * 10, text="hi", words=[])

        return consumed, (segments(), SimpleNamespace(language="en", duration=duration))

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
        pipeline.output_video = str(self.folder / "clip_burn.mp4")
        process = MagicMock(stderr=iter(["out_time_us=5000000\n", "out_time_us=6000000\n"]))
        with patch("subtitle_pipeline.subprocess.Popen", return_value=process), \
                patch.object(pipeline, "_probe_nvenc_available", return_value=False), \
                self.assertRaises(StopRequested):
            pipeline.render_video()
        process.kill.assert_called_once()
        process.wait.assert_called_once()


if __name__ == "__main__":
    unittest.main()
