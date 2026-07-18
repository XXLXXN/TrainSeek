import re
import unittest
from pathlib import Path


STYLES_PATH = Path(__file__).resolve().parents[1] / "static" / "styles.css"


class ResponsiveStylesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.styles = STYLES_PATH.read_text(encoding="utf-8")

    def test_card_and_typography_tokens_are_defined(self):
        self.assertIn("--card-radius: 8px", self.styles)
        self.assertIn("--control-radius: 8px", self.styles)
        self.assertIn("--font-sans:", self.styles)
        self.assertIn("--blue: var(--accent)", self.styles)
        self.assertIn("--text: var(--ink)", self.styles)

    def test_required_responsive_breakpoints_exist(self):
        for width in (900, 620, 380):
            self.assertIn(f"@media (max-width: {width}px)", self.styles)

    def test_typography_has_no_negative_letter_spacing(self):
        self.assertIsNone(re.search(r"letter-spacing\s*:\s*-", self.styles))


if __name__ == "__main__":
    unittest.main()
