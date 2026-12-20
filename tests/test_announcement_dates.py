import unittest

from ninova_mcp.parsing_course import extract_announcement_detail, extract_announcements_list

BASE = "https://ninova.itu.edu.tr"

DETAIL = (
    '<html><body><div class="duyuruGoruntule"><h2>Vize</h2><div class="icerik">Metin</div>'
    '<div class="tarih"><span class="tarih" id="ctl00_ContentPlaceHolder1_lblBaslangic">02 Aralık 2026 18:20</span>'
    '<span class="tarih" id="ctl00_ContentPlaceHolder1_lblBitis"></span>'
    '<span class="tarih" id="ctl00_ContentPlaceHolder1_lbKullanici">Çağla Tokyay</span></div></div></body></html>'
)
LIST_ID_ONLY = (
    '<html><body><div class="duyuruGoruntule"><h2><a href="/Sinif/1.2/Duyuru/9">Vize</a></h2>'
    '<div class="icerik">Metin</div><div><b id="ctl00_x_lblBaslangic">02 Aralık 2026 18:20</b></div></div></body></html>'
)
LIST_PLAIN_TEXT = (
    '<html><body><div class="duyuruGoruntule"><h2><a href="/Sinif/1.2/Duyuru/9">Vize</a></h2>'
    '<div class="icerik">Metin</div><p>Yayın: 02 Aralık 2026 18:20 Hoca</p></div></body></html>'
)


class AnnouncementDateTests(unittest.TestCase):
    def test_detail_fills_date_and_iso(self) -> None:
        item = extract_announcement_detail(DETAIL, BASE + "/Sinif/1.2/Duyuru/9", BASE)
        self.assertEqual(item["date"], "02 Aralık 2026 18:20")
        self.assertEqual(item["date_iso"], "2026-12-02T18:20:00+03:00")

    def test_list_reads_date_from_id_span(self) -> None:
        item = extract_announcements_list(LIST_ID_ONLY, BASE + "/Sinif/1.2/Duyurular", BASE)[0]
        self.assertEqual(item["date"], "02 Aralık 2026 18:20")
        self.assertEqual(item["date_iso"], "2026-12-02T18:20:00+03:00")

    def test_list_falls_back_to_date_in_card_text(self) -> None:
        item = extract_announcements_list(LIST_PLAIN_TEXT, BASE + "/Sinif/1.2/Duyurular", BASE)[0]
        self.assertEqual(item["published_at"], "02 Aralık 2026 18:20")
        self.assertEqual(item["date_iso"], "2026-12-02T18:20:00+03:00")


LIVE_LIST = (
    '<html><body><div class="duyuruGoruntule"> <h2><a href="/Sinif/37533.121897/Duyuru/645951">Midterm Exam</a></h2>'
    ' <div class="tarih"> <span class="tarih">18 Kasım 2026 20:58</span> </div>'
    ' <div class="icerik"> Dear Students, ... </div>'
    ' <div class="tarih"> <span class="tarih">HOCA</span> </div> </div></body></html>'
)


class LiveShapeTests(unittest.TestCase):
    def test_first_tarih_is_date_last_is_author(self) -> None:
        item = extract_announcements_list(LIVE_LIST, BASE + "/Sinif/37533.121897/Duyurular", BASE)[0]
        self.assertEqual(item["date"], "18 Kasım 2026 20:58")
        self.assertEqual(item["date_iso"], "2026-11-18T20:58:00+03:00")
        self.assertEqual(item["author"], "HOCA")
