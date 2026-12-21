"""Portal pages without a JSON service, campus events and account status (synthetic data).

The markup copies the structure of the live pages (read 2026-12-20); every
name, company, date and number in it is made up.
"""

from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

from ninova_mcp.client import NinovaError
from ninova_mcp.portal_data import account_status
from ninova_mcp.portal_pages import (
    PortalPageError,
    campus_events,
    fetch_event_detail,
    parse_event_detail,
    parse_internship_announcements,
    parse_internship_info,
    parse_internship_rules,
    parse_table_page,
    portal_datetime,
)
from ninova_mcp.server import NinovaMcpApp
from ninova_mcp.tool_registry import LOCAL_TOOL_NAMES, STATEFUL_TOOL_NAMES
from ninova_mcp.toolsets import TOOLSETS


def page(content: str) -> str:
    """A Portal page: the sidebar carries the student's name, the body the content."""
    return (
        '<html><body><div id="wrapper"><div class="sidebar"><h4>SENTETIK OGRENCI</h4></div>'
        f'<div id="page-wrapper"><form id="form1">{content}</form></div></div></body></html>'
    )


ANNOUNCEMENTS_EMPTY = page(
    '<h2>Staj Duyuruları</h2><div class="alert alert-success"><h4>Bilgi</h4>Fakülteniz tarafından eklenen '
    'staj duyurularına bu sayfadan ulaşabilirsiniz.</div><div class="panel panel-primary"><div class="panel-heading">'
    '<h4 class="panel-title">Duyurular</h4></div><div class="panel-body"><div id="MainContent_NoAnnouncement" '
    'class="alert alert-danger">Güncel duyuru bilgisi bulunmamaktadır.</div></div></div>'
    '<div class="modal fade" id="large-modal"><table class="table"><tbody><tr><td>Birim</td><td id="tdBirim"></td></tr>'
    '</tbody></table></div>'
)
ANNOUNCEMENTS_ONE = page(
    '<h2>Staj Duyuruları</h2><div class="panel"><div class="panel-body">'
    '<a class="doc-detail" href="javascript:;" data-akademikbirim="Sentetik Fakültesi" '
    'data-akademikbolum="Sentetik Mühendisliği" data-duyurubasligi="Yaz stajı &amp; başvuru" '
    'data-duyuruicerigi="Başvurular 01.03.2031 tarihinde açılır." data-islemtarihi="15.02.2031 09:30">'
    'Yaz stajı</a></div></div>'
)

INTERNSHIP_INFO = page(
    '<h2>Staj Bilgileri</h2>'
    '<div id="MainContent_stajFirmaInfoDiv" class="alert alert-danger">Staj Süreci ile ilgili sıkça sorulan sorular için tıklayınız.</div>'
    '<div class="panel panel-info"><div class="panel-heading"><h4 class="panel-title">'
    '<strong>Sentetik Yazılım A.Ş. Stajı Genel Bilgileri</strong></h4></div><div class="panel-body"><div class="row">'
    '<div class="col-md-5 staj-container" data-object-id="1"><table class="table table-bordered"><tbody>'
    '<tr class="staj-container"><td><b>Bölüm<br/><span class="labelEN">Department</span></b></td><td>Sentetik Mühendisliği</td></tr>'
    '<tr><td><b>Firma Adı<br/><span class="labelEN">Company Title</span></b></td><td>Sentetik Yazılım A.Ş.</td></tr>'
    '<tr><td><b>Staj Türü<br/><span class="labelEN">Internship Type</span></b></td><td>Zorunlu Staj</td></tr>'
    '<tr><td><b>Staj Kapsamı<br/><span class="labelEN">Internship Scope</span></b></td><td>Yurt İçi</td></tr>'
    '<tr><td><b>Staj Yapılış Şekli<br/><span class="labelEN">Internship Style</span></b></td>'
    '<td>Yüz Yüze<br/><span class="labelEN">Face to Face</span></td></tr>'
    '<tr><td><b>Gün Sayısı<br/><span class="labelEN">Number of Days Worked</span></b></td><td>20</td></tr>'
    '<tr><td><b>Başlangıç Tarihi - Bitiş Tarihi<br/><span class="labelEN">Start Date - End Date</span></b></td>'
    '<td>01.07.2031 - 29.07.2031</td></tr>'
    '<tr id="MainContent_rpStajBilgi_trStajGunleri_0"><td><b>Staj Günlerini Yazdır<br/><span class="labelEN">Print</span></b></td>'
    '<td><a class="btnStajGunleriYazdir">Türkçe</a></td></tr>'
    '<tr><td><b>Dönem Tipi<br/><span class="labelEN">Term Type</span></b></td><td>Yaz Dönemi<br/><span class="labelEN">Summer Term</span></td></tr>'
    '<tr><td><b>Staj Durumu<br/><span class="labelEN">Internship State</span></b></td>'
    '<td>Fakülte Onayı Yapıldı<br/><span class="labelEN">Faculty Approved</span></td></tr>'
    '<tr><td><b>Açıklama<br/><span class="labelEN">Note</span></b></td><td><span id="x_lblStajDurumGecmisiAciklama_0">-</span>'
    '<br/><span class="labelEN"></span></td></tr>'
    '<tr><td><b>Yorumlar<br/><span class="labelEN">Comments</span></b></td><td><span><em>Henüz yorum yapılmamış.</em></span></td></tr>'
    '<tr><td><b>Geçerlilik<br/><span class="labelEN">Validity</span></b></td><td>Geçerli<br/><span class="labelEN">Valid</span></td></tr>'
    '<tr><td><b>SGK Belgelerini İndir<br/><span class="labelEN">Download</span></b></td><td><a>İşe Giriş Belgesi İndir</a></td></tr>'
    '</tbody></table></div>'
    '<div class="col-md-7 staj-container"><table class="table table-bordered"><tbody>'
    '<tr class="staj-belge-container"><td><span class="red-label" id="a_lblBelgeDurumu_0"></span></td>'
    '<td>Ek-4<br/><span class="labelEN">Appendix-4</span></td><td><a id="a_btnTurkceForm_0">Formu İndir</a></td>'
    '<td><span id="a_lblDateInterval_0">Bu form, talep edildiği takdirde firma tarafından doldurulur.</span></td></tr>'
    '<tr class="staj-belge-container"><td><span class="green-label" id="a_lblBelgeDurumu_1"></span></td>'
    '<td>Staj Raporu<br/><span class="labelEN">Internship Report</span><p id="a_pDownloadForm_1">'
    '<span id="a_lblDownloadFormDate_1">02.08.2031 14:05</span> tarihinde yüklediğiniz formu indirebilirsiniz</p></td>'
    '<td><a class="custom-disabled btn yukle" disabled="disabled" id="a_btnYukle_1">Formu Yükle</a></td>'
    '<td><span id="a_lblDateInterval_1">Yükleyebileceğiniz Tarih Aralığı (Date Range You Can Upload) '
    '30.07.2031 00:00-30.09.2031 00:00</span></td></tr>'
    '</tbody></table></div></div></div></div>'
    '<div class="modal fade" id="delete-modal"><div class="panel staj-container">ignored</div></div>'
)
INTERNSHIP_INFO_EMPTY = page(
    '<h2>Staj Bilgileri</h2><div class="alert alert-danger">Sistemde kayıtlı stajınız bulunmamaktadır.</div>'
)

RULES = page(
    '<h2>Staj Esasları</h2><div id="MainContent_pnlStajEsaslari"><div class="alert alert-info">Aktif programlarınıza '
    'ait staj esaslarına aşağıdan ulaşabilirsiniz.</div><div class="panel-group" id="info_accordion">'
    '<div class="panel panel-custom"><div class="panel-heading"><div class="panel-title"><a>'
    '<span id="MainContent_lbPrg1">SENTETIK / Sentetik Mühendisliği</span></a></div></div>'
    '<div class="panel-collapse in"><div class="panel-body"><span id="MainContent_lblStaj1">Staj esası sisteme '
    'girilmemiştir, öğrenmek için bölümünüzle iletişime geçebilirsiniz.</span></div></div></div>'
    '<div class="panel panel-custom"><div class="panel-heading"><div class="panel-title"><a>SENTETIK / Ikinci Program</a>'
    '</div></div><div class="panel-collapse"><div class="panel-body">40 iş günü staj yapılır.</div></div></div>'
    '</div></div>'
)

SCHOLARSHIPS_EMPTY = page(
    '<h1>Burs Başvurularım</h1><div class="alert alert-info">Sistemde kayıtlı burs bilgilerinize buradan ulaşabilirsiniz.</div>'
    '<div class="alert alert-info"><div class="alert-danger">Burs başvuruları 08 Ekim 23:59:59 tarihinde kapanmıştır.</div></div>'
    '<table class="table table-bordered"><thead><tr><th>Fakülte</th><th>Aşama</th><th>Başvuru Durumu</th><th>Tarih</th>'
    '<th>İşlem</th></tr></thead><tbody><tr><td colspan="5" class="alert alert-danger">Sistemde kayıtlı burs başvurunuz '
    'bulunmamaktadır.</td></tr></tbody></table>'
)
SCHOLARSHIPS_ACTIVE = page(
    '<h1>Sistemde Kayıtlı Burs Bilgilerim</h1><table class="table"><thead><tr><th>Burs Adı</th><th>Fakülte</th>'
    '<th>Başlangıç Tarihi</th><th>Süre</th><th>Miktar</th></tr></thead><tbody>'
    '<tr><td>Sentetik Vakfı Bursu</td><td>Sentetik Fakültesi</td><td>01.10.2031</td><td>9 Ay</td><td>1.000 TL</td></tr>'
    '</tbody></table>'
)
SCHOLARSHIPS_ACTIVE_EMPTY = page(
    '<h1>Sistemde Kayıtlı Burs Bilgilerim</h1><table class="table"><thead><tr><th>Burs Adı</th><th>Fakülte</th>'
    '<th>Başlangıç Tarihi</th><th>Süre</th><th>Miktar</th></tr></thead><tbody><tr><td colspan="3" class="alert-danger">'
    'Sistemde kayıtlı burs bilginiz bulunmamaktadır.</td></tr></tbody></table>'
)
DORM = page(
    '<h1>Yurt Bilgileri</h1><div class="alert alert-danger">Daha önceden Yurt Otomasyon Sistemine kayıtlı atama '
    'geçmişiniz bulunamadı.</div><div id="MainContent_pnlDemandLinks"><div class="panel panel-info">'
    '<div class="panel-heading"><h3>Başvuru İşlemleri</h3></div></div></div>'
)
DORM_HISTORY_EMPTY = page('<h1>Yurt Başvuru Geçmişi</h1><ol class="breadcrumb"><li>Yurt Bilgileri</li></ol>')

EVENT_PAGE = (
    '<html><body><form id="form1"><header><div class="title"><div class="ttl-wrapper"><h1>Sentetik Zirve</h1></div></div>'
    '<ol class="breadcrumb"><li><a href="/">Ana Sayfa</a></li><li><a href="#">Profesyonel Yaşam</a></li>'
    '<li class="active">Sentetik Zirve</li></ol></header><div id="detail"><div class="event-detail"><div class="media-body">'
    '<h4 class="media-heading">Tarih </h4><p>11.12.2031 10:00  -  12.12.2031 20:00</p>'
    '<h4 class="media-heading">Mekan </h4><p>Sentetik Amfi, Sentetik Kampüs</p>'
    '<h4 class="media-heading">Etkinlik Kategorisi </h4><p>Profesyonel Yaşam</p>'
    '<ul><li><a>paylaş</a></li></ul><p>Sentetik zirve iki gün s&uuml;rer.</p></div></div></div>'
    '<span id="lbLat" style="display:none">41.000001</span><span id="lbLgt" style="display:none">29.000002</span>'
    '<script>alert(1)</script></form></body></html>'
)


class DateTests(unittest.TestCase):
    def test_dates_are_iso_in_istanbul_time(self) -> None:
        self.assertEqual(portal_datetime("15.02.2031 09:30"), "2031-02-15T09:30+03:00")
        self.assertEqual(portal_datetime("(05.12.2031)"), "2031-12-05")
        self.assertIsNone(portal_datetime("31.02.2031"))
        self.assertIsNone(portal_datetime(None))


class InternshipAnnouncementTests(unittest.TestCase):
    def test_empty_state_is_reported_as_the_page_message(self) -> None:
        result = parse_internship_announcements(ANNOUNCEMENTS_EMPTY)
        self.assertEqual(result["count"], 0)
        self.assertEqual(result["empty_message"], "Güncel duyuru bilgisi bulunmamaktadır.")

    def test_announcements_come_from_the_data_attributes(self) -> None:
        result = parse_internship_announcements(ANNOUNCEMENTS_ONE)
        self.assertEqual(result["count"], 1)
        item = result["announcements"][0]
        self.assertEqual(item["title"], "Yaz stajı & başvuru")
        self.assertEqual(item["unit"], "Sentetik Fakültesi")
        self.assertEqual(item["department"], "Sentetik Mühendisliği")
        self.assertEqual(item["date_iso"], "2031-02-15T09:30+03:00")
        self.assertIsNone(result["empty_message"])

    def test_page_without_list_or_message_is_an_error_not_empty(self) -> None:
        with self.assertRaises(PortalPageError):
            parse_internship_announcements(page("<h2>Staj Duyuruları</h2>"))
        with self.assertRaises(PortalPageError):
            parse_internship_announcements("<html><body>login</body></html>")


class InternshipInfoTests(unittest.TestCase):
    def test_fields_and_documents(self) -> None:
        result = parse_internship_info(INTERNSHIP_INFO)
        self.assertEqual(result["count"], 1)
        internship = result["internships"][0]
        self.assertEqual(internship["title"], "Sentetik Yazılım A.Ş. Stajı Genel Bilgileri")
        self.assertEqual(internship["company"], "Sentetik Yazılım A.Ş.")
        self.assertEqual(internship["style"], "Yüz Yüze")
        self.assertEqual(internship["style_en"], "Face to Face")
        self.assertEqual(internship["days"], 20)
        self.assertEqual(internship["start_date"], "2031-07-01")
        self.assertEqual(internship["end_date"], "2031-07-29")
        self.assertEqual(internship["status"], "Fakülte Onayı Yapıldı")
        self.assertIsNone(internship["note"])
        self.assertIsNone(internship["comments"])
        self.assertEqual(internship["validity"], "Geçerli")
        self.assertNotIn("other_fields", internship)
        first, report = internship["documents"]
        self.assertEqual((first["name"], first["name_en"], first["done"]), ("Ek-4", "Appendix-4", False))
        self.assertIsNone(first["uploaded_at"])
        self.assertIsNone(first["upload_open"])
        self.assertEqual(report["name"], "Staj Raporu")
        self.assertTrue(report["done"])
        self.assertEqual(report["uploaded_at"], "2031-08-02T14:05+03:00")
        self.assertFalse(report["upload_open"])
        self.assertEqual(report["upload_window_start"], "2031-07-30T00:00+03:00")
        self.assertEqual(report["upload_window_end"], "2031-09-30T00:00+03:00")
        # The FAQ banner is page chrome, not a notice.
        self.assertEqual(result["notices"], [])

    def test_no_internship_keeps_the_page_message(self) -> None:
        result = parse_internship_info(INTERNSHIP_INFO_EMPTY)
        self.assertEqual(result["count"], 0)
        self.assertEqual(result["empty_message"], "Sistemde kayıtlı stajınız bulunmamaktadır.")


class InternshipRulesTests(unittest.TestCase):
    def test_each_program_and_whether_rules_are_entered(self) -> None:
        result = parse_internship_rules(RULES)
        self.assertEqual(result["count"], 2)
        missing, entered = result["programs"]
        self.assertEqual(missing["program"], "SENTETIK / Sentetik Mühendisliği")
        self.assertFalse(missing["rules_entered"])
        self.assertTrue(entered["rules_entered"])
        self.assertEqual(entered["rules"], "40 iş günü staj yapılır.")


class TablePageTests(unittest.TestCase):
    def test_empty_row_is_a_message_and_action_column_is_dropped(self) -> None:
        result = parse_table_page(SCHOLARSHIPS_EMPTY, "scholarships")
        table = result["tables"][0]
        self.assertEqual(table["headers"], ["Fakülte", "Aşama", "Başvuru Durumu", "Tarih"])
        self.assertEqual(table["rows"], [])
        self.assertEqual(table["empty_message"], "Sistemde kayıtlı burs başvurunuz bulunmamaktadır.")
        self.assertIn("Burs başvuruları 08 Ekim 23:59:59 tarihinde kapanmıştır.", result["notices"])
        # The sidebar holds the student's name and is never read.
        self.assertNotIn("SENTETIK OGRENCI", str(result))

    def test_rows_are_keyed_by_known_headers(self) -> None:
        rows = parse_table_page(SCHOLARSHIPS_ACTIVE, "scholarships")["tables"][0]["rows"]
        self.assertEqual(rows, [{
            "name": "Sentetik Vakfı Bursu", "faculty": "Sentetik Fakültesi", "start_date": "01.10.2031",
            "duration": "9 Ay", "amount": "1.000 TL",
        }])

    def test_missing_content_area_raises(self) -> None:
        with self.assertRaises(PortalPageError):
            parse_table_page("<html><body><table></table></body></html>", "dorm")


class CampusEventTests(unittest.TestCase):
    def test_events_are_normalized(self) -> None:
        events = campus_events({"StatusCode": 0, "EtkinlikInformationList": [
            {"ObjectId": 12, "EtkinlikAdi": "Sentetik Semineri", "EtkinlikAciklamasi": "(17.12.2031)",
             "URL": "http://etkinlik.itu.edu.tr/EtkinlikDetay.aspx?etkinlik=12"},
            {"ObjectId": 11, "EtkinlikAdi": "Sentetik Zirve",
             "EtkinlikAciklamasi": "Yılın En B&uuml;y&uuml;k Etkinli..(05.12.2031)", "URL": "http://evil.example/"},
        ]})
        self.assertEqual(events[0], {
            "id": "12", "name": "Sentetik Semineri", "summary": None, "summary_truncated": False,
            "listed_date": "2031-12-17", "url": "https://etkinlik.itu.edu.tr/EtkinlikDetay.aspx?etkinlik=12",
        })
        self.assertEqual(events[1]["summary"], "Yılın En Büyük Etkinli")
        self.assertTrue(events[1]["summary_truncated"])
        # The link is built from the id, never taken from the reply.
        self.assertEqual(events[1]["url"], "https://etkinlik.itu.edu.tr/EtkinlikDetay.aspx?etkinlik=11")

    def test_failed_or_missing_list_is_not_empty(self) -> None:
        for payload in ({"StatusCode": 1, "EtkinlikInformationList": []}, {"StatusCode": 0}, []):
            with self.subTest(payload=payload), self.assertRaises(NinovaError):
                campus_events(payload)

    def test_event_detail_page(self) -> None:
        event = parse_event_detail(EVENT_PAGE, "11")
        self.assertEqual(event["title"], "Sentetik Zirve")
        self.assertEqual(event["start"], "2031-12-11T10:00+03:00")
        self.assertEqual(event["end"], "2031-12-12T20:00+03:00")
        self.assertEqual(event["place"], "Sentetik Amfi, Sentetik Kampüs")
        self.assertEqual(event["category"], "Profesyonel Yaşam")
        self.assertEqual(event["description"], "Sentetik zirve iki gün sürer.")
        self.assertEqual((event["latitude"], event["longitude"]), (41.000001, 29.000002))

    def test_event_fetch_uses_https_on_the_event_host_only(self) -> None:
        response = Mock(status_code=200, url="https://etkinlik.itu.edu.tr/EtkinlikDetay.aspx?etkinlik=11",
                        text=EVENT_PAGE, encoding="utf-8", headers={})
        session = Mock()
        session.request.return_value = response
        self.assertEqual(fetch_event_detail("11", session=session)["title"], "Sentetik Zirve")
        method, url = session.request.call_args.args
        self.assertEqual((method, url), ("GET", "https://etkinlik.itu.edu.tr/EtkinlikDetay.aspx?etkinlik=11"))
        self.assertNotIn("cookies", session.request.call_args.kwargs)

    def test_event_redirect_off_the_host_is_refused(self) -> None:
        redirect = Mock(status_code=302, url="https://etkinlik.itu.edu.tr/EtkinlikDetay.aspx?etkinlik=11",
                        headers={"Location": "https://portal.itu.edu.tr/apps/default/"})
        session = Mock()
        session.request.return_value = redirect
        with self.assertRaises(NinovaError):
            fetch_event_detail("11", session=session)
        self.assertEqual(session.request.call_count, 1)

    def test_bad_event_id_is_refused_before_any_request(self) -> None:
        session = Mock()
        for bad in ("", "12a", "../1", "1" * 11):
            with self.subTest(bad=bad), self.assertRaises(NinovaError):
                fetch_event_detail(bad, session=session)
        session.request.assert_not_called()


class AccountStatusTests(unittest.TestCase):
    def test_kovan_and_skype(self) -> None:
        result = account_status({"StatusCode": 0, "UserAccountInformation": {
            "SkypeInformation": {"Status": 1, "StatusText": "Pasif"},
            "KovanInformation": {"Status": 0, "StatusText": "Aktif"},
        }})
        self.assertEqual(result["kovan"], {"active": True, "status_text": "Aktif"})
        self.assertEqual(result["skype"], {"active": False, "status_text": "Pasif"})

    def test_failed_status_raises(self) -> None:
        with self.assertRaises(NinovaError):
            account_status({"StatusCode": 1})


def _app_with_pages(pages: dict[str, str]) -> NinovaMcpApp:
    app = NinovaMcpApp.__new__(NinovaMcpApp)
    client = Mock()

    def get_portal_html(path: str):
        if path not in pages:
            raise NinovaError("HTTP 500")
        return pages[path], "https://portal.itu.edu.tr" + path

    client.get_portal_html.side_effect = get_portal_html
    app._client = client
    return app


class ToolTests(unittest.TestCase):
    def test_internship_tool_reads_each_section_and_keeps_failures_apart(self) -> None:
        app = _app_with_pages({
            "/apps/ogrenci/staj-islemleri/staj-duyuru.aspx": ANNOUNCEMENTS_EMPTY,
            "/apps/ogrenci/staj-islemleri/staj-bilgileri.aspx": INTERNSHIP_INFO,
        })
        result = app.portal_get_internship_announcements()
        self.assertEqual(result["announcements"]["status"], "ok")
        self.assertEqual(result["info"]["count"], 1)
        self.assertEqual(result["rules"]["status"], "unavailable")
        self.assertTrue(result["untrusted_external_content"])
        only = app.portal_get_internship_announcements(["rules", "rules"])
        self.assertEqual(list(only), ["rules", "untrusted_external_content"])
        with self.assertRaises(NinovaError):
            app.portal_get_internship_announcements(["grades"])

    def test_scholarship_tool(self) -> None:
        app = _app_with_pages({
            "/apps/ogrenci/burs-islemleri/": SCHOLARSHIPS_EMPTY,
            "/apps/ogrenci/burs-islemleri/aktif-burslar.aspx": SCHOLARSHIPS_ACTIVE,
        })
        result = app.portal_get_scholarships()
        self.assertEqual(result["applications"]["count"], 0)
        self.assertEqual(result["applications"]["empty_message"], "Sistemde kayıtlı burs başvurunuz bulunmamaktadır.")
        self.assertEqual(result["registered"]["count"], 1)
        self.assertEqual(result["registered"]["scholarships"][0]["amount"], "1.000 TL")
        empty = _app_with_pages({
            "/apps/ogrenci/burs-islemleri/": SCHOLARSHIPS_EMPTY,
            "/apps/ogrenci/burs-islemleri/aktif-burslar.aspx": SCHOLARSHIPS_ACTIVE_EMPTY,
        }).portal_get_scholarships()
        self.assertEqual(empty["registered"]["empty_message"], "Sistemde kayıtlı burs bilginiz bulunmamaktadır.")

    def test_dorm_tool_reports_empty_pages(self) -> None:
        app = _app_with_pages({"/apps/yurt/": DORM, "/apps/yurt/basvuru/yurt-basvuru-gecmisi.aspx": DORM_HISTORY_EMPTY})
        result = app.portal_get_dorm_applications()
        self.assertEqual(result["assignments"]["count"], 0)
        self.assertIn("atama geçmişiniz bulunamadı", result["assignments"]["empty_message"])
        self.assertEqual(result["application_history"]["count"], 0)
        self.assertIn("no dorm application", result["application_history"]["empty_message"])

    def test_campus_events_tool(self) -> None:
        app = NinovaMcpApp.__new__(NinovaMcpApp)
        payload = {"StatusCode": 0, "EtkinlikInformationList": [
            {"ObjectId": n, "EtkinlikAdi": f"Etkinlik {n}", "EtkinlikAciklamasi": "(01.01.2031)"} for n in range(5)
        ]}
        with patch.object(app, "_get_portal_json", return_value=payload) as get_json:
            result = app.get_campus_events(limit=2)
        get_json.assert_called_once_with("GetEtkinlik")
        self.assertEqual((result["count"], result["total_count"]), (2, 5))
        with patch("ninova_mcp.portal_pages.fetch_event_detail", return_value={"id": "3"}) as fetch:
            self.assertEqual(app.get_campus_events(event_id="3")["event"], {"id": "3"})
        fetch.assert_called_once_with("3")
        with self.assertRaises(NinovaError):
            app.get_campus_events(event_id="x")

    def test_cloud_quota_accounts_are_opt_in(self) -> None:
        app = NinovaMcpApp.__new__(NinovaMcpApp)
        quota = {"StatusCode": 0, "KotaInformation": {"KotaYuzde": "1", "KotaKullanilan": "1", "KotaTotal": "100"}}
        accounts = {"StatusCode": 0, "UserAccountInformation": {"KovanInformation": {"Status": 0, "StatusText": "Aktif"}}}
        with patch.object(app, "_get_portal_json", side_effect=[quota, quota, accounts]) as get_json:
            result = app.obs_get_cloud_quota(include_accounts=True)
        self.assertEqual([call.args[0] for call in get_json.call_args_list], ["GetQuota", "GetQuotaEski", "GetUserAccountInfo"])
        self.assertTrue(result["accounts"]["kovan"]["active"])
        with patch.object(app, "_get_portal_json", side_effect=[quota, quota, NinovaError("down")]):
            self.assertFalse(app.obs_get_cloud_quota(include_accounts=True)["accounts"]["available"])

    def test_tools_are_registered_read_only_in_the_portal_group(self) -> None:
        names = ("get_campus_events", "portal_get_internship_announcements", "portal_get_scholarships",
                 "portal_get_dorm_applications")
        # They are published as kinds of portal_get, which dispatches to these methods.
        from ninova_mcp.app_portal import _PORTAL_GET_METHODS

        portal = TOOLSETS["portal"][1]
        self.assertIn("portal_get", LOCAL_TOOL_NAMES)
        self.assertIn("portal_get", portal)
        self.assertNotIn("portal_get", STATEFUL_TOOL_NAMES)
        for name in names:
            self.assertIn(name, _PORTAL_GET_METHODS.values())
            self.assertTrue(callable(getattr(NinovaMcpApp, name)))


if __name__ == "__main__":
    unittest.main()
