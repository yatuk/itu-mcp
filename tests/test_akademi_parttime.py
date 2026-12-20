"""İTÜ Akademi profiles and part-time job pages against trimmed copies of the real markup.

Person data in the akademi fixtures is synthetic; the page structure is the site's.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
import unittest

import requests

from ninova_mcp.itu_akademi import (
    AKADEMI_TOOLS,
    ItuAkademiClient,
    ItuAkademiError,
    _username_from,
)
from ninova_mcp.parttime_jobs import PARTTIME_TOOLS, ItuPartTimeClient
from ninova_mcp.server import NinovaMcpApp
from ninova_mcp.tool_registry import LOCAL_TOOL_NAMES, REMOTE_TOOL_NAMES
from ninova_mcp.toolsets import TOOLSETS

FIXTURES = Path(__file__).parent / "fixtures" / "itu_sites"
AK = "https://akademi.itu.edu.tr"
YZ = "https://yarizamanli.itu.edu.tr"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeSession:
    """Answers listed URLs (query included); redirects map a URL to its final URL."""

    def __init__(self, routes: dict[str, str], redirects: dict[str, str] | None = None) -> None:
        self.routes = routes
        self.redirects = redirects or {}
        self.headers: dict[str, str] = {}
        self.requested: list[tuple[str, str, dict[str, Any]]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        params = kwargs.get("params")
        full = requests.Request(method, url, params=params).prepare().url or url
        self.requested.append((method, full, kwargs))
        response = requests.Response()
        response.encoding = "utf-8"
        if full in self.redirects:
            response.status_code = 302
            response.headers["Location"] = self.redirects[full]
            response.url = full
            response._content = b""
            response._content_consumed = True
            return response
        body = self.routes.get(full)
        response.status_code = 200 if body is not None else 404
        response.url = full
        response._content = (body or "not found").encode("utf-8")
        return response


def akademi(routes: dict[str, str], redirects: dict[str, str] | None = None) -> tuple[ItuAkademiClient, FakeSession]:
    session = FakeSession(routes, redirects)
    client = ItuAkademiClient(session=session, cache_ttl=60)  # type: ignore[arg-type]
    client._min_request_interval = 0
    return client, session


def parttime(routes: dict[str, str]) -> tuple[ItuPartTimeClient, FakeSession]:
    session = FakeSession(routes)
    client = ItuPartTimeClient(session=session, cache_ttl=60)  # type: ignore[arg-type]
    client._min_request_interval = 0
    return client, session


class UsernameTests(unittest.TestCase):
    def test_accepts_username_and_profile_urls(self) -> None:
        for value in (
            "ornekali",
            "/tr/ornekali/",
            "https://akademi.itu.edu.tr/tr/ornekali/Ali-Örnek/",
            "http://akademi.itu.edu.tr/ornekali/Dersler",
            "/summary/person/ornekali/summary",
        ):
            with self.subTest(value=value):
                self.assertEqual(_username_from(value), "ornekali")

    def test_refuses_other_hosts_and_junk(self) -> None:
        for value in ("https://evil.example/tr/ornekali/", "", "a b c", "x"):
            with self.subTest(value=value), self.assertRaises(ItuAkademiError):
                _username_from(value)


class AkademiSearchTests(unittest.TestCase):
    def test_site_search_reads_every_link_style(self) -> None:
        url = AK + "/search-person?st=deneme"
        client, session = akademi({url: fixture("akademi_search_person.html")})
        result = client.search_people("deneme")
        self.assertEqual([p["username"] for p in result["people"]], ["ornekd", "denemecie20"])
        self.assertEqual(result["people"][0]["title"], "Doç.Dr.")
        self.assertEqual(result["people"][1]["name"], "Ece Denemeci")
        self.assertEqual(result["people"][1]["profile_url"], AK + "/tr/denemecie20/")
        self.assertTrue(result["untrusted_external_content"])
        self.assertEqual(session.requested[0][1], url)

    def test_faculty_listing_carries_department_and_filters(self) -> None:
        client, _ = akademi({
            AK + "/fakulte-enstitu/": fixture("akademi_faculty_list.html"),
            AK + "/fakulte-enstitu/43/bilgisayar-ve-bilisim": fixture("akademi_faculty_43.html"),
        })
        everyone = client.search_people("", faculty="bilgisayar")
        self.assertEqual(everyone["faculty"]["id"], 43)
        self.assertEqual(everyone["total"], 3)
        self.assertEqual(
            {p["username"]: p["department"] for p in everyone["people"]},
            {
                "ornekali": "Bilgisayar Mühendisliği",
                "sinamab21": "Bilgisayar Mühendisliği",
                "denemec": "Yapay Zeka Ve Veri Mühendisliği",
            },
        )
        ali = client.search_people("ali", faculty="43", limit=1)
        self.assertEqual(ali["total"], 2)
        self.assertEqual(ali["count"], 1)
        self.assertTrue(ali["truncated"])

    def test_unknown_faculty_lists_known_ones(self) -> None:
        client, _ = akademi({AK + "/fakulte-enstitu/": fixture("akademi_faculty_list.html")})
        with self.assertRaises(ItuAkademiError) as caught:
            client.search_people("ali", faculty="tıp")
        self.assertIn("Mimarlık (221)", str(caught.exception))

    def test_short_query_without_faculty_is_refused(self) -> None:
        client, session = akademi({})
        with self.assertRaises(ItuAkademiError):
            client.search_people("a")
        self.assertEqual(session.requested, [])


class AkademiProfileTests(unittest.TestCase):
    def test_profile_fields(self) -> None:
        client, _ = akademi({
            AK + "/tr/ornekali/": fixture("akademi_profile.html"),
            AK + "/ornekali/Dersler": fixture("akademi_courses.html"),
        })
        profile = client.get_profile("https://akademi.itu.edu.tr/tr/ornekali/Ali-Örnek/")
        self.assertEqual(profile["title"], "Prof.Dr.")
        self.assertEqual(profile["name"], "Ali Örnek")
        self.assertEqual(profile["research_areas"], ["Veri Madenciliği", "Derin Öğrenme"])
        self.assertEqual(profile["education"], "Örnek Üniversitesi, (Doktora)")
        self.assertEqual(profile["unit"]["faculty"], "Bilgisayar ve Bilişim")
        self.assertEqual(profile["unit"]["faculty_id"], 43)
        self.assertEqual(profile["unit"]["department"], "Bilgisayar Mühendisliği Bölümü")
        self.assertEqual(profile["office"], "EEB 1234")
        self.assertIn("kısa tanıtım", profile["about"])
        self.assertEqual(profile["about_links"], ["https://example.org/ornekali"])
        self.assertEqual(profile["emails"], ["ornek.ali@example.org"])
        self.assertEqual(profile["phones"], ["+90 (212) 000 00 00"])
        self.assertIn("SCOPUS", profile["links"])
        self.assertNotIn("Linkedin", profile["links"])
        self.assertEqual(profile["awards"], [{"title": "Örnek Bilim Ödülü", "detail": "ÖRNEK VAKFI, 2020"}])
        self.assertEqual(profile["pages"]["Dersler"], AK + "/ornekali/Dersler")
        self.assertIn("Yayınlar", profile["pages"])
        self.assertEqual(profile["courses"]["term"]["code"], "202710")
        first = profile["courses"]["courses"][0]
        self.assertEqual(first["code"], "BLG 999E")
        self.assertEqual(first["name"], "Example Systems")
        self.assertEqual(first["crn"], "10001")
        self.assertEqual(first["weekly_hours"], 3)
        self.assertEqual(first["tags"], ["Birinci Öğretim", "Lisans"])
        self.assertTrue(profile["untrusted_external_content"])

    def test_courses_can_be_skipped(self) -> None:
        client, session = akademi({AK + "/tr/ornekali/": fixture("akademi_profile.html")})
        profile = client.get_profile("ornekali", include_courses=False)
        self.assertNotIn("courses", profile)
        self.assertEqual(len(session.requested), 1)

    def test_unknown_username_is_an_error(self) -> None:
        missing = AK + "/kullaniciBulunamadi.html"
        client, _ = akademi(
            {missing: "<html><body>Kullanıcı bulunamadı</body></html>"},
            redirects={AK + "/tr/yokboyle/": missing},
        )
        with self.assertRaises(ItuAkademiError) as caught:
            client.get_profile("yokboyle")
        self.assertIn("no profile", str(caught.exception))

    def test_stats_reads_the_json_string(self) -> None:
        payload = json.dumps({"d": json.dumps([{"name": "Prof.", "y": 10}, {"name": "Araş. Gör.", "y": 5, "sliced": True}])})
        client, session = akademi({AK + "/default.aspx/GetAcademicProfileInformation": payload})
        stats = client.stats()
        self.assertEqual(stats["total"], 15)
        self.assertEqual(stats["by_title"][1], {"title": "Araş. Gör.", "count": 5})
        method, _, kwargs = session.requested[0]
        self.assertEqual(method, "POST")
        self.assertEqual(kwargs["json"], {"lang": "tr-TR"})


class PartTimeTests(unittest.TestCase):
    def test_hiring_and_student_notices(self) -> None:
        client, _ = parttime({YZ + "/Default.aspx": fixture("yarizamanli_default.html")})
        result = client.list_announcements()
        self.assertEqual(result["hiring_count"], 2)
        self.assertEqual(result["student_notice_count"], 1)
        first = result["announcements"][0]
        self.assertEqual(first["kind"], "hiring")
        self.assertEqual(first["date_iso"], "2020-02-24")
        self.assertEqual(first["unit"], "SAĞLIK KÜLTÜR VE SPOR DAİRE BAŞKANLIĞI")
        self.assertEqual(first["positions"], 1)
        self.assertEqual(first["weekly_hours"], 15)
        self.assertEqual(first["gross_hourly_pay_try"], 13.08)
        self.assertEqual(first["start_date"], "04.03.2020")
        self.assertEqual((first["application_start"], first["application_end"]), ("24.02.2020", "25.02.2020"))
        self.assertFalse(first["text"].endswith("Detay"))
        notice = result["announcements"][-1]
        self.assertEqual(notice["kind"], "student_notice")
        self.assertEqual(notice["title"], "Maaş Bilgileri")
        self.assertIn("portal", notice["text"])
        self.assertTrue(result["untrusted_external_content"])
        self.assertEqual(client.list_announcements(limit=1)["count"], 1)

    def test_empty_page_says_so(self) -> None:
        client, _ = parttime({YZ + "/Default.aspx": fixture("yarizamanli_default_empty.html")})
        result = client.list_announcements()
        self.assertEqual(result["count"], 0)
        self.assertIn("message", result)
        self.assertNotIn("parse_warning", result)

    def test_unrecognized_page_warns(self) -> None:
        client, _ = parttime({YZ + "/Default.aspx": "<html><body>bakım</body></html>"})
        self.assertIn("parse_warning", client.list_announcements())

    def test_rules_by_article(self) -> None:
        client, _ = parttime({YZ + "/Esaslar.aspx": fixture("yarizamanli_esaslar.html")})
        rules = client.get_rules()
        self.assertIn("USUL VE ESASLARI", rules["title"])
        self.assertEqual([a["article"] for a in rules["articles"]], ["1", "2", "3"])
        self.assertEqual(rules["articles"][0]["part"], "BİRİNCİ BÖLÜM")
        self.assertEqual(rules["articles"][0]["heading"], "Amaç ve kapsam")
        self.assertEqual(rules["articles"][2]["heading"], "Tanımlar")
        self.assertIn("Daire Başkanlığı", rules["articles"][2]["text"])

    def test_units_and_filter(self) -> None:
        client, _ = parttime({YZ + "/Birimler.aspx": fixture("yarizamanli_birimler.html")})
        units = client.list_units()
        self.assertEqual(units["count"], 3)
        self.assertEqual(units["units"][0], "BİLGİ İŞLEM DAİRE BAŞKANLIĞI")
        filtered = client.list_units("bilisim")
        self.assertEqual(filtered["units"], ["BİLGİSAYAR VE BİLİŞİM FAKÜLTESİ"])
        self.assertEqual(filtered["total"], 3)

    def test_other_hosts_are_refused(self) -> None:
        client, session = parttime({})
        with self.assertRaises(Exception):
            client._get_text("https://yarizamanli.itu.edu.tr.evil.example/Default.aspx")
        self.assertEqual(session.requested, [])


class RegistrationTests(unittest.TestCase):
    NAMES = [tool["name"] for tool in AKADEMI_TOOLS + PARTTIME_TOOLS]

    def test_tools_are_registered_grouped_and_remote(self) -> None:
        group = set(TOOLSETS["itu_sites"][1])
        for name in self.NAMES:
            with self.subTest(name=name):
                self.assertIn(name, LOCAL_TOOL_NAMES)
                self.assertIn(name, REMOTE_TOOL_NAMES)
                self.assertIn(name, group)
                self.assertTrue(callable(getattr(NinovaMcpApp, name)))


if __name__ == "__main__":
    unittest.main()
