"""Official OBS course equivalences, with canned pages and no network."""

from __future__ import annotations

import unittest

from ninova_mcp.obs_client import ObsError, ObsPublicClient
from ninova_mcp.obs_public_equivalences import course_key, split_course

PROGRAMS = """<select id="programId"><option value="">Seçiniz</option>
<option value="871">Bilgisayar Mühendisliği Lisans</option>
<option value="907">Bilgisayar Mühendisliği (İngilizce) Lisans</option></select>"""
TABLES = {
    "3": """<table><tbody><tr><td>BLG 223Veri Yapıları</td><td>
BLG 221 Veri Yapıları <br/>
CEN 223E Data Structures <br/></td></tr></tbody></table>""",
    "26": "<table><tr><td>MAT 210EEng. Mathematics</td><td>MAT 201 Dif. Denk. <br/></td></tr></table>",
}


class Client(ObsPublicClient):
    def __init__(self) -> None:
        super().__init__()
        self.tables_read: list[dict] = []

    def _get_html(self, path, *, params=None):
        if params:
            self.tables_read.append(params)
            return TABLES[params["DersBransKoduId"]], path
        return PROGRAMS, path

    def _post_json(self, path, *, data):
        if path.endswith("GetPlanTipleriByProgramId"):
            return [{"objectId": 2, "planTipiAdiLanguage": "Lisans"}, {"objectId": 3, "planTipiAdiLanguage": "ÇAP"}]
        if path.endswith("GetDersPlanlariByProgramIdAndPlanTipiId"):
            return [{"objectId": 10, "dersPlanBaslikLanguage": "2010-2011 / Güz Dönemi Öncesi"},
                    {"objectId": 20, "dersPlanBaslikLanguage": "2024-2025 / Güz Dönemi Sonrası"}]
        return [{"objectId": 3, "dersBransKodu": "BLG"}, {"objectId": 26, "dersBransKodu": "MAT"}]


class EquivalenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = Client()

    def test_code_and_name_are_split_without_a_space(self) -> None:
        self.assertEqual(split_course("BLG 112Ayrık Matematik"), {"code": "BLG 112", "name": "Ayrık Matematik"})
        self.assertEqual(split_course("BLG 112EDiscrete Math"), {"code": "BLG 112E", "name": "Discrete Math"})
        self.assertEqual(split_course("ELK 231Elektrik Devreleri"), {"code": "ELK 231", "name": "Elektrik Devreleri"})
        self.assertIsNone(split_course("Denk Dersler"))
        self.assertEqual(course_key("blg223e"), "BLG 223")

    def test_newest_plan_and_both_directions(self) -> None:
        for code in ("BLG 223E", "CEN 223"):
            result = self.client.get_equivalences("bilgisayar mühendisliği ingilizce", course_code=code)
            self.assertEqual((result["plan"]["id"], result["count"]), (20, 1))
            self.assertEqual(result["equivalences"][0]["code"], "BLG 223")
        self.assertEqual([e["code"] for e in result["equivalences"][0]["equivalents"]], ["BLG 221", "CEN 223E"])

    def test_whole_plan_and_chosen_plan(self) -> None:
        self.assertEqual(self.client.get_equivalences("907")["count"], 2)
        self.assertEqual(self.client.get_equivalences("907", plan="öncesi")["plan"]["id"], 10)

    def test_tables_are_cached(self) -> None:
        self.client.get_equivalences("907")
        self.client.get_equivalences("907", course_code="MAT 210E")
        self.assertEqual(len(self.client.tables_read), 2)

    def test_unclear_program_lists_candidates(self) -> None:
        with self.assertRaisesRegex(ObsError, "907"):
            self.client.get_equivalences("bilgisayar")
        with self.assertRaises(ObsError):
            self.client.get_equivalences("907", course_code="veri yapıları")


if __name__ == "__main__":
    unittest.main()
