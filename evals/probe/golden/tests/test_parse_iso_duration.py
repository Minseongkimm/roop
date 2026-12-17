import unittest

from src.durations import parse_iso_duration


class TestParseIsoDuration(unittest.TestCase):
    def test_valid_values(self) -> None:
        self.assertEqual(parse_iso_duration("PT1H30M"), 5400)
        self.assertEqual(parse_iso_duration("P1DT12H"), 129600)
        self.assertEqual(parse_iso_duration("P2W"), 1209600)
        self.assertEqual(parse_iso_duration("PT0S"), 0)
        self.assertEqual(parse_iso_duration("PT10M"), 600)
        self.assertEqual(parse_iso_duration("P1D"), 86400)
        self.assertEqual(parse_iso_duration("P3DT4H5M6S"), 3 * 86400 + 4 * 3600 + 5 * 60 + 6)

    def test_fractional_seconds_only(self) -> None:
        self.assertEqual(parse_iso_duration("PT1.5S"), 1.5)
        self.assertIsInstance(parse_iso_duration("PT1.5S"), float)
        self.assertEqual(parse_iso_duration("PT5M30.5S"), 330.5)
        self.assertEqual(parse_iso_duration("PT2S"), 2)
        self.assertIsInstance(parse_iso_duration("PT2S"), int)

    def test_invalid_values(self) -> None:
        bad = [
            "", "P", "PT", "P1DT", "1H", "PT1H2D", "PT30M1H", "P1W2D", "P1Y", "P1M", "pt1h", " PT1H",
            "PT1.5H", "PT-1S", "PT1S1S", "P1.5D", "P1DT1D", "PT1H ", "PTS", "P2WT1H",
        ]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_iso_duration(text)

    def test_non_string(self) -> None:
        for value in (None, 5, b"PT1S"):
            with self.assertRaises(TypeError):
                parse_iso_duration(value)


if __name__ == "__main__":
    unittest.main()
