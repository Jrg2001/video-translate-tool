"""The style sent to FFmpeg must match the chosen look on any frame shape."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from subtitle_pipeline import (
    DEFAULT_FONT_NAME, FONT_PRESETS, STYLE_PRESETS, SUBTITLE_EFFECTS,
    SubtitleJobConfig, SubtitlePipeline, SubtitleStyle,
)


def style_fields(**style):
    config = SubtitleJobConfig(
        input_video="clip.mp4", external_srt="clip.srt", style=SubtitleStyle(**style),
    )
    text = SubtitlePipeline(config)._subtitle_style_string()
    return dict(field.split("=", 1) for field in text.split(","))


class SubtitleStyleTests(unittest.TestCase):
    def test_each_effect_uses_its_own_colour_field(self):
        red = "&H000000FF"
        outline = style_fields(effect="outline", outline=3, outline_colour=red)
        self.assertEqual((outline["BorderStyle"], outline["OutlineColour"], outline["Outline"], outline["Shadow"]),
                         ("1", "&H000000FF", "3", "0"))
        shadow = style_fields(effect="shadow", outline=3, outline_colour=red)
        self.assertEqual((shadow["BorderStyle"], shadow["BackColour"], shadow["Shadow"]), ("1", "&H300000FF", "1.2"))
        box = style_fields(effect="box", outline=3, outline_colour=red)
        # &H40 is 25% transparent, so the box is 75% opaque.
        self.assertEqual((box["BorderStyle"], box["BackColour"], box["Outline"]), ("4", "&H400000FF", "0"))

    def test_canvas_matches_the_frame_shape(self):
        for portrait, shape in ((False, 16 / 9), (True, 9 / 16)):
            fields = style_fields(portrait=portrait)
            self.assertAlmostEqual(int(fields["PlayResX"]) / 288, shape, places=2)
            self.assertEqual(fields["MarginL"], fields["MarginR"])

    def test_invalid_values_fall_back_to_safe_defaults(self):
        fields = style_fields(effect="glow", font_name="  ", bold=True)
        self.assertEqual(fields["BorderStyle"], "1")
        self.assertEqual(fields["FontName"], DEFAULT_FONT_NAME)
        self.assertEqual(fields["Bold"], "1")

    def test_presets_are_complete_and_stay_on_screen(self):
        for name, preset in STYLE_PRESETS.items():
            if name == "Custom":
                continue
            self.assertEqual(
                set(preset),
                {"font_size", "margin_v", "portrait_margin_v", "effect", "outline",
                 "bold", "primary_colour", "outline_colour"}, name)
            self.assertIn(preset["effect"], SUBTITLE_EFFECTS, name)
            for margin in (preset["margin_v"], preset["portrait_margin_v"]):
                self.assertTrue(10 <= margin <= 240, name)

    def test_default_font_is_offered_in_the_interface(self):
        self.assertIn(DEFAULT_FONT_NAME, [label for label, _ in FONT_PRESETS])


if __name__ == "__main__":
    unittest.main()
