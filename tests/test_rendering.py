"""Real FFmpeg runs with the kinds of files that used to fail. Skipped without FFmpeg."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from streamlit.testing.v1 import AppTest

from subtitle_pipeline import SubtitleJobConfig, SubtitlePipeline, SubtitleStyle, run_subtitle_job

SRT = "1\n00:00:00,000 --> 00:00:02,000\nNEW 新字幕\n"


def run(*command):
    return subprocess.run(command, check=True, capture_output=True, encoding="utf-8", errors="replace").stdout


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is not on PATH")
class RenderingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.srt = self.folder / "new.srt"
        self.srt.write_text(SRT, encoding="utf-8")

    def video(self, name="clip.mp4", *options):
        path = self.folder / name
        run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=640x360:r=10:d=2",
            "-f", "lavfi", "-i", "sine=d=2", "-shortest", *options, str(path))
        return path

    def burn(self, video, srt=None, **config):
        return run_subtitle_job(SubtitleJobConfig(
            input_video=str(video), external_srt=str(srt or self.srt), output_dir=str(self.folder / "out"), **config,
        ))

    def assert_subtitle_visible(self, result):
        self.assertTrue(result.success, result.logs)
        frame = subprocess.run(
            ["ffmpeg", "-v", "error", "-ss", "1", "-i", result.output_video, "-frames:v", "1",
             "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
        self.assertGreater(max(frame) - min(frame), 100)

    def test_ten_bit_video_becomes_widely_playable(self):
        result = self.burn(self.video("tenbit.mkv", "-c:v", "ffv1", "-pix_fmt", "yuv420p10le"))
        self.assert_subtitle_visible(result)
        self.assertIn("yuv420p\n", run("ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                                       "stream=pix_fmt", "-of", "csv=p=0", result.output_video))

    def test_gbk_subtitles_and_awkward_file_names(self):
        srt = self.folder / "it's [字幕], 1.srt"
        srt.write_bytes(SRT.encode("gbk"))
        self.assert_subtitle_visible(self.burn(self.video("it's 视频, 1.mp4"), srt))

    def test_failure_logs_the_reason_and_keeps_the_earlier_video(self):
        broken = self.folder / "损坏的视频.mp4"
        broken.write_bytes(b"not a video")
        earlier = self.folder / "out" / "损坏的视频_burn.mp4"
        earlier.parent.mkdir()
        earlier.write_bytes(b"earlier video")
        result = self.burn(broken)
        self.assertEqual(result.error, "FFmpeg could not render the video.")
        self.assertTrue(any("Invalid data found" in line for line in result.logs), result.logs)
        self.assertEqual([path.name for path in earlier.parent.iterdir()], [earlier.name])
        self.assertEqual(earlier.read_bytes(), b"earlier video")

    def test_original_line_is_smaller_and_long_lines_fit(self):
        """Measure the lines of text in the picture: a small original above a normal translation."""
        self.srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nHHHHH\n国国国国国\n", encoding="utf-8")
        video = self.video()

        def line_heights(**style):
            result = self.burn(video, style=SubtitleStyle(outline=0, **style))
            self.assertTrue(result.success, result.logs)
            frame = subprocess.run(
                ["ffmpeg", "-v", "error", "-ss", "1", "-i", result.output_video, "-frames:v", "1",
                 "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
            bright = [max(frame[row * 640:(row + 1) * 640]) > 200 for row in range(360)]
            starts = [row for row in range(1, 360) if bright[row] and not bright[row - 1]]
            return [next(row for row in range(start, 360) if not bright[row]) - start for start in starts]

        small, same = line_heights(source_scale=0.75), line_heights(source_scale=1.0)
        self.assertEqual((len(small), len(same)), (2, 2))
        self.assertAlmostEqual(small[0] / same[0], 0.75, delta=0.1)
        self.assertEqual(small[1], same[1])

        self.srt.write_text(f"1\n00:00:00,000 --> 00:00:02,000\n{'国国国国，' * 9}\n", encoding="utf-8")
        self.assertEqual(len(line_heights()), 2)

    def test_soft_subtitles_replace_the_tracks_of_the_original(self):
        old = self.folder / "old.srt"
        old.write_text(SRT.replace("NEW 新字幕", "OLD"), encoding="utf-8")
        plain = self.video()
        source = self.folder / "with_subtitles.mkv"
        run("ffmpeg", "-v", "error", "-i", str(plain), "-i", str(old), "-map", "0:v", "-map", "0:a", "-map", "0:a",
            "-map", "1", "-c", "copy", "-disposition:s:0", "default", str(source))
        pipeline = SubtitlePipeline(SubtitleJobConfig(
            input_video=str(source), external_srt=str(self.srt), render_mode="soft"))
        pipeline.output_srt, pipeline.output_video = str(self.srt), str(self.folder / "soft.mkv")
        pipeline.render_video()
        tracks = run("ffprobe", "-v", "error", "-show_entries", "stream=codec_type:stream_tags=language",
                     "-of", "csv=p=0", pipeline.output_video).split()
        self.assertEqual(tracks, ["video", "audio", "audio", "subtitle,chi"])
        self.assertIn("NEW 新字幕", run("ffmpeg", "-v", "error", "-i", pipeline.output_video, "-map", "0:s", "-f", "srt", "-"))

    def test_sideways_phone_video_is_portrait(self):
        plain = self.video()
        phone = self.folder / "手机.mov"
        # Like a phone: stored sideways, described at the end of the file, titled in Chinese.
        run("ffmpeg", "-v", "error", "-display_rotation", "90", "-i", str(plain), "-c", "copy",
            "-metadata", "title=视频", str(phone))
        with patch("subtitle_pipeline.run_subtitle_job"):
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
            for video, orientation in ((phone, "portrait"), (plain, "landscape")):
                app.text_input(key="local_video_path").set_value(str(video)).run()
                self.assertEqual(app.session_state.ui_orientation, orientation)
            app.button_group(key="input_source").set_value("upload").run()
            # Padding after the header pushes the description past the first 10 MB.
            data = phone.read_bytes()
            padding = 11 * 1024 * 1024
            at = int.from_bytes(data[:4], "big")
            data = data[:at] + padding.to_bytes(4, "big") + b"free" + bytes(padding - 8) + data[at:]
            app.file_uploader(key="uploaded_video").set_value(("phone.mov", data, "video/quicktime")).run()
            self.assertEqual(app.session_state.ui_orientation, "portrait")


if __name__ == "__main__":
    unittest.main()
