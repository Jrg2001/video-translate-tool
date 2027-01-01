"""Run with: python -m unittest discover -s tests -v"""

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from streamlit.proto.WidgetStates_pb2 import WidgetState
from streamlit.runtime.scriptrunner import RerunData, RerunException, StopException
from streamlit.testing.v1 import AppTest

from subtitle_pipeline import SubtitleJobResult
from ui_i18n import translate, translate_detail


def status_text(app):
    """Text of the progress area below the preview, without markup."""
    body = next(item.proto.body for item in app.get("html") if "vt-deck" in item.proto.body)
    return re.sub(r"<[^>]+>", " ", body)


def preview(app):
    return next(item.proto.body for item in app.get("html") if "vt-subs" in item.proto.body)


class InterfaceLanguageTests(unittest.TestCase):
    def new_app(self):
        app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
        self.assertFalse(app.exception)
        return app

    def segment(self, app, key):
        return app.button_group(key=key)

    def switch(self, app, language):
        self.segment(app, "ui_language").set_value(language).run()
        self.assertFalse(app.exception)

    def test_settings_survive_language_round_trip(self):
        app = self.new_app()
        self.assertEqual(app.title[0].value, "视频字幕翻译工具")
        app.text_input(key="local_video_path").set_value("D:/videos/my-video.mp4")
        app.text_input(key="output_dir").set_value("D:/my-subtitles")
        app.selectbox(key="source_language").set_value("ja")
        app.selectbox(key="target_language").set_value("en")
        app.selectbox(key="model_size").set_value("medium")
        self.segment(app, "subtitle_mode").set_value("bilingual")
        app.slider(key="batch_size").set_value(7)
        app.slider(key="translation_workers").set_value(4)
        app.checkbox(key="verbose").set_value(True)
        app.run()
        self.assertFalse(app.exception)
        self.segment(app, "ui_orientation").set_value("portrait").run()
        app.slider(key="ui_font_size").set_value(27)
        app.slider(key="ui_bottom_margin").set_value(123)
        app.color_picker(key="ui_text_color").set_value("#123456")
        app.run()
        self.segment(app, "render_mode").set_value("soft").run()

        keys = ["local_video_path", "output_dir", "source_language", "target_language",
                "model_size", "subtitle_mode", "render_mode", "batch_size",
                "translation_workers", "verbose", "ui_orientation", "ui_font_size",
                "ui_bottom_margin", "ui_text_color"]
        expected = {key: app.session_state[key] for key in keys}
        self.assertEqual(expected["ui_bottom_margin"], 123)
        for language, title in [("en", "Video Translate Tool"), ("zh", "视频字幕翻译工具")]:
            self.switch(app, language)
            self.assertEqual(app.title[0].value, title)
            for key, value in expected.items():
                self.assertEqual(app.session_state[key], value, key)
        self.assertEqual(app.selectbox(key="target_language").options, ["简体中文", "英语", "日语", "韩语"])

    def test_default_target_and_preview_follow_the_interface_language(self):
        app = self.new_app()
        for language, sample in [("en", "Welcome back"), ("zh", "欢迎回到"), ("en", "Welcome back")]:
            self.switch(app, language)
            self.assertEqual(app.selectbox(key="target_language").value, language)
            self.assertIn(sample, preview(app))
        self.segment(app, "job_mode").set_value("burn_only").run()
        self.assertIn("Welcome back", preview(app))
        self.switch(app, "zh")
        self.assertIn("欢迎回到", preview(app))

    def test_chosen_target_language_is_not_replaced(self):
        app = self.new_app()
        app.selectbox(key="target_language").set_value("ja").run()
        app.selectbox(key="target_language").set_value("zh").run()
        self.switch(app, "en")
        self.assertEqual(app.selectbox(key="target_language").value, "zh")

    def test_default_target_never_becomes_the_spoken_language(self):
        app = self.new_app()
        app.selectbox(key="source_language").set_value("en").run()
        self.switch(app, "en")
        self.assertEqual(app.selectbox(key="target_language").value, "zh")

    def test_burn_only_and_custom_font_survive_switch(self):
        app = self.new_app()
        self.segment(app, "job_mode").set_value("burn_only").run()
        app.text_input(key="external_srt_path").set_value("D:/字幕/edited.srt")
        app.selectbox(key="ui_font_preset").set_value("Custom").run()
        app.text_input(key="custom_font_name").set_value("My Font").run()
        self.switch(app, "en")
        self.assertEqual(app.text_input(key="external_srt_path").value, "D:/字幕/edited.srt")
        self.assertEqual(app.text_input(key="custom_font_name").value, "My Font")
        self.assertEqual(self.segment(app, "job_mode").value, "burn_only")
        self.switch(app, "zh")
        self.assertEqual(app.text_input(key="custom_font_name").label, "自定义字体名称")

    def test_hidden_settings_survive_switching_job_mode_and_source(self):
        app = self.new_app()
        app.text_input(key="local_video_path").set_value("D:/videos/a.mp4")
        app.selectbox(key="target_language").set_value("ko")
        app.slider(key="batch_size").set_value(5)
        self.segment(app, "subtitle_mode").set_value("bilingual").run()
        self.segment(app, "input_source").set_value("upload").run()
        self.segment(app, "job_mode").set_value("burn_only").run()
        app.run()
        self.segment(app, "job_mode").set_value("full")
        self.segment(app, "input_source").set_value("local_path").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.text_input(key="local_video_path").value, "D:/videos/a.mp4")
        self.assertEqual(app.selectbox(key="target_language").value, "ko")
        self.assertEqual(app.slider(key="batch_size").value, 5)
        self.assertEqual(self.segment(app, "subtitle_mode").value, "bilingual")
        # A widget that appears again starts empty in the browser unless its value is sent.
        for widget in (app.text_input(key="local_video_path"), app.slider(key="batch_size"),
                       app.selectbox(key="target_language"), self.segment(app, "subtitle_mode"),
                       self.segment(app, "ui_source_size")):
            self.assertTrue(widget.proto.set_value, widget.key)

    def test_language_change_resends_selected_labels_to_browser(self):
        app = self.new_app()
        app.selectbox(key="source_language").set_value("ja")
        app.selectbox(key="target_language").set_value("ko")
        app.selectbox(key="model_size").set_value("medium")
        self.segment(app, "subtitle_mode").set_value("bilingual")
        self.segment(app, "input_source").set_value("upload").run()
        app.selectbox(key="ui_font_preset").set_value("Custom").run()
        self.segment(app, "ui_orientation").set_value("portrait").run()
        self.segment(app, "render_mode").set_value("soft").run()
        selects = {"source_language": "Japanese", "target_language": "Korean", "ui_font_preset": "Custom"}
        segments = {
            "job_mode": "Translate video", "input_source": "Upload", "subtitle_mode": "Bilingual",
            "render_mode": "Soft", "ui_style_preset": "Custom", "ui_orientation": "Portrait 9:16",
        }
        selected = {key: app.session_state[key] for key in {**selects, **segments}}
        for language in ["en", "zh", "en"]:
            self.switch(app, language)
            self.assertEqual(app.selectbox(key="model_size").value, "medium")
            for key, label in selects.items():
                widget = app.selectbox(key=key)
                self.assertEqual(widget.value, selected[key], key)
                # Updated option lists alone do not refresh the browser's selected text.
                self.assertTrue(widget.proto.set_value, key)
                self.assertEqual(widget.proto.raw_value, translate(label, language), key)
            for key, label in segments.items():
                widget = self.segment(app, key)
                self.assertEqual(widget.value, selected[key], key)
                self.assertTrue(widget.proto.set_value, key)
                self.assertEqual(list(widget.proto.raw_values), [translate(label, language)], key)

    def test_validation_is_localized(self):
        app = self.new_app()
        app.button(key="start_job").click().run()
        self.assertEqual(app.error[0].value, "请先填写本地视频路径。")
        self.assertFalse(app.button(key="start_job").disabled)
        self.switch(app, "en")
        self.assertFalse(app.error)
        app.button(key="start_job").click().run()
        self.assertEqual(app.error[0].value, "Enter a local video path first.")
        self.segment(app, "job_mode").set_value("burn_only").run()
        app.button(key="start_job").click().run()
        self.assertEqual([item.value for item in app.error],
                         ["Enter a local video path first.", "Enter the path to your SRT file."])

    def test_uploaded_video_survives_language_round_trip(self):
        app = self.new_app()
        self.segment(app, "input_source").set_value("upload").run()
        video_bytes = b"uploaded-video-content"
        app.file_uploader(key="uploaded_video").set_value(
            ("sample.mp4", video_bytes, "video/mp4")
        ).run()
        for language in ["en", "zh"]:
            self.switch(app, language)
            uploaded = app.file_uploader(key="uploaded_video").value
            self.assertEqual(uploaded.name, "sample.mp4")
            self.assertEqual(uploaded.getvalue(), video_bytes)

    def test_browse_fills_output_directory(self):
        app = self.new_app()
        with patch("tkinter.Tk"), patch("tkinter.filedialog.askdirectory", return_value="D:/new-output-folder"):
            app.button(key="browse_output_directory").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.text_input(key="output_dir").value, "D:/new-output-folder")
        with patch("tkinter.Tk", side_effect=RuntimeError("no display")):
            app.button(key="browse_output_directory").click().run()
        self.assertEqual(app.error[0].value, "当前环境无法打开文件夹选择窗口，请直接填写路径。")
        self.assertEqual(app.text_input(key="output_dir").value, "D:/new-output-folder")

    def test_completed_job_is_preserved_without_rerunning_pipeline(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            video = folder / "example.mp4"
            subtitle = folder / "example.srt"
            video.write_bytes(b"test-video")
            subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n", encoding="utf-8")

            def complete_job(config, log_hook=None, progress_hook=None):
                self.assertEqual(config.source_language, "ja")
                self.assertEqual(config.target_language, "en")
                self.assertEqual(config.style.outline, 3)
                log_hook("working")
                progress_hook({"stage": "done", "percent": 100, "detail": "Video output ready"})
                return SubtitleJobResult(str(video), str(subtitle), [], True)

            with patch("subtitle_pipeline.run_subtitle_job", side_effect=complete_job) as run_job:
                app = self.new_app()
                app.text_input(key="local_video_path").set_value(str(video))
                app.text_input(key="output_dir").set_value(directory)
                app.selectbox(key="source_language").set_value("ja")
                app.selectbox(key="target_language").set_value("en")
                self.segment(app, "ui_style_preset").set_value("Thick Outline")
                app.button(key="start_job").click().run()
                self.assertFalse(app.exception)
                result = dict(app.session_state.job_result)
                self.assertIn("已完成", status_text(app))
                self.assertIn("用时", status_text(app))
                self.assertFalse(app.button(key="start_job").disabled)
                self.switch(app, "en")
                self.assertIn("Completed", status_text(app))
                self.assertEqual(app.session_state.job_result, result)
                self.assertEqual([item.proto.label for item in app.get("download_button")],
                                 ["Download video", "Download subtitles"])
                self.switch(app, "zh")
                self.assertEqual([item.proto.label for item in app.get("download_button")],
                                 ["下载视频", "下载字幕"])
                run_job.assert_called_once()
                # The new subtitles are ready to be edited and burned again.
                self.segment(app, "job_mode").set_value("burn_only").run()
                self.assertEqual(app.text_input(key="external_srt_path").value, str(subtitle))

    def test_failures_unlock_the_form_and_explain_the_problem(self):
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "example.mp4"
            subtitle = Path(directory) / "example.srt"
            video.write_bytes(b"test-video")
            subtitle.write_text("", encoding="utf-8")
            missing_key = "Missing DEEPSEEK_API_KEY. Configure it in the local .env file."

            def fail_rendering(config, log_hook=None, progress_hook=None):
                progress_hook({"stage": "failed", "percent": 72, "detail": "ffmpeg"})
                return SubtitleJobResult(None, str(subtitle), [], False, "FFmpeg could not render the video.")

            def fail_translation(config, log_hook=None, progress_hook=None):
                progress_hook({"stage": "failed", "percent": 35, "detail": "network"})
                return SubtitleJobResult(None, None, [], False,
                                         "Could not reach DeepSeek. Check the network and try again.")

            cases = [
                (ValueError(missing_key), "缺少 DEEPSEEK_API_KEY，请在本地 .env 文件中配置。", "未能开始", None),
                (fail_translation, "连接不上 DeepSeek，请检查网络后重试。", "翻译字幕时失败", "已完成的部分已经保存"),
                (fail_rendering, "FFmpeg 没有成功生成视频。", "生成视频时失败", "字幕文件已经生成"),
            ]
            for side_effect, error, status, advice in cases:
                with patch("subtitle_pipeline.run_subtitle_job", side_effect=side_effect):
                    app = self.new_app()
                    app.text_input(key="local_video_path").set_value(str(video))
                    app.text_input(key="output_dir").set_value(directory)
                    app.button(key="start_job").click().run()
                self.assertFalse(app.exception)
                self.assertEqual(app.error[0].value, error)
                self.assertIn(status, status_text(app))
                self.assertFalse(app.button(key="start_job").disabled)
                for text in ("字幕文件已经生成", "已完成的部分已经保存"):
                    self.assertEqual(any(text in item.value for item in app.caption), text == advice, text)

    def test_result_can_be_burned_again_with_another_style(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            video, output, subtitle = (folder / name for name in ("a.mp4", "a_zh_burn.mp4", "a_zh.srt"))
            for file in (video, output, subtitle):
                file.write_bytes(b"content")
            jobs = []

            def job(config, log_hook=None, progress_hook=None):
                jobs.append(config)
                failed = len(jobs) == 2
                progress_hook({"stage": "failed" if failed else "done", "percent": 70 if failed else 100})
                if failed:
                    return SubtitleJobResult(None, None, [], False, "FFmpeg could not render the video.")
                return SubtitleJobResult(config.output_video or str(output), str(subtitle), [], True)

            with patch("subtitle_pipeline.run_subtitle_job", side_effect=job):
                app = self.new_app()
                app.text_input(key="local_video_path").set_value(str(video))
                app.text_input(key="output_dir").set_value(directory)
                app.button(key="start_job").click().run()
                self.segment(app, "ui_style_preset").set_value("YouTube").run()
                app.text_input(key="local_video_path").set_value("D:/another.mp4").run()
                for _ in range(2):  # still offered after the first attempt fails
                    app.button(key="reburn_job").click().run()
                    self.assertFalse(app.exception)
            self.assertIsNone(jobs[0].external_srt)
            for config in jobs[1:]:
                self.assertEqual((config.input_video, config.external_srt, config.output_video),
                                 (str(video), str(subtitle), str(output)))
                self.assertEqual(config.style.effect, "box")
            self.assertIn("已完成", status_text(app))
            self.assertEqual(self.segment(app, "job_mode").value, "full")
            subtitle.unlink()
            app.run()
            self.assertNotIn("reburn_job", [button.key for button in app.button])

    def edit_table(self, app, edited=None, added=(), deleted=()):
        """Rerun the page with the message the browser sends after an edit; it always lists all edits."""
        states = app._tree.get_widget_states()
        changes = {"edited_rows": edited or {}, "added_rows": list(added), "deleted_rows": list(deleted)}
        states.widgets.append(WidgetState(id=app.dataframe[0].proto.id, string_value=json.dumps(changes)))
        app._run(states)
        self.assertFalse(app.exception)

    def test_subtitles_are_edited_on_the_page(self):
        with tempfile.TemporaryDirectory() as directory:
            subtitle = Path(directory) / "edited.srt"
            original = ("1\n00:00:00,000 --> 00:00:01,000\nHello\n你好\n\n"
                        "2\n00:00:01,000 --> 00:00:02,000\nBye\n再见\n\n").encode("gbk")
            subtitle.write_bytes(original)
            app = self.new_app()
            self.assertFalse(app.dataframe)
            self.segment(app, "job_mode").set_value("burn_only").run()
            app.text_input(key="external_srt_path").set_value(str(subtitle)).run()
            self.assertEqual(list(app.dataframe[0].value.columns), ["start", "end", "source", "text"])
            self.assertTrue(app.button(key="restore_subtitles").disabled)
            self.assertEqual(subtitle.read_bytes(), original)

            # The preview shows the two languages of this file, with a smaller original line.
            self.assertEqual(re.findall(r";--size:(\d+)", preview(app)), ["20", "15"])
            self.assertIn("Welcome back", preview(app))
            self.segment(app, "ui_source_size").set_value("same").run()
            self.assertEqual(re.findall(r";--size:(\d+)", preview(app)), ["20"])

            self.edit_table(app, {"1": {"text": "拜拜"}}, [{"start": "0:03", "end": "0:04", "text": "完"}])
            self.assertEqual(subtitle.read_text(encoding="utf-8"),
                             "1\n00:00:00,000 --> 00:00:01,000\nHello\n你好\n\n"
                             "2\n00:00:01,000 --> 00:00:02,000\nBye\n拜拜\n\n"
                             "3\n00:00:03,000 --> 00:00:04,000\n完\n\n")
            saved = subtitle.read_bytes()
            self.edit_table(app, {"1": {"text": "拜拜", "end": "00:00:00,500"}})
            self.assertEqual(app.error[0].value, "未保存。 这条字幕的结束时间要晚于开始时间：Bye")
            self.assertEqual(subtitle.read_bytes(), saved)
            self.edit_table(app, added=[{"text": "完"}])
            self.assertEqual(app.error[0].value, "未保存。 这条字幕需要填写开始和结束时间，例如 00:01:02,500：完")
            app.button(key="start_job").click()
            self.edit_table(app, {"1": {"text": "拜拜", "end": "00:00:00,500"}})
            self.assertIn("字幕表格里有一处时间需要先改正。", [item.value for item in app.error])

            self.switch(app, "en")  # a new table, which starts from the saved file
            self.assertEqual(list(app.dataframe[0].value["text"]), ["你好", "拜拜", "完"])
            app.button(key="restore_subtitles").click().run()
            self.assertEqual(subtitle.read_bytes(), original)
            self.assertEqual(list(app.dataframe[0].value["text"]), ["你好", "再见"])

            # Changes made in another program are shown, too.
            subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nOnly one line\n", encoding="utf-8")
            app.run()
            self.assertEqual(list(app.dataframe[0].value.columns), ["start", "end", "text"])
            subtitle.write_text("nothing", encoding="utf-8")
            app.run()
            self.assertFalse(app.dataframe)

    def start_burning(self, directory):
        """Open the page, fill in a burn-only job and start it."""
        video, subtitle = Path(directory) / "a.mp4", Path(directory) / "a.srt"
        video.write_bytes(b"content")
        subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n", encoding="utf-8")
        app = self.new_app()
        self.segment(app, "job_mode").set_value("burn_only").run()
        app.text_input(key="local_video_path").set_value(str(video))
        app.text_input(key="external_srt_path").set_value(str(subtitle))
        app.text_input(key="output_dir").set_value(directory)
        app.button(key="start_job").click().run()
        return app

    def test_job_starts_over_when_something_else_reruns_the_page(self):
        calls = []

        def job(config, log_hook=None, progress_hook=None):
            calls.append(config)
            log_hook(f"attempt {len(calls)}")
            if len(calls) == 1:
                raise RerunException(RerunData())  # how Streamlit interrupts a running script
            return SubtitleJobResult(config.input_video, config.external_srt, [], True)

        with tempfile.TemporaryDirectory() as directory, patch("subtitle_pipeline.run_subtitle_job", side_effect=job):
            app = self.start_burning(directory)
            self.assertEqual(len(calls), 2)
            self.assertTrue(app.session_state.job_result["success"])
            self.assertEqual(app.session_state.job_logs, ["attempt 2"])
            self.assertFalse(app.button(key="start_job").disabled)

    def test_stopped_job_does_not_start_again(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch("subtitle_pipeline.run_subtitle_job", side_effect=StopException()) as job:
            app = self.start_burning(directory)
            self.assertTrue(app.button(key="start_job").disabled)
            app.button(key="stop_job").click().run()
            app.run()
            job.assert_called_once()
            self.assertFalse(app.button(key="start_job").disabled)
            self.assertIn("已停止", status_text(app))

    def test_soft_subtitles_can_be_updated_after_editing(self):
        with tempfile.TemporaryDirectory() as directory:
            video, output, subtitle = (Path(directory) / name for name in ("a.mp4", "a_ja.mkv", "a_ja.srt"))
            for file in (video, output, subtitle):
                file.write_bytes(b"content")
            result = SubtitleJobResult(str(output), str(subtitle), [], True)
            with patch("subtitle_pipeline.run_subtitle_job", return_value=result) as job:
                app = self.new_app()
                app.text_input(key="local_video_path").set_value(str(video))
                app.selectbox(key="target_language").set_value("ja")
                self.segment(app, "render_mode").set_value("soft")
                app.button(key="start_job").click().run()
                self.segment(app, "render_mode").set_value("burned")
                app.selectbox(key="target_language").set_value("ko").run()
                self.assertEqual(app.button(key="reburn_job").label, "更新视频")
                app.button(key="reburn_job").click().run()
            config = job.call_args.args[0]
            self.assertEqual((config.render_mode, config.target_language, config.output_video, config.external_srt),
                             ("soft", "ja", str(output), str(subtitle)))

    def test_interrupted_progress_retranslates_from_original_details(self):
        app = self.new_app()
        app.session_state.job_progress = 35
        app.session_state.job_progress_stage = "translate"
        app.session_state.job_progress_detail = "Batch 1/3"
        app.run()
        self.assertIn("已停止", status_text(app))
        self.assertIn("翻译批次 1/3", status_text(app))
        self.switch(app, "en")
        self.assertIn("Stopped", status_text(app))
        self.assertIn("Batch 1/3", status_text(app))
        self.assertEqual(app.session_state.job_progress_detail, "Batch 1/3")

    def test_preview_follows_style_and_languages(self):
        app = self.new_app()
        self.assertIn("--size:20;--margin:30;", preview(app))
        self.assertIn("--fill:#FFFFFF", preview(app))
        self.segment(app, "ui_style_preset").set_value("Classic Yellow").run()
        self.assertIn("--margin:25;", preview(app))
        self.assertIn("--fill:#FFFF00", preview(app))
        app.slider(key="ui_font_size").set_value(30).run()
        self.assertIn("--size:30", preview(app))
        self.assertEqual(self.segment(app, "ui_style_preset").value, "Custom")
        self.segment(app, "subtitle_mode").set_value("bilingual").run()
        self.assertEqual(preview(app).count("<span"), 2)
        app.selectbox(key="source_language").set_value("zh").run()
        self.assertEqual(preview(app).count("<span"), 1)
        app.selectbox(key="ui_font_preset").set_value("Custom").run()
        app.text_input(key="custom_font_name").set_value("x'\"><script>").run()
        self.assertNotIn("<script", preview(app))
        self.segment(app, "render_mode").set_value("soft").run()
        self.assertTrue(app.slider(key="ui_font_size").disabled)
        self.assertEqual(app.session_state.ui_font_size, 30)

    def test_presets_set_the_whole_look_and_follow_orientation(self):
        app = self.new_app()
        self.assertEqual(self.segment(app, "ui_style_preset").options,
                         ["自定义", "Netflix", "YouTube", "TikTok", "粗描边", "经典黄字"])
        app.selectbox(key="ui_font_preset").set_value("SimHei").run()
        self.segment(app, "ui_style_preset").set_value("YouTube").run()
        self.assertIn("vt-box", preview(app))
        self.assertEqual(app.color_picker(key="ui_outline_color").label, "底框")
        self.segment(app, "ui_style_preset").set_value("TikTok").run()
        self.assertIn("vt-outline vt-bold", preview(app))
        self.assertIn("--size:20;--margin:30;", preview(app))
        # A new orientation re-applies the preset instead of turning it into Custom.
        self.segment(app, "ui_orientation").set_value("portrait").run()
        self.assertIn("--size:15;--margin:100;", preview(app))
        self.assertEqual(self.segment(app, "ui_style_preset").value, "TikTok")
        # The font depends on the subtitle language, so presets leave it alone.
        self.assertEqual(app.selectbox(key="ui_font_preset").value, "SimHei")
        self.segment(app, "ui_effect").set_value("shadow").run()
        self.assertIn("vt-shadow", preview(app))
        self.assertEqual(self.segment(app, "ui_style_preset").value, "Custom")

    def test_stylesheet_is_not_stripped_by_the_html_sanitizer(self):
        # Streamlit drops a style element whose text looks like it contains a tag.
        self.assertNotIn("<", (ROOT / "assets" / "ui.css").read_text(encoding="utf-8"))

    def test_user_values_and_unknown_diagnostics_are_preserved(self):
        path = r"D:\English\视频 {final}.mp4"
        self.assertEqual(translate("Local video file not found: {path}", "zh", path=path),
                         f"找不到本地视频文件：{path}")
        diagnostic = "FFmpeg: unsupported codec xyz"
        self.assertEqual(translate_detail(diagnostic, "zh"), diagnostic)
        self.assertEqual(translate_detail("Target language: English", "zh"), "目标语言：英语")


if __name__ == "__main__":
    unittest.main()
