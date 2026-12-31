import unittest
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date, timedelta

from generate_profile_cards import (LEVELS, THEMES, CARD_THEME, draw_calendar, draw_dashboard,
                                    draw_public_stats, draw_streak_card, normalize, streaks,
                                    streak_details, snake_overlay)


def sample(counts, start=date(2026, 12, 26)):
    return {
        "totalContributions": sum(counts),
        "weeks": [{"contributionDays": [
            {"date": (start + timedelta(days=i)).isoformat(), "contributionCount": n,
             "contributionLevel": LEVELS[min(n, 4)]} for i, n in enumerate(counts)
        ]}],
    }


class CalendarTests(unittest.TestCase):
    def test_dates_and_total(self):
        calendar = sample([0, 1, 2, 3, 0, 4])
        days = normalize(calendar)
        self.assertEqual(days[3][0], date(2026, 12, 29))
        self.assertEqual(sum(n for _, n, _ in days), 10)
        self.assertEqual(streaks(days), (1, 3))
        for theme in THEMES.values():
            output = draw_calendar(calendar, days, theme)
            tree = ET.fromstring(output)
            ns = {"s": "http://www.w3.org/2000/svg"}
            cells = {node.find("s:title", ns).text: node for node in tree.findall(".//s:rect", ns)
                     if node.find("s:title", ns) is not None}
            self.assertEqual(len(cells), 6)
            self.assertIn("2026-12-29: 3 contributions", cells)
            self.assertEqual(cells["2026-12-29: 3 contributions"].attrib["fill"], theme["palette"][3])
            self.assertEqual(cells["2026-12-30: 0 contributions"].attrib["fill"], theme["palette"][0])
            self.assertIn("10 contributions", tree.attrib["aria-label"])

    def test_current_streak_when_today_empty(self):
        self.assertEqual(streaks(normalize(sample([2, 3, 0]))), (2, 2))
        self.assertEqual(streaks(normalize(sample([2, 0, 0]))), (0, 1))
        self.assertEqual(streaks(normalize(sample([0, 0]))), (0, 0))

    def test_missing_date_rejected(self):
        calendar = sample([1, 0, 2])
        calendar["weeks"][0]["contributionDays"].pop(1)
        with self.assertRaises(ValueError):
            normalize(calendar)

    def test_wrong_total_rejected(self):
        calendar = sample([1, 2, 3])
        calendar["totalContributions"] = 999
        with self.assertRaises(ValueError):
            normalize(calendar)

    def test_year_boundary_and_full_calendar(self):
        calendar = sample([i % 5 for i in range(366)], date(2025, 12, 31))
        days = normalize(calendar)
        self.assertEqual(days[-1][0], date(2026, 12, 31))
        for theme in THEMES.values():
            tree = ET.fromstring(draw_calendar(calendar, days, theme))
            ns = {"s": "http://www.w3.org/2000/svg"}
            cells = [node for node in tree.findall(".//s:rect", ns) if node.find("s:title", ns) is not None]
            self.assertEqual(len(cells), 366)
            self.assertTrue(all(float(c.attrib["x"]) + float(c.attrib["width"]) < 1060 for c in cells))

    def test_stats_svg(self):
        for theme in THEMES.values():
            svg = draw_public_stats((3, 5, Counter({"C++": 20, "Python": 80})), theme)
            ET.fromstring(svg)
            self.assertIn("80.0%", svg)
            self.assertIn("20.0%", svg)
            ET.fromstring(draw_public_stats((0, 0, Counter()), theme))

    def test_original_streak_card_and_dates(self):
        calendar = sample([0, 1, 2, 3, 4, 4])
        days = normalize(calendar)
        self.assertEqual(streak_details(days), (5, (date(2026, 12, 27), date(2026, 12, 31)),
                                                5, (date(2026, 12, 27), date(2026, 12, 31))))
        for theme in THEMES.values():
            output = draw_streak_card(calendar, days, theme)
            tree = ET.fromstring(output)
            self.assertIn('Total Contributions', output)
            self.assertIn('Current Streak', output)
            self.assertIn('Longest Streak', output)
            self.assertIn('Dec 27 - Dec 31', output)
            self.assertIsNotNone(tree.find('.//{http://www.w3.org/2000/svg}circle'))

    def test_snake_only_animates_on_empty_dates(self):
        empty = {(col, 3) for col in range(12)} | {(20, 5)}
        output = snake_overlay(empty, 10, 23, 19, 15)
        tree = ET.fromstring(output)
        for animation in tree.findall('.//animateTransform'):
            for point in animation.attrib['values'].split(';'):
                x, y = map(int, point.split())
                self.assertIn(((x - 10) // 19, (y - 23) // 19), empty)
        self.assertEqual(len(tree.findall('.//animateTransform')), 4)
        self.assertEqual(snake_overlay({(0, 0), (2, 0)}, 10, 23, 19, 15), '')

    def test_dashboard_card_order_and_verified_totals(self):
        calendar = sample([0] * 360 + [32, 35, 3, 4, 1], date(2026, 1, 1))
        days = normalize(calendar)
        for theme in THEMES.values():
            output = draw_dashboard(calendar, days, (3, 5, Counter({'Python': 100})), theme)
            root = ET.fromstring(output)
            ns = {'s': 'http://www.w3.org/2000/svg'}
            cards = root.findall('./s:g/s:svg', ns)
            self.assertEqual(len(cards), 3)
            self.assertIn('current streak', cards[0].attrib['aria-label'])
            self.assertIn('repository statistics', cards[1].attrib['aria-label'])
            self.assertIn('2026-12-29: 3 contributions', output)
            self.assertEqual(int(cards[-1].attrib['y']) + int(cards[-1].attrib['height']), int(root.attrib['height']))

    def test_dashboard_panels_use_dark_colors_in_both_variants(self):
        calendar = sample([0, 1, 2, 3])
        days = normalize(calendar)
        ns = {'s': 'http://www.w3.org/2000/svg'}
        for theme in THEMES.values():
            root = ET.fromstring(draw_dashboard(calendar, days, (22, 81, Counter({'Python': 100})), theme))
            cards = root.findall('./s:g/s:svg', ns)
            self.assertEqual(cards[0].find('.//s:rect', ns).attrib['fill'], CARD_THEME['bg'])
            self.assertEqual(cards[1].find('.//s:rect', ns).attrib['fill'], CARD_THEME['bg'])
            for card in cards[:2]:
                self.assertTrue(any(t.attrib.get('fill') == CARD_THEME['fg'] for t in card.findall('.//s:text', ns)))


if __name__ == "__main__":
    unittest.main()
