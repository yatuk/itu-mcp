"""Ninova attendance weeks that are not entered yet are marked ``not_entered`` (synthetic pages)."""

from __future__ import annotations

import unittest
from datetime import date

from ninova_mcp.parsing_attendance import apply_attendance_calendar, extract_attendance

BASE = "https://ninova.itu.edu.tr"
URL = f"{BASE}/Sinif/1.2/Yoklama"


def page(rows: list[list[str]], cell_title: str | None = None) -> str:
    title = f' title="{cell_title}"' if cell_title else ""
    body = "".join(
        "<tr>" + f"<td>{row[0]}</td>" + "".join(f"<td{title}>{cell}</td>" for cell in row[1:]) + "</tr>"
        for row in rows
    )
    return f"<html><body><table><tr><th>Hafta</th><th>Ders 1</th></tr>{body}</table></body></html>"


def flags(result: dict) -> list[bool]:
    return [week["not_entered"] for week in result["weeks"]]


class NotEnteredTests(unittest.TestCase):
    def test_trailing_zero_weeks_are_not_entered(self) -> None:
        result = extract_attendance(page([["1", "1 1"], ["2", "0 0"], ["3", "1 0"], ["4", "0 0"], ["5", "0 0"]]), URL, BASE)
        self.assertEqual(flags(result), [False, False, False, True, True])
        # The existing counts are unchanged: zeros of unrecorded weeks stay unmarked_or_absent.
        self.assertEqual(result["weeks"][3]["status"], "unmarked_or_absent")
        self.assertEqual(result["weeks"][3]["sessions"][0]["unmarked_or_absent_count"], 2)
        self.assertEqual(result["total_absent_marks"], 1)

    def test_a_zero_week_before_a_recorded_week_is_not_marked(self) -> None:
        result = extract_attendance(page([["1", "0 0"], ["2", "1 1"]]), URL, BASE)
        self.assertEqual(flags(result), [False, False])

    def test_a_grid_without_any_one_is_not_entered(self) -> None:
        result = extract_attendance(page([["1", "0 0"], ["2", "0 0"]]), URL, BASE)
        self.assertEqual(flags(result), [True, True])

    def test_future_weeks_are_not_entered(self) -> None:
        result = extract_attendance(page([["1", "1 1"], ["2", "0 0"], ["3", "1 1"], ["4", "0 0"]]), URL, BASE)
        # Week 3 holds a 1, so week 2 is not in the trailing run; week 4 is.
        apply_attendance_calendar(result, term_start=date(2030, 9, 2), today=date(2030, 9, 10))
        self.assertEqual([week["status"] for week in result["weeks"]], ["recorded", "unmarked_or_absent", "future", "future"])
        self.assertEqual(flags(result), [False, False, True, True])

    def test_page_hint_marks_a_week_not_entered(self) -> None:
        result = extract_attendance(page([["1", "0 0"], ["2", "1 1"]], cell_title="Yoklama girilmedi"), URL, BASE)
        self.assertEqual(flags(result), [True, False])


if __name__ == "__main__":
    unittest.main()
