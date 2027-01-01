"""SRT files survive reading, editing in the page's table and preparing for FFmpeg."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from srt_file import Cue, format_srt, is_bilingual, parse_srt, parse_time, prepare_for_burning, read_subtitle_text
from subtitle_table import apply_changes, cues_from_rows, rows_from_cues

SRT = "1\n00:00:00,000 --> 00:00:02,000\n欢迎回到本频道\n"
BILINGUAL = [Cue(0, 2, "Welcome back.\n欢迎回来。"), Cue(2, 4.5, "Let's start.\n我们开始吧。"), Cue(5, 6, "好。")]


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

    def test_written_subtitles_are_read_back(self):
        self.assertEqual(parse_srt(format_srt(BILINGUAL)), BILINGUAL)

    def test_untidy_files_are_understood(self):
        text = ("7\r\n0:00:01.5 --> 00:00:02,25 X1:10\r\nin 1984\r\n1985\r\n\r\n\r\n"
                "00:00:03,000 --> 00:00:04,000\r\n\r\n9\r\n01:00:05,000 --> 01:00:06,000\r\nlast")
        self.assertEqual(parse_srt(text), [Cue(1.5, 2.25, "in 1984\n1985"), Cue(3, 4, ""), Cue(3605, 3606, "last")])

    def test_times_typed_by_hand(self):
        for text, seconds in (("00:01:02,500", 62.5), ("1:02.5", 62.5), (" 01：02 ", 62.0), ("2:00:00", 7200.0)):
            self.assertEqual(parse_time(text), seconds, text)
        for text in ("", "abc", "12", "00:75", "1:2:3:4"):
            self.assertIsNone(parse_time(text), text)

    def test_bilingual_files_are_recognised(self):
        self.assertTrue(is_bilingual(BILINGUAL[:2] * 3 + BILINGUAL[2:]))
        self.assertFalse(is_bilingual([Cue(0, 2, "one long sentence\nin two lines"), Cue(2, 4, "short")]))
        self.assertFalse(is_bilingual([]))


class BurningTests(unittest.TestCase):
    def test_long_lines_are_broken_between_words(self):
        text = "我们搬到这里是因为学校更好，不过当时做这个决定并不容易。"
        cue, = parse_srt(prepare_for_burning([Cue(0, 4, text)], 40, 1.0, 20))
        self.assertEqual(cue.text.split("\n"), ["我们搬到这里是因为学校更好，", "不过当时做这个决定并不容易。"])

    def test_only_the_original_line_is_smaller(self):
        bilingual, single = parse_srt(prepare_for_burning([BILINGUAL[0], BILINGUAL[2]], 60, 0.75, 20))
        self.assertEqual(bilingual.text, '<font size="15">Welcome back.</font>\n欢迎回来。')
        self.assertEqual(single.text, "好。")

    def test_lines_with_formatting_are_left_alone(self):
        text = "<i>" + "a word " * 20 + "</i>"
        cue, = parse_srt(prepare_for_burning([Cue(0, 4, text)], 40, 1.0, 20))
        self.assertEqual(cue.text, text)


class SubtitleTableTests(unittest.TestCase):
    def test_unchanged_table_gives_the_same_subtitles(self):
        multiline = [Cue(0, 2, "first\nsecond")]
        for cues, bilingual in ((BILINGUAL, True), (multiline, False)):
            self.assertEqual(cues_from_rows(rows_from_cues(cues, bilingual)), cues)

    def test_edits_deletions_and_additions(self):
        rows = rows_from_cues(BILINGUAL, bilingual=True)
        changed = apply_changes(rows, {
            "edited_rows": {0: {"text": "欢迎回到频道。"}, 2: {"end": "0:07"}}, "deleted_rows": [1],
            "added_rows": [{"start": "00:03", "end": "00:04", "text": "新的一句"}, {"start": None, "text": None}],
        })
        self.assertEqual(cues_from_rows(changed), [
            Cue(0, 2, "Welcome back.\n欢迎回到频道。"), Cue(3, 4, "新的一句"), Cue(5, 7, "好。")])

    def test_problems_name_the_subtitle(self):
        row = {"start": "00:02", "end": "00:01", "text": "你好"}
        for changes, message in (({}, "ends before it starts: 你好"), ({"end": "soon"}, "needs a start and end time .*: 你好"),
                                 ({"end": None}, "needs a start and end time .*: 你好"), ({"text": ""}, "contains no subtitles")):
            with self.assertRaisesRegex(ValueError, message):
                cues_from_rows([{**row, **changes}])


if __name__ == "__main__":
    unittest.main()
