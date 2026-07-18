import re
import unittest
from pathlib import Path


STYLES_PATH = Path(__file__).resolve().parents[1] / "static" / "react-app.css"


class ResponsiveStylesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.styles = STYLES_PATH.read_text(encoding="utf-8")

    def test_card_and_typography_tokens_are_defined(self):
        self.assertIn("--radius: 8px", self.styles)
        self.assertIn("--accent:", self.styles)
        self.assertIn("--coral:", self.styles)
        self.assertIn("font-family:", self.styles)

    def test_existing_palette_is_preserved(self):
        for token in (
            "--canvas: #f5f7fb",
            "--ink: #1f2937",
            "--muted: #657282",
            "--line: #d8dee8",
            "--accent: #1687ff",
            "--accent-dark: #0d74e8",
            "--coral: #ff5a70",
        ):
            self.assertIn(token, self.styles)

    def test_direction_and_station_filters_use_blue_without_yellow(self):
        self.assertIn(".query-heading strong svg { flex: 0 0 auto; color: var(--accent); }", self.styles)
        self.assertIn(".station-filters { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 12px", self.styles)
        self.assertIn("padding: 0; border: 0; background: transparent", self.styles)
        self.assertIn(".station-filter-group { min-width: 0; padding: 11px 12px 9px; border: 1px solid var(--line-strong)", self.styles)
        self.assertIn(".apply-stations { grid-column: 1 / -1; min-height: 38px", self.styles)
        for token in ("--gold", "#fff8df", "#e9cd78", "#fff1bf", "#ead7a9"):
            self.assertNotIn(token, self.styles)

    def test_required_responsive_breakpoints_exist(self):
        for width in (1000, 720, 520, 380):
            self.assertIn(f"@media (max-width: {width}px)", self.styles)

    def test_route_cards_have_stable_responsive_tracks(self):
        self.assertIn(".route-card-main", self.styles)
        self.assertIn("grid-template-columns:", self.styles)
        self.assertIn(".admin-table td::before", self.styles)

    def test_route_map_has_weighted_bounded_endpoints(self):
        self.assertIn(".stop-row.is-first .stop-track::after { top: 50%; }", self.styles)
        self.assertIn(".stop-row.is-last .stop-track::after { bottom: 50%; }", self.styles)
        self.assertIn(".stop-row.is-endpoint .stop-track i", self.styles)
        self.assertIn("width: 16px", self.styles)

    def test_phone_layout_stacks_search_and_route_segments(self):
        self.assertIn(
            ".search-main-fields, .search-form.is-results .search-main-fields { grid-template-columns: minmax(0, 1fr)",
            self.styles,
        )
        self.assertIn(".swap-button svg { transform: rotate(90deg)", self.styles)
        self.assertIn(".leg-summary { display: grid; grid-template-columns: minmax(0, 1fr) auto", self.styles)
        self.assertIn("env(safe-area-inset-bottom)", self.styles)
        self.assertIn("-webkit-overflow-scrolling: touch", self.styles)

    def test_home_and_results_city_fields_share_search_surface_alignment(self):
        self.assertIn(".home-layout { width: min(1120px", self.styles)
        self.assertIn(".search-surface { padding: 26px", self.styles)
        self.assertIn(".results-query-bar { position: relative; width: min(1120px, 100%); margin-inline: auto; padding: 26px", self.styles)
        self.assertIn(".results-query-bar { padding: 18px; }", self.styles)
        self.assertIn(".results-query-bar { padding: 14px; border-inline: 0; border-radius: 0; }", self.styles)

    def test_interactions_respect_reduced_motion(self):
        self.assertIn(".route-overview-button", self.styles)
        self.assertIn(".scan-progress", self.styles)
        self.assertIn("@media (prefers-reduced-motion: reduce)", self.styles)

    def test_typography_has_no_negative_letter_spacing(self):
        self.assertIsNone(re.search(r"letter-spacing\s*:\s*-", self.styles))


if __name__ == "__main__":
    unittest.main()
