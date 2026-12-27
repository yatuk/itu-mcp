"""get_updates returns what differs, and an unknown field is not a change."""

from __future__ import annotations

import unittest

from ninova_mcp.tracking import _filled, short_update

COURSE = {"code": "ZZT 101", "title": "Sentetik Ders", "url": "https://ninova.itu.edu.tr/Sinif/9.1", "instructors": ["x"]}


class ShortUpdateTests(unittest.TestCase):
    def test_a_change_keeps_only_the_fields_that_differ(self) -> None:
        before = {"title": "Ödev 1", "url": "u", "submission_end": "1 Ocak", "description": "uzun " * 200}
        update = {"action": "changed", "course": COURSE, "before": before, "after": {**before, "submission_end": "2 Ocak"}}
        short = short_update(update)
        self.assertEqual((short["before"], short["after"]), ({"submission_end": "1 Ocak"}, {"submission_end": "2 Ocak"}))
        self.assertEqual(short["title"], "Ödev 1")
        self.assertEqual(short["course"], {key: COURSE[key] for key in ("code", "title", "url")})
        self.assertEqual(update["before"], before)

    def test_an_added_record_stays_whole(self) -> None:
        after = {"title": "Ödev 2", "url": "u2"}
        short = short_update({"action": "added", "course": COURSE, "before": None, "after": after})
        self.assertEqual((short["before"], short["after"]), (None, after))

    def test_an_unknown_field_is_not_a_change(self) -> None:
        self.assertEqual(_filled({"title": "a", "description": None}), _filled({"title": "a"}))
        self.assertNotEqual(_filled({"title": "a", "description": "b"}), _filled({"title": "a"}))


if __name__ == "__main__":
    unittest.main()
