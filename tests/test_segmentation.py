"""Speech becomes whole sentences, and sentences become readable, well-timed subtitles."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from segmentation import (
    MIN_CUE_SECONDS, divide_text, guess_language, merge_into_sentences, smooth_timing, split_sentence, text_width,
)


def words(text, start=0.0, step=0.4):
    """One timed word per space-separated piece; "_" is a silence as long as a word."""
    result = []
    for index, piece in enumerate(text.split(" ")):
        if piece != "_":
            result.append({"word": f" {piece}", "start": start + index * step, "end": start + (index + 1) * step})
    return result


def segment(items):
    return {"start": items[0]["start"], "end": items[-1]["end"],
            "text": "".join(item["word"] for item in items), "words": items}


class SentenceTests(unittest.TestCase):
    def texts(self, *segments, language="en"):
        return [sentence["text"] for sentence in merge_into_sentences(list(segments), language)]

    def test_sentences_cut_by_whisper_are_put_back_together(self):
        spoken = words("We moved here because the schools are better. It was a hard choice to make.")
        self.assertEqual(
            self.texts(segment(spoken[:4]), segment(spoken[4:10]), segment(spoken[10:])),
            ["We moved here because the schools are better.", "It was a hard choice to make."])

    def test_abbreviations_and_numbers_do_not_end_a_sentence(self):
        text = "Dr. Smith grew sales by 3. 5 percent in the U.S. market last year."
        self.assertEqual(self.texts(segment(words(text))), [text])

    def test_a_long_pause_ends_a_sentence_without_punctuation(self):
        self.assertEqual(self.texts(segment(words("so that was the plan _ _ _ _ and then it rained all day"))),
                         ["so that was the plan", "and then it rained all day"])

    def test_endless_speech_is_divided(self):
        sentences = self.texts(segment(words("and so we went on and on " * 30)))
        self.assertGreater(len(sentences), 3)
        self.assertTrue(all(text_width(sentence) <= 170 for sentence in sentences))

    def test_chinese_without_punctuation_keeps_its_clauses_apart(self):
        spoken = [{"word": char, "start": i * 0.2, "end": (i + 1) * 0.2} for i, char in enumerate("今天天气很好我们去公园")]
        self.assertEqual(self.texts(segment(spoken[:6]), segment(spoken[6:]), language="zh"), ["今天天气很好 我们去公园"])

    def test_segments_without_word_times_are_kept(self):
        plain = {"start": 0.0, "end": 2.0, "text": " Hello there", "words": []}
        self.assertEqual(self.texts(plain, segment(words("And welcome back.")))[0].strip(), "Hello there")


class DividingTests(unittest.TestCase):
    def test_lines_break_at_punctuation_rather_than_inside_phrases(self):
        cases = [
            ("zh", "我们搬到这里是因为学校更好，不过当时做这个决定并不容易。",
             ["我们搬到这里是因为学校更好，", "不过当时做这个决定并不容易。"]),
            ("en", "We moved here because the schools are better, but it was not an easy choice.",
             ["We moved here because the schools are better,", "but it was not an easy choice."]),
        ]
        for language, text, expected in cases:
            self.assertEqual(divide_text(text, language, 46, seconds=6), expected)

    def test_lines_shown_together_are_few_and_even(self):
        lines = divide_text("The new method, which our team developed over the past three years, "
                            "turns out to work far better than expected.", "en", 58)
        self.assertEqual(len(lines), 2)
        self.assertLess(abs(len(lines[0]) - len(lines[1])), 15)

    def test_nothing_is_lost_and_punctuation_never_starts_a_line(self):
        url = "https://example.com/" + "x" * 60
        for text in (url, f"Read more about all of this at {url}", f"{url} {url} and then some more words here"):
            self.assertEqual(" ".join(divide_text(text, "en", 46, seconds=3)), text)
        for length in range(18, 30):
            text = "あ" * length + "、" + "い" * 20 + "。"
            lines = divide_text(text, "ja", 44, seconds=6)
            self.assertEqual("".join(lines), text)
            self.assertFalse([line for line in lines if line[0] in "、。"], text)

    def test_languages_are_told_apart_by_script(self):
        for text, language in (("学校です", "ja"), ("学校", "zh"), ("학교", "ko"), ("school 3", "en")):
            self.assertEqual(guess_language(text), language)


class TimingTests(unittest.TestCase):
    SENTENCE = {"start": 1.0, "end": 9.0, "words": words(
        "We moved here because the schools are better, but it was not an easy choice to make then.", 1.0, 8 / 18)}

    def test_translation_and_source_change_together(self):
        cues = split_sentence(
            self.SENTENCE, "我们搬到这里是因为学校更好，不过当时做这个决定并不容易。", "zh")
        self.assertEqual([cue["source_text"] for cue in cues],
                         ["We moved here because the schools are better,", "but it was not an easy choice to make then."])
        self.assertEqual((cues[0]["start"], cues[-1]["end"]), (1.0, 9.0))
        self.assertLessEqual(cues[0]["end"], cues[1]["start"])

    def test_subtitles_stay_long_enough_without_overlapping(self):
        cues = smooth_timing([
            {"start": 0.0, "end": 0.3, "text": "Yes."}, {"start": 4.0, "end": 4.2, "text": "No."},
            {"start": 4.6, "end": 7.0, "text": "Maybe later."},
        ])
        self.assertGreaterEqual(cues[0]["end"], MIN_CUE_SECONDS)
        self.assertEqual(cues[1]["end"], 4.6)
        self.assertGreaterEqual(cues[2]["end"], 7.0)


if __name__ == "__main__":
    unittest.main()
