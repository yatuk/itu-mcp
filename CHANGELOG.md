# Changelog

## Yayınlanmamış

### İyileştirmeler

- İTÜ girişte CAPTCHA isterse şifre hiç gönderilmiyor. Şifreden sonra kod isterse şifre bir kez gönderiliyor ve bir saat
  boyunca kendiliğinden tekrar denenmiyor. İkisinde de araç ne olduğunu açıkça söylüyor (`sign_in_challenge`). İTÜ şu an
  ikisini de istemiyor
- Antigravity eklentisi: sunucu, hazır sorular ve beceri tek pakette (`plugin/itu-mcp`)
- Claude eklentisi şifreyi ortam değişkeni yerine anahtar zincirinden okuyor. Becerisi 2.0'dan beri kaldırılmış araç
  adlarını söylüyordu, bugünkü araçlara göre yeniden yazıldı

## v2.4.0

### Düzeltmeler

- `get_digest` duyurunun ilk satırlarından sonrasında yapılan düzenlemeleri görmüyordu: Ninova'nın duyuru listesi
  yalnızca başını gösteriyor. Artık Ninova'nın attığı "duyuruyu düzenledi" maili de okunuyor, duyurunun tam metni
  açılıp bir önceki düzenlemedeki metinle karşılaştırılıyor. İlk seferde fark gösterilemiyor, sonraki
  düzenlemelerde değişen satırlar geliyor. `mail` grubu açıkken çalışır
- `get_digest` saatler önceki Ninova verisine bakıp "değişiklik yok" diyebiliyordu. Artık veri 30 dakikadan eskiyse
  ya da Ninova o arada bir dersle ilgili mail attıysa Ninova'yı yeniden okuyor. Okuyamazsa bunu ve eldeki verinin
  yaşını başlıkta söylüyor. `get_upcoming_deadlines` ve `get_week_overview` da aynı şekilde
- Ninova girişi bazen "Redirect loop" hatasıyla kesiliyor, çalışan oturum da siliniyordu. Ninova yeni oturumu birkaç
  saniye tanımayabiliyor; artık şifre tekrar gönderilmeden kısa süre bekleniyor. Yeni giriş çalışmadan eski oturum
  silinmiyor. Aynı anda açık birkaç itu-mcp birbirinin oturum dosyasını ezmiyor
- `refresh_session` önce oturumu deniyor, çalışıyorsa giriş yapmıyor; `force=true` her zaman giriş yapıyor. Hata
  mesajlarında tek kullanımlık oturum kodları görünmüyor
- Şifresi anahtar zincirinde duranlarda fizik havuzu "NINOVA_USERNAME is not set" hatası veriyordu
- Ninova okunamazken devamsızlık sınırı olduğundan düşük hesaplanıyordu. Artık son bilinen dönem toplamı kullanılıyor,
  o da yoksa sayı yerine "hesaplanamadı" yazıyor
- Ödev listesi kesilince en yeni ödevler kayboluyordu. Artık teslimi açık olanlar önce geliyor, `total_count` ve
  `truncated` alanları var
- `compact=true` ödevlerin kabul ettiği dosya türlerini atıyordu. Artık duruyor, atılan alanlar `omitted_fields` içinde
- Moodle boşta kalan bağlantıyı kapattığında takvim okunamıyordu; okuma bir kez tekrar deneniyor
- OBS'de akademik durum kaydı yoksa mezuniyet aracı bunu açıkça söylüyor

### İyileştirmeler

- `get_digest` kaynakları paralel okuyor: Ninova'yı yenilerken yaklaşık 11, veri tazeyken 7 saniye (önce 25). 40 saniyede
  bitmeyen kaynak "timeout" oluyor, diğerleri yine geliyor
- Özette yeni dosyalar (`new_files`), düzenlenen ödevler (`edited_assignments`) ve ödevlerin kabul ettiği dosya türleri var
- Son bir saatte bildirilenler `earlier_changes` ile tekrar geliyor; cevap istemcide zaman aşımına uğrarsa haber kaybolmuyor
- Özet ve teslim araçları "yalnız okur" diye işaretli; Codex ve Antigravity bunlar için onay istemiyor
- `get_updates` yalnızca değişen alanları döndürüyor ve varsayılan 30 kayıt: yaklaşık 26 bin yerine 5 bin token
- Mail araçlarında `signature=true`: kendi HTML'ine OBS imzası ekliyor. `formatted` ile `html` birlikte kullanılamaz,
  bu artık araç açıklamasında da yazıyor
- `enable_toolset` araçlar görünmezse ayara yazılacak satırı veriyor (`persistent_setting`)
- `examples/` dosyalarında artık şifre alanı yok; şifre `itu-mcp setup` ile anahtar zincirinde duruyor

## v2.3.0

### İyileştirmeler

- Onay penceresi destekliyorum deyip pencereyi göstermeyen istemciler (Antigravity CLI `agy` 1.6.2) için
  `NINOVA_DISABLE_ELICITATION=1`: yazmalar önizleme ve onay koduyla yapılıyor. Varsayılan kapalı, proje
  klasöründeki `.env` açamıyor, `NINOVA_REQUIRE_ELICITATION=1` ile birlikte verilirse yazma reddediliyor.
  Riskleri `docs/security.md` içinde ([#16](https://github.com/yatuk/itu-mcp/pull/16), @AzrielTheHellrazor)

## v2.2.0

### Düzeltmeler

- OBS oturumu bayatlayınca "Could not obtain OBS JWT" hatası çıkıyor, `refresh_session` elle çağrılana kadar OBS
  araçları çalışmıyordu. OBS boş ya da hatalı cevap verdiğinde de artık bir kez yeniden giriş yapılıp istek
  tekrarlanıyor. Şifre en fazla 5 dakikada bir gönderiliyor, OBS'nin kendisi kapalıysa hiç gönderilmiyor
- OBS anahtarı kendi süresi dolmadan bir dakika önce yenileniyor
- Hata mesajı oturumun yenilenip yenilenmediğini ve ne yapılacağını söylüyor
- `get_digest` okunamayan kaynak varken "değişiklik yok" demiyor; başlık hangi kaynakların okunamadığıyla başlıyor
- `get_digest` okunamayan bir kaynağın süresini ilerletmiyor: o arada gelen mail ve duyurular sonraki özette
  çıkıyor. OBS'nin okuyamadığı yoklama kayıtları sonradan "yeni" görünmüyor

### İyileştirmeler

- `archive` grubu (geçmiş dönemler: kim verdi, doluluk, not dağılımı) varsayılan olarak açık. Varsayılan araç
  sayısı 90
- README güncellendi: hangi aracın hesabında değişiklik yaptığı ve ayarı tek tabloda

## v2.1.0

### İyileştirmeler

- Altı araç grubu daha varsayılan olarak açık: `public` (ders arama, program, önkoşul, sınav takvimi, kontenjan),
  `hocametre`, `portal` (yemekhane, kampüs kartı, burs, yurt, staj), `registration` (kayıt durumu ve taslak),
  `campus` ve `itu_sites`. Varsayılan araç sayısı 86. Gerçek ders kaydı yine kapalı. Kapalı kalanlar: `archive`,
  `library`, `kovan`, `calendar`, `ceremony`. Daha az araç istersen `NINOVA_DISABLED_TOOLSETS` ile kapat

## v2.0.0

### Kırıcı değişiklik

- Aynı işi yapan okuma araçları birleşti: 1.7.1'de 136 araç vardı; yeni eklenenlerle birlikte
  şimdi 114 araç var, varsayılan açık olanlar 58. Dönen veri aynı;
  ne istendiği bir parametreyle seçiliyor. Eski adlar artık yok. Asistanlar yeni listeyi kendisi okuyor, yalnız
  eski adları elle yazdığın bir istem, izin listesi ya da `NINOVA_REMOTE_ALLOWED_TOOLS` ayarı varsa güncelle:

| Yeni araç | Eski araç → parametre değeri |
|---|---|
| `get_course(section=...)` | `get_course_announcements` → `announcements`, `get_course_assignments` → `assignments`, `get_course_attendance` → `attendance`, `get_course_class_files` → `class_files`, `get_course_lesson_files` → `lesson_files`, `get_course_info` → `info`, `get_course_sections` → `sections`, `get_course_grades` → `grades`, `get_course_message_board` → `message_board`, `get_course_remote_learning` → `remote_learning`, `get_course_overview` → `overview` |
| `get_dashboard_feed(kind=...)` | `get_dashboard_announcements` → `announcements`, `get_dashboard_assignments` → `assignments` |
| `page_snapshot(mode=...)` | `snapshot_page` → `save`, `diff_snapshot` → `diff` |
| `auth_status(service=...)` | `obs_auth_status` → `obs` |
| `mail_list(kind=...)` | `mail_list_sent` → `sent`, `mail_list_folders` → `folders` |
| `mail_read(mode=...)` | `mail_get_message` → `message`, `mail_get_thread` → `thread` |
| `moodle_get_course(section=...)` | `moodle_get_announcements` → `announcements` |
| `obs_get(kind=...)` | `obs_get_profile` → `profile`, `obs_list_programs` → `programs`, `obs_list_semesters` → `semesters`, `obs_get_advisor` → `advisor`, `obs_get_internships` → `internships`, `obs_get_contacts` → `contacts` |
| `obs_download(kind=...)` | `obs_download_transcript` → `transcript` |
| `portal_get(kind=...)` | `obs_get_campus_card` → `campus_card`, `obs_get_cloud_quota` → `cloud_quota`, `obs_get_notifications` → `notifications`, `obs_get_help_tickets` → `help_tickets`, `get_help_ticket` → `help_ticket` |
| `gpa(mode=...)` | `obs_calculate_gpa` → `term`, `obs_simulate_cumulative_gpa` → `simulate`, `calculate_target_gpa` → `target` |
| `degree_plan(mode=...)` | `list_degree_faculties` → `faculties`, `list_degree_programs` → `programs`, `build_degree_plan` → `plan` |
| `course_prerequisites(mode=...)` | `obs_get_course_prerequisites` → `graph`, `get_public_course_prerequisites` → `page` |
| `seat_watch(action=...)` | `watch_course_sections` → `add`, `unwatch_course_sections` → `remove` |
| `seat_watch_status(mode=...)` | `list_watched_course_sections` → `list`, `check_watched_course_sections` → `check` |
| `export_ics(kind=...)` | `export_course_schedule_ics` → `course`, `export_exam_schedule_ics` → `exam` |
| `library_item(mode=...)` | `library_get_item` → `record`, `library_check_availability` → `availability` |
| `library_account(kind=...)` | `library_get_account` → `account`, `library_list_loans` → `loans` |
| `archive_meta(kind=...)` | `archive_list_terms` → `terms`, `archive_status` → `status`, `archive_list_branches` → `branches` |
| `archive_course(view=...)` | `archive_course_history` → `history`, `archive_who_taught` → `instructors`, `archive_fill_rate` → `fill_rate`, `archive_grade_distribution` → `grades`, `archive_course_catalog` → `catalog`, `archive_course_unlocks` → `unlocks`, `archive_compare_terms` → `compare` |
| `archive_sections(mode=...)` | `archive_term_sections` → `term`, `archive_search_sections` → `search`, `archive_exam_schedule` → `exams` |
| `archive_find(kind=...)` | `archive_search_courses` → `courses`, `archive_instructor_courses` → `instructor` |
| `campus_info(kind=...)` | `get_shuttle_schedule` → `shuttle`, `search_campus_locations` → `locations`, `get_sports_facility_hours` → `sports` |
| `hocametre_instructors(mode=...)` | `hocametre_search_instructors` → `search`, `hocametre_get_instructor` → `profile`, `hocametre_lookup_instructors` → `lookup` |

### Düzeltmeler

- İTÜ oturumu düştüğünde OBS, token isteğini giriş sayfasına yönlendiriyordu; haftalık özet ve diğer OBS araçları
  "OBS returned a login page instead of a JWT" hatası veriyordu. Artık bir kez yeniden giriş yapılıp token tekrar
  isteniyor. Şifrenin üst üste gönderilmemesi için bu en fazla 5 dakikada bir yapılıyor
- Ağ hatası, DNS hatası, zaman aşımı ve 502/503/504 alan GET istekleri iki kez daha deneniyor: Ninova, OBS, Moodle
  ve havuz siteleri. Toplam süre 60 saniyeyle sınırlı. Giriş ve gönderim istekleri tekrarlanmıyor
- `get_week_overview` okunamayan kaynağı `warnings` ile açıkça söylüyor; bir kaynak düşünce o kaynağın maddeleri
  sessizce kaybolmuyor. Kendi adresinden gelen mailler önemli mail sayılmıyor
- Ders adı yerine sınıf kimliği (258697), CRN ya da İngilizce ad verildiğinde de ders bulunuyor. Ninova'da sınıfı
  olmayan bir ders hata yerine boş sonuç ve açıklama döndürüyor
- Devamsızlık hesabı ders bazında kurala bakıyor (`attendance-rules.json`): en az katılım sayısı, saat sınırı ya da
  oran. Ekle-bırak dönemi sayılmıyor, staj dersleri atlanıyor, Fizik dersinde havuz kaydı esas alınıyor. Kalan hak
  hiçbir zaman eksiye düşmüyor
- Gelen kutusu tarihe göre sıralanıyor

### İyileştirmeler

- Varsayılan olarak yalnızca günlük araç grupları açık: `ninova`, `files`, `obs`, `mail`, `planning`, `moodle`
  ve özet araçları (`get_digest`, `get_week_overview`). Diğer gruplar `NINOVA_TOOLSETS=all` ya da
  `NINOVA_TOOLSETS=default,<grup>` ile açılıyor. `itu-mcp setup` Claude Code'u `all` ile kuruyor. Eski
  davranış için `NINOVA_TOOLSETS=all`
- Araç listesi varsayılan kurulumda %60 kısaldı (1.7.1'de 171 bin, şimdi 68 bin karakter); tüm gruplar açıkken
  134 bin karakter. Uzun açıklamalar kısaltıldı; güvenlik ve "bunun yerine şunu kullan" cümleleri duruyor
- Kütüphane kataloğu tarayıcı doğrulaması istediğinde anlaşılmaz bir adres hatası yerine bunu söylüyor
- README'ye, asistanına yapıştırıp kurulumu ona yaptırabileceğin bir metin eklendi
- Kapalı bir araç grubu sohbet sırasında açılabiliyor: `list_toolsets` grupları ve açık olup olmadıklarını
  listeliyor, `enable_toolset` bir grubu sunucuyu yeniden başlatmadan açıyor ve istemciye araç listesinin
  değiştiğini bildiriyor (`tools/list_changed`). `NINOVA_DISABLED_TOOLSETS` ile kapatılan gruplar açılmıyor,
  yazma araçlarının kendi ayarları geçerli kalıyor. Yalnız yerel sunucuda var
- Yeni OBS okuma araçları: ekle/bırak geçmişi, OBS duyuruları, ders anketleri, akademik takvim, seçmeli grup
  dersleri, mikro kredi belgesi, çift ana dal ve yan dal mezuniyet durumu, not dağılımı, mezuniyet töreni
- Yeni OBS yazma araçları, her biri önizleme ve onay koduyla: kayıt taslağını silme, iletişim bilgisi ekleme,
  düzenleme ve silme, fotoğraf yenileme, mezuniyet töreni katılımı ve misafirler. Varsayılan açık; ayarları `0`
  yapılınca kapanıyor. Gerçek ders kaydı (`obs_submit_course_registration`) varsayılan kapalı,
  `NINOVA_OBS_REGISTRATION_SUBMIT=1` ile açılıyor
- Yeni portal araçları: kampüs etkinlikleri, staj duyuruları ve bilgileri, burs başvuruları, yurt başvuruları
- Yeni `itu_sites` grubu: akademi.itu.edu.tr akademisyen arama ve profilleri, yarı zamanlı öğrenci işi
  duyuruları, esasları ve birimleri
- Yeni `calendar` grubu: sınav, quiz ve teslimleri İTÜ webmail'in CalDAV takvimine yazıyor; iPhone bu takvime
  bir kez eklenince her şey orada görünüyor. Aynı etkinlik iki kez yazılmıyor, değişenler güncelleniyor
- Duyuru listelerinde tarih (`date`, `date_iso`), Ninova yoklamasında girilmemiş haftalar (`not_entered`),
  eski dönem sınıfları OBS kaydına göre ilk eşitlemeden itibaren atlanıyor
- Final tahmini açık kalan kısım için sınav bileşenlerini esas alıyor ve tek sayı yerine aralık veriyor
- Yeni `kovan` grubu: İTÜ Kovan dosya bulutunda listeleme, ada göre arama, dosya metni okuma, indirme, kota ve
  paylaşımlar. Yükleme, klasör açma, taşıma, çöp kutusuna silme ve herkese açık bağlantı da var; her biri önce
  önizleme ve onay kodu istiyor, tekrar denenmiyor. Yalnızca sunucunun `downloads` klasöründeki dosyalar
  yüklenebiliyor. Açık gelir, `NINOVA_KOVAN_WRITES=0` ile kapanır. Uzak sunucuda
  sunulmaz
- Yeni `get_digest`: mail, duyuru, not, teslim, yoklama, fizik havuzu ve Turnitin makbuzları tek çağrıda. En başta
  son özetten beri değişenler var: yeni not, yeni ya da düzenlenmiş duyuru (değişen satırlarla), ertelenen teslim,
  yeni girilen yoklama. "Güncel" istendiğinde asistan önce bunu çağırıyor
- Yeni `get_grades_overview`: Ninova, OBS ve fizik havuzu notları tek tabloda; ortalama, standart sapma, sıra ve
  z-skoru kaynak verdiğinde. Fizik II'de 8 kısa sınavın en iyi 7'si hesaplanıyor
- `estimate_relative_grade` yalnızca ders adıyla çağrılabiliyor: ağırlıkları ve sınıf istatistiklerini kendisi
  topluyor, DD'den AA'ya her harf için finalde gereken notu iki yönteme göre veriyor
- Haftalık özette sınavın yeri ve saati, aynı dersin Ninova duyurusunda yazıyorsa oradan tamamlanıyor; quiz ve
  sınavlarda `online` ve `attendance_required` alanları var
- Teams bildirim maillerinde mesajın kısa önizlemesi, `pool_get_physics_record(section="syllabus")` ile Fizik
  izlencesi metin olarak, eski dönem sınıfları eşitlemeden çıkarılıyor
- Sınav takvimi dışa aktarımında bitiş saati bilinmeyen sınavlar 2 saat sayılıyor ve "süre bilinmiyor" diye
  işaretleniyor
- `mail_send` ve `mail_save_draft` düz metnin yanında biçimli (HTML) bir sürüm de gönderebiliyor. Düz metin
  yedek olarak kalıyor; betik, çerçeve ve form içeren HTML reddediliyor
- Biçimli maillere logo ya da imza görseli gömülebiliyor (`inline_images`). Gömülü görseller, dışarıdan
  yüklenen görsellerin aksine mail programlarınca engellenmiyor
- `formatted=true` maili İTÜ logolu bir karta koyuyor ve altına OBS'den alınan imzayı ekliyor: ad, bölüm,
  öğrenci numarası ve İTÜ adresi. Logolar İTÜ'nün resmi kurumsal kimlik paketinden ilk kullanımda indiriliyor.
  Kişisel site `NINOVA_MAIL_SIGNATURE_WEBSITE` ya da `mail-signature.json` ile eklenebiliyor. Asistan yeni
  bir maili önizlemeden önce biçimli mi düz mü gönderileceğini soruyor

## v1.7.1

### Düzeltmeler

- Çerezler bayatlayınca İTÜ girişi ile Ninova isteği birbirine geri yollayıp yönlendirme döngüsüne
  giriyordu. Giriş formu hiç görünmediği için oturum yenilenmiyor, uzun çalışan sunucuda her Ninova ve
  OBS isteği `refresh_session` çağrılana kadar aynı hatayla düşüyordu. Artık döngüde tüm çerezler atılıp
  bir kez sıfırdan giriş yapılıyor ve istek tekrarlanıyor. Yalnızca GET istekleri tekrarlanır
- Döngü aynı sayfa üçüncü kez görülünce yakalanıyor; İTÜ'ye boşuna on istek gitmiyor. Normal girişte bir
  sayfa en çok iki kez görülüyor. Giriş sitesi her adımda yeni bir oturum kodu ürettiği için adresler
  hiç tekrar etmiyor, bu yüzden sayfa olarak sayılıyor
- Döngü sürerse beş dakikada en fazla bir kez otomatik giriş yapılıyor, şifre art arda gönderilmiyor.
  `refresh_session` beklemeden giriş yapar
- Döngü olduğunda geçtiği sayfalar sorgu kısmı olmadan loga yazılıyor

## v1.7.0

### Yeni araçlar

- **Mail arama:** `mail_search` gönderen, alıcı, konu, içerik, tarih, okunmamış, yıldızlı ve ekli
  filtreleriyle kutudaki en eski maile kadar arar. Tek klasörde ya da hepsinde çalışır, Türkçe büyük
  ve küçük harfleri doğru eşler. `mail_list_folders` klasörleri, `mail_get_thread` bir yazışmanın
  gelen ve giden tüm maillerini getirir
- **Mail yazma:** `mail_save_draft` taslak kaydeder. `mail_send` yeni mail, yanıt
  ya da iletme gönderir: önce önizleme ve onay kodu döner, aynı kodla onaylanmadan göndermez.
  `mail_update` okundu, yıldız, taşıma ve çöpe atma yapar, kalıcı silme yoktur. Kapatmak için
  `NINOVA_MAIL_WRITES=0`. Uzak sunucuda sunulmaz
- **`get_course_equivalences`:** OBS'nin resmi ders denklik tablosu. Giriş gerekmez
- **`get_week_overview`:** önümüzdeki günler tek listede. Ninova teslimleri, Moodle, finaller, fizik havuz
  sınav ve kısa sınavları, devamsızlık riski ve önemli mailler. Okunamayan kaynağı ayrıca söyler.
  `weekly_briefing` akışı da artık bunu kullanıyor
- **`get_attendance_overview`:** her derste kaç saat devamsızlık hakkı kaldığı. OBS kaydını Ninova'daki
  dönem toplamıyla birleştirir, fizikte havuz sitesinin en az ders şartını da gösterir

### İyileştirmeler

- GANO simülasyonu, not dışa aktarma ve kalan ders planı artık OBS'nin resmi denklik tablosuna bakıyor.
  Tablo okunamazsa eskisi gibi ad ve krediye göre eşliyor
- `itu-mcp connect` Codex (ChatGPT masaüstü dahil), VS Code/GitHub Copilot ve Google Antigravity'yi de bağlıyor
- `setup`, `connect` ve `doctor` terminalde logo, renk ve gerçek adımları sayan bir ilerleme çubuğu gösteriyor.
  Çıktı bir dosyaya ya da başka bir programa gidiyorsa düz metin kalıyor
- Moodle takvimi 50'den yüksek sınırla istendiğinde hata veriyordu, düzeltildi
- Mail ekleri: PDF ve görsellerin yanında DOCX, PPTX, TXT, CSV ve MD de okunuyor

## v1.6.0

### Yeni araçlar

- **`pool_get_physics_record`:** Fizik havuz sitesinin (fizikhavuz) öğrenci sayfaları: yoklama ve kısa
  sınav notları, sınav sonucu ve cevaplar, sınav salonu, önerilen sorular ve çıkmış sınavlar, itirazlar.
  Site İTÜ kullanıcı adı ve öğrenci numarası ister. Kullanıcı adı `NINOVA_USERNAME`'den, numara
  OBS'den (ya da `NINOVA_OBS_STUDENT_NUMBER`) gelir, yeni ayar gerekmez. Yalnızca kendi kaydın okunur,
  numara sonuçlarda ve hatalarda görünmez, itiraz gönderilmez

## v1.5.0

### Yeni araçlar

- **Hocametre:** notkutusu.com'daki öğrenci puanları ve yorumları. `hocametre_search_instructors`
  hoca arar, `hocametre_get_instructor` bir profilin puanlarını (not paylaşımı, yardımseverlik,
  ödev, yoklama, anlatım; 1-5, oy sayılarıyla) ve son yorumlarını getirir.
  `hocametre_lookup_instructors` aynı hocanın kopya profillerini bulup oy ağırlıklı birleşik puan
  verir. `hocametre_rate_course_sections` bir dersin OBS'deki şubelerini hocalarının puanlarıyla
  yan yana koyar. Giriş gerekmez; yalnızca hoca adları gönderilir, öğrenciye ait bir şey gitmez.
  Sonuçlar 6 saat önbellekte tutulur (`NINOVA_HOCAMETRE_CACHE_TTL_SECONDS`). Resmi İTÜ kaynağı
  değildir. Paylaşılan uzak (HTTP) sunucuda sunulmaz

## v1.4.0

### Yeni araçlar

- **`library_search_databases`:** Kütüphanenin lisanslı makale, dergi ve e-kitap veritabanlarında
  (yaklaşık 250) konuya göre arama. Ödev için kaynak ararken IEEE Xplore, JSTOR, Scopus gibi
  hangi veritabanına bakılacağını söyler. Ad, konu, yayıncı ve açıklamada arar, Türkçe harfleri
  ayırt etmez, kampüs içi ve OpenAthens kampüs dışı bağlantıyı verir. Giriş gerekmez
- **`library_get_account` ve `library_list_loans`:** Yeni kütüphane kataloğunda (Sirsi) artık çalışıyor.
  Üniversite numarası ve ayrı kütüphane PIN'i ister (`NINOVA_LIBRARY_ID`, `NINOVA_LIBRARY_PIN`),
  Ninova şifresi kullanılmaz. Şimdilik giriş ve hesap durumu okunuyor. Katalog ödünç ve ayırtma
  listelerini sayfadan sonra ayrı bir istekle yüklüyor, bu istek henüz çözülmedi. Liste
  okunamadığında sayı boş bırakılıp uyarı veriliyor, "0" denmiyor. Yenileme ve ayırtma yok
- **`search_articles`:** Makale düzeyinde arama (OpenAlex açık indeksi): başlık, yazarlar, dergi,
  yıl, özet, DOI, atıf sayısı, açık erişim linki. Her sonuçta İTÜ OpenAthens linki var, tarayıcıda
  kütüphane hesabıyla tam metne gider. Yıl, açık erişim, tür ve sıralama filtreleri. Giriş gerekmez,
  isteğe bağlı `NINOVA_OPENALEX_API_KEY` ile kendi günlük kotası olur
- **`proquest_search` (varsayılan kapalı):** İTÜ'nün ProQuest aboneliğinde kütüphane hesabıyla
  (OpenAthens) arama. Çağrı başına bir sayfa (en çok 20 sonuç), istekler arası bekleme, günlük
  arama sınırı (`NINOVA_PROQUEST_DAILY_SEARCHES`, varsayılan 40). Tam metin indirmez, İTÜ linki
  verir. Şifre yalnızca login.openathens.net adresine gider. Lisans kişisel araştırma içindir;
  açmak için MCP istemci ayarında `NINOVA_PROQUEST_ENABLE=1` gerekir, otomatik bulunan `.env` açamaz

### Güvenlik

- ProQuest girişinde şifre yalnızca İTÜ'nün OpenAthens sayfasına (`/auth/itu.edu.tr/`) gider; aynı
  sunucudaki başka bir kurumun giriş formuna gönderilmez. `proquest_search` uzak (HTTP) sunucuda
  sunulmaz. Veritabanı ve makale sonuçlarında yalnızca http(s) bağlantıları döner

### Düzeltmeler

- Duyurusu olmayan Ninova derslerinde (ör. CEN 322E, CEN 500) duyuru sayfası `scope_content_not_recognized`
  hatası veriyordu. Ninova bu durumda "duyuru yok" yazmıyor, içerik bölümünde yalnızca başlık kalıyor.
  Bu boş sayfa artık `empty_announcement_page` olarak tamam sayılıyor. Başka içerik varsa hâlâ "tanınmadı" der
- ProQuest aynı sorguyu 30 dakika önbellekten veriyor, günlük hakkı harcamıyor. Bekleme yalnızca
  aramalar arasında, giriş adımları arasında değil. Kütüphane hesabı girişte açılan sayfayı tekrar istemiyor

## v1.3.0

### Yeni araçlar

- **İTÜ Moodle:** `moodle_list_courses`, `moodle_get_course`, `moodle_get_announcements`,
  `moodle_get_upcoming_events` ve `moodle_read_resource`. Moodle (moodle.itu.edu.tr) Ninova gibi
  girisv3 ile değil kendi formuyla açılıyor ama aynı İTÜ kullanıcı adı ve şifreyi kabul ediyor, yeni
  bir ayar gerekmiyor. Şifre yalnızca moodle.itu.edu.tr adresine gönderilir, yönlendirmeler de aynı
  sunucuyla sınırlı. Oturum bellekte tutulur, süresi dolunca bir kez yeniden giriş yapılır
- **Havuz dersi siteleri:** `pool_list_documents` ve `pool_read_document`. Fizik, kimya ve matematik
  havuz sitelerindeki (fizikhavuz, kimyahavuz, mathavuz) izlence, kısa sınav rehberi ve ders sayfaları
  listelenip okunuyor (örn. `FIZ 102E`). Herkese açık, giriş gerekmiyor
- **PPTX okuma:** `read_resource_text` artık `.pptx` dosyalarını da okuyor (slayt sırasıyla metin ve
  konuşmacı notları). Dosya XML ayrıştırıcıdan geçirilmiyor, boyut ve slayt sayısı sınırlı. Yalnızca
  görsel içeren slaytlar için uyarı verilir, eski `.ppt` biçimi için `.pptx` olarak kaydetme önerilir
- Yeni `moodle` araç grubu (`NINOVA_TOOLSETS` / `NINOVA_DISABLED_TOOLSETS` ile açılıp kapatılır)

- **`mail_list_sent`:** İTÜ Mail'de gönderilmiş iletilerin başlıklarını listeler. `mail_get_message`
  ve `mail_get_attachment` artık `mailbox="SENT"` alıyor, varsayılan hâlâ gelen kutusu. Gönderilmiş
  klasörü sunucunun bildirdiği role ya da bilinen adlara göre bulunur, bulunamazsa
  `NINOVA_MAIL_SENT_MAILBOX` ile belirtilir. Her şey salt okunur, uzak sunucuda posta yine ayrıca
  açılmadıkça kapalı ([@tzi4](https://github.com/tzi4), #11)

### Testler

- Bilinmeyen istem ve kaynak testleri artık doğru hata mesajını bekliyor, araç kaydı denetimleri tek
  yerde toplandı ([@tzi4](https://github.com/tzi4), #12)

## v1.2.1

### Düzeltmeler

- Birden fazla öğrenci kaydı olan hesaplarda (yatay geçiş, çift anadal) OBS girişten sonra bir
  kimlik seçim ekranı gösteriyor ve bütün `obs_*` araçları hata veriyordu. Artık durumu "Aktif"
  olan tek kayıt kendiliğinden açılıyor. Birden fazla aktif kayıt varsa ya da başka bir kayıt
  kullanılacaksa `NINOVA_OBS_STUDENT_NUMBER` ayarına öğrenci numarası yazılır. Personel
  kimlikleri seçilmez
- Herkese açık OBS sayfaları, sunucu karakter kümesini bildirmediğinde önce UTF-8 olarak okunuyor.
  Eskiden kodlama tahmin ediliyordu ve kısa cevaplarda Türkçe harfler bozulabiliyordu
- CI testleri `pytest` ile çalışıyor. Bütün sayfa çıktısını özet olarak saklayan ayrıştırıcı
  kayıtları yalnızca kaydedildikleri Python ve libxml2 sürümünde karşılaştırılıyor

## v1.2.0

### Yeni araçlar

- **`obs_simulate_cumulative_gpa`:** "Bu dönem hepsinden BB alırsam genel ortalamam kaç olur?"
  sorusunu tek çağrıda yanıtlar. Mevcut GANO'yu kendi OBS kaydından yeniden kurar, her geçmiş
  dönemin resmi genel ortalamasıyla karşılaştırır, sonra kayıtlı derslere verilen notları uygular
  - Tekrar alınan ders eski notun yerine geçer, kredi ikinci kez eklenmez. Geçilmiş bir dersi
    yükseltmek için tekrar almak da aynı şekilde hesaplanır
  - Kodu değişmiş dersler (aynı ad ve kredi, farklı kod) yalnızca resmi dönem ortalamaları bunu
    gerektiriyorsa eşdeğer sayılır. Kullanılan her eşdeğerlik gerekçesiyle sonuçta listelenir
  - Seçmeli derslerde `kredisi` ile `sayilanKredi` farklıysa doğru ağırlık o dönemin resmi
    ortalamasına göre seçilir. Karar verilemezse sonuç aralık olarak verilir
  - `projected_grades` ders kodu ya da CRN ile not alır, `default_grade` adı geçmeyen tüm kayıtlı
    derslere uygulanır, `extra_courses` şu an kayıtlı olmayan varsayımsal dersleri ekler
  - Kredisi bulunamayan ders tahmin edilmez, sonuç eksik olarak işaretlenir. Eşleşmeyen ders
    anahtarı ya da geçersiz harf notu sessizce yok sayılmaz
  - Salt okunur bir tahmindir, resmi sonuç değildir

- **`export_table`:** dönem notları, tüm notlar, haftalık program ve ödev teslim tarihleri CSV
  olarak alınabiliyor (`dataset`: `term_grades`, `all_grades`, `weekly_schedule`, `deadlines`)
  - Dosya Türkçe Excel'de doğru açılacak biçimde yazılır: UTF-8 BOM, `;` ayraç, ondalık virgül
  - `all_grades` her denemenin ortalamaya sayılıp sayılmadığını da yazar (`Sayılıyor`,
    `Tekrar edildi`, `Ortalamaya girmez`)
  - Ders ve ödev başlıkları üniversite sayfalarından geldiği için formül gibi başlayan hücrelerin
    önüne `'` konur
  - Varsayılan olarak metni döndürür. `save=true` dosyayı indirme klasöründeki `exports` altına,
    var olanın üzerine yazmadan kaydeder. 200 KB'ı aşan metin satır sınırında kesilir
  - Dosya yazabildiği için uzak HTTP sunucusunda yayınlanmaz. Excel (xlsx) ve PDF çıktısı yoktur
- **`search_content`:** daha önce çekilmiş duyuru, ödev, mesaj panosu başlığı, dosya adı ve
  okunmuş ya da indirilmiş dosya metinlerinde yerel arama yapar
  - Türkçe harfler ve büyük küçük harf fark etmez (`sinav`, `SINAV`, `sınavda` aynı sonucu bulur)
  - Ninova'ya istek atmaz, giriş gerektirmez. Dizin yalnızca bu bilgisayarda, durum klasöründeki
    `search.sqlite3` dosyasında durur. Temizlemek için dosyayı silmek yeterli
  - Hiç okunmamış bir dosya yalnızca adıyla bulunur
- **Değişiklik özeti:** `sync_all_courses` sonucunda artık `change_summary` var: derse göre
  gruplanmış kısa satırlar ("Yeni duyuru: ...", "Teslim tarihi değişti: ...", "Not girildi: ...").
  Aynı özet geçmiş için `get_updates(summary=true, since="2026-10-05")` ile alınır

### Kurulum komutları

- **`itu-mcp setup`:** İTÜ kullanıcı adını ve şifresini sorar, işletim sisteminin anahtar zincirine
  kaydeder. İstenirse girişi hemen dener
- **`itu-mcp connect [claude-desktop|claude-code|cursor|all] [--dry-run]`:** sunucuyu asistan
  ayarına şifresiz ekler. Yalnızca `mcpServers.itu` değişir, zaman damgalı yedek alınır, geçerli
  JSON olmayan dosyaya dokunulmaz. Kayıtta düz metin şifre varsa çıkarmadan önce sorar
- **`itu-mcp doctor [--online]`:** Python ve paket sürümü, giriş bilgilerinin kaynağı, anahtar
  zinciri, durum klasörü, ayar dosyalarındaki düz metin şifre ve kayıtlı asistanlar için satır
  satır OK / UYARI / HATA ve çözüm adımı verir. Ağa yalnızca `--online` ile çıkar
- **`itu-mcp logout [--forget-password]`:** kayıtlı oturumu, istenirse anahtar zincirindeki
  bilgileri siler
- Giriş bilgileri tek yerden çözülüyor: önce ortam değişkenleri, sonra `.env` dosyası, sonra
  anahtar zinciri. `keyring` kurulu değilse davranış eskisiyle aynı. Düz metin ve dosya tabanlı
  `keyring` arka uçları kabul edilmez. `NINOVA_KEYRING=0` anahtar zinciri aramasını kapatır
- `itu-mcp[keyring]` isteğe bağlı eki eklendi

### Düzeltmeler
- "Önlisans" ve "Lisansüstü 2. Öğretim" ders programı HTTP 500 veriyordu. OBS bu iki program
  tipini Türkçe harfsiz anahtarla (`OL`, `LUI`) bekliyor, artık öyle gönderiliyor
- Program tipi adlarında büyük küçük harf ve Türkçe karakter farkı önemsiz (`lisansustu 2`,
  `ONLISANS`). Tanınmayan değer için hata kabul edilen adları sayıyor
- Arşivde Türkçe harfli ders kodları (`işl 101`, `ISL 101`, `İŞL101`) aynı derse çıkıyor
- `obs_simulate_cumulative_gpa`: kredisi kesinleşmeyen dersler için verilen `gpa_range`, yalnızca
  resmi dönem ortalamasıyla çelişmeyen seçeneklerden hesaplanıyor, aralık gereksiz geniş çıkmıyor

- `obs_calculate_gpa` ve diğer OBS araçlarında `semester` artık sayı olarak gönderilen dönem
  kodunu kabul ediyor (`202410`). Tırnaklı ve ondalıklı yazımlar da tanınıyor, tam kod ya da
  kimlik eşleşmesi ad parçası eşleşmesinden önce geliyor
- `obs_calculate_gpa`: `projected_grades` anahtarı olarak CRN kabul ediliyor. Eşleşmeyen
  anahtarlar `unmatched_projected_keys`, `valid_projected_keys` ve `projection_status` alanlarıyla
  bildiriliyor
- `obs_calculate_gpa`: bu dönem kayıtlı olunan dersin kredisi, ders planında yalnızca başka bir
  dönemin satırı varsa da bulunuyor
- `obs_calculate_gpa`: seçmeli yuvayı dolduran derste `kredisi` ile `sayilanKredi` farklıysa
  resmi dönem ortalamasını veren değer kullanılıyor. Karar verilemeyen dersler `credit_ambiguity`
  alanında adlandırılıyor
- `obs_calculate_gpa`: bütün derslerin başarısız olduğu dönemde resmi ortalama (0.00) artık
  "yok" sayılmıyor
- `obs_calculate_gpa`: her ders için `attempts` alanı aynı dersin diğer dönemlerdeki notlarını
  ve farklı kodla alınmış olası eşdeğer başarısız denemeleri gösteriyor
- README'deki "hepsinden BB alırsam" örneği genel ortalamayı veremeyen araca işaret ediyordu

### Canlı denemelerde bulunan düzeltmeler

Araçlar gerçek bir öğrenci hesabıyla ve girişsiz olarak yaklaşık 200 soruyla denendi. Bulunan
hatalar aşağıda, alan alan.

#### Ortalama ve planlama

- `calculate_target_gpa`: yeni `retakes` parametresi. Tekrar alınan ders eski notunun yerine
  geçer ve kredi eklemez. Tekrar bilgisi verilmediğinde sonuç bu varsayımı `assumption` alanında
  söyler
- `obs_simulate_cumulative_gpa`: yeni `target_gpa` parametresi. Kayıtlı derslerin hepsinde
  gereken en düşük ortak harf notunu, hedefe AA ile bile ulaşılamıyorsa ulaşılabilir en yüksek
  ortalamayı verir
- `check_course_conflicts`: bölüm verilmediğinde artık sessizce BLG taranmıyor. CRN'lerin bölümü
  önce girişsiz ders arşivinden, kalanlar için öğrencinin kayıtlı derslerinden bulunuyor.
  Günü ve saati olmayan dersler `unscheduled_crns` ile bildiriliyor
- `plan_remaining_courses`: bu dönem alınan dersler `in_progress` listesinde ayrı gösteriliyor,
  öneriler yalnızca henüz alınmamış dersler için üretiliyor. Boş seçmeli yuvalar ve kredileri
  plana eklendi
- Dönem tahminleri: üçten az dönem kaydı olan derste artık "yalnızca Güz" gibi bir hüküm
  verilmiyor. Her iki normal dönemde açılan dersler "çoğunlukla" diye sunulmuyor, yaz okulu
  ayrı sayılıyor
- `explain_course_eligibility`: bu dönem alınan ön şartlar `in_progress_prerequisites` alanında,
  bunlar geçilirse sonucun ne olacağı `eligible_if_in_progress_passed` alanında. Bir VEYA
  grubunun seçenekleri tek kalem olarak listeleniyor
- `obs_get_graduation_remaining`: yuva kredisi ile sayılan kredi ayrıldı. Kalan kalemlerin
  toplamı `credits_remaining` ile tutmadığında fark ve sorumlu ders bildiriliyor
- `estimate_relative_grade`: puanlar doğrulanıyor (0-100). 10 puandan küçük sınıfta ve standart
  sapma 0 iken harf notu tahmini verilmiyor, nedeni söyleniyor

#### Ninova

- `get_upcoming_deadlines` artık eski kayıttan "teslim yok" demiyor. Kayıt 12 saatten eskiyse
  (`NINOVA_TRACKING_MAX_AGE_SECONDS`) dersleri kendisi yeniden okuyor. Yenileme başarısız olursa
  eski veri `stale_snapshot` olarak işaretlenip hatayla birlikte dönüyor. `get_updates` ve
  `get_course_overview` de verinin yaşını bildiriyor
- `get_course_attendance`: henüz girilmemiş haftalar devamsızlık sayılmıyor. Kepler tablosu
  "yok" ile "girilmedi"yi ayırmadığı için belirsiz haftalar `unmarked_or_absent`, gelecek
  haftalar `future` olarak ayrılıyor
- Pano: ders kodu artık şube adından okunmuyor (yıl içeren şube adı ders numarası sanılıyordu).
  Aynı dersin iki şubesi `section` ve `crn` ile ayırt ediliyor, tarih aralıkları başlangıç ve
  bitiş olarak ayrıldı
- Ders arama esnekleşti: bitişik ya da küçük harfli kod (`cen354e`), harf eki farkı
  (`ING 201` / `ING 201A`), CRN ve Roma/Arap rakamlı ad (`fizik 2`) tek bir derse denk geliyorsa
  kabul ediliyor ve `matched_by` ile belirtiliyor. Birden fazla aday varsa araç seçim yapmıyor,
  adayları listeliyor
- `crawl_course` bozuk bir bağlantıda durmuyor, bağlantıyı `skipped` listesine yazıp devam ediyor
- Aynı kodu paylaşan iki şubede ödev yükleme alanları ders bağlantısıyla bulunabiliyor
- `compact=true` başlık ve bağlantı metinlerini silmiyor
- Boş duyuru ve ödev sayfalarında yanlış "sayfa düzeni değişmiş olabilir" uyarısı kaldırıldı
- Duyuru metni sayfanın yardım kutusu olmadan dönüyor, duyuru ve pano tarihlerine ISO alanları
  eklendi
- `download_resource` uzantısız verilen dosya adına uzantıyı sunucudan alıyor,
  `read_resource_text` uzantısı bilinmeyen dosyayı içeriğinden tanıyor

#### OBS ve Portal

- Dönem adı gevşek verildiğinde (`"bahar"`) artık en eski eşleşen dönem sessizce seçilmiyor:
  en güncel dönem kullanılıyor ve sonuç bunu söylüyor. Belirsiz sorgular adayları listeleyen bir
  hata veriyor
- `obs_get_notifications`: bildirimler okunamadığında boş liste yerine `status: "unavailable"`
  ve neden dönüyor
- `obs_get_attendance`: yoklama girilmemiş sınıf `no_attendance_recorded` durumu ve açık bir
  mesajla bildiriliyor
- `obs_get_profile`: e-posta, telefon, adres, doğum bilgileri ve anne/baba adı da varsayılan
  olarak gizleniyor. Gizlenen alanlar `redacted_fields` içinde listeleniyor
- `obs_get_registration_draft`: `room` artık kapı tabelasını (ör. A36) veriyor, takvimdeki ders
  kodu branşla birlikte
- `obs_get_registration_status`: boş kalan `enrollment_status` dolduruluyor. Son güz ya da bahar
  döneminin ortalaması `last_regular_term` olarak eklendi
- `obs_get_help_tickets`: listedeki tarih artık `age` değil `list_date`. Liste görünümünde
  bulunmayan alanlar eksik sayılmıyor
- `get_cafeteria_menu`: aynı yemekte tekrarlanan alerjenler tek kez listeleniyor
- Kota ve kampüs kartı çıktılarına sayısal ve etiketli alanlar eklendi

#### Akademik takvim ve kampüs

- `get_academic_calendar` artık yalnızca görüntülenen ayı değil, akademik yılın tamamını okuyor.
  Türkçe sorgular çalışıyor (`dersten çekilme`, `cekilme`), her etkinlik iki dilde dönüyor.
  Etkinliklerin iki kez gelmesi ve çözülmemiş HTML kodları giderildi
- Takvim sonucuna `terms` alanı eklendi: dönem bazında derslerin ilk ve son günü.
  `export_course_schedule_ics` bu tarihleri kendisi buluyor
- `get_shuttle_schedule` 404 hatası giderildi, araç SKS'nin yeni ring servis sayfasını okuyor
- `get_itu_announcements` ana site duyurularını yeniden okuyor, duyurular kaynaklar arasında en
  yeniden eskiye sıralanıyor
- `search_campus_locations` her bina kodunu bir kez listeliyor, bina içi kodlar `sub_locations`
  altında
- `get_sports_facility_hours` saatleri `HH:MM` biçimine çeviriyor, kapalı günleri ayrı veriyor

#### Ders programı ve arşiv

- `find_open_course_sections` rezervasyon kontenjanlarını hesaba katıyor: `available_seats`
  yalnızca öğrencinin alabileceği yerleri sayar. Yeni `program_code` parametresiyle kendi
  programına ayrılan yerler de eklenir. Toplam boş yer `total_free_seats` alanında
- Ders programında yer tutucular (`-`, `--`, `Detay`) artık veri olarak dönmüyor
- `find_empty_classrooms` gün adını Türkçe ve İngilizce, kısaltmalı ve aksansız kabul ediyor.
  Saat `10`, `10.00`, `9:45` biçimlerinde verilebilir
- CRN, ders numarası ve dönem kodu alan araçlar sayı olarak gönderilen değerleri kabul ediyor
- Arşiv: kayıtlı sayısı hiç alınmamış dönemlerin (ör. 2025-2026 Güz) sıfırları artık ölçüm
  sayılmıyor, ortalama ve karşılaştırmalardan çıkarıldı
- Arşiv: dönem parametresi arşiv kodunu (`2025-2026-guz`), OBS dönem kodunu (`202610`) ve dönem
  adını kabul ediyor. `archive_fill_rate` ders koduyla verilen dönemi artık yok saymıyor
- Arşiv: bölüm kodu değişmiş dersler için `same_course_other_codes` alanı (ör. CEN 411E için
  BLG 411E). Öğretim üyesi duyurulmamış şubeler kişi olarak listelenmiyor
- Arşiv: `archive_compare_terms` farklı öğrenim düzeylerini kapsayan dönemleri bildiriyor ve
  yalnızca ortak düzeyi karşılaştırıyor
- Arşiv: ders adı araması aksan ve kelime sırasından bağımsız. Dizin İngilizce verilen derslerin
  yalnızca İngilizce adını tuttuğu için Türkçe sorguda boş sonuç nedenini söylüyor
- `build_degree_plan`: AKTS artık sayı, dersler bir kez listeleniyor
- `obs_search_courses` her ders kodu için tek ve temiz bir kayıt döndürüyor

### Sadeleştirme sırasında bulunan hatalar

Kod sadeleştirilirken (en karmaşık fonksiyon 64'ten 15'e indi, `parsing.py` ve `obs_client.py`
alanlara bölündü) fark edilen hatalar ayrı bir turda düzeltildi.

- **Ödev yükleme sonucu:** `submit_assignment` artık yalnızca seçilen dosya alanına bakarak karar
  veriyor. Sayfanın başka yerindeki "yüklediniz" gibi ifadeler başarı sayılmıyor. Yeni `status`
  alanı: `uploaded`, `not_confirmed` (Ninova'dan elle kontrol et) ya da `failed`. `ok` yalnızca
  `uploaded` için doğru. Var olan dosya değiştirilirken tarih ya da ad değişmediyse başarı
  bildirilmiyor
- **Profil gizleme:** büyük İ ile başlayan etiketler ("İkamet") ve "E-Posta", "Tel No" gibi
  yazımlar artık tanınıyor. Hassas bir iletişim satırının bütün metin alanları gizleniyor. Hangi
  alanda olursa olsun e-posta, Türkiye telefon numarası ve 11 haneli kimlik numarası
  maskeleniyor. Öğrenci numarası, CRN, dönem kodu ve tarihlere dokunulmuyor
- **Portal bildirimleri:** `obs_get_notifications` servisi sayfanın kendi gönderdiği `all`
  parametresiyle çağırıyor ve artık bildirimleri döndürüyor. Yeni `include_all` parametresi,
  `unread_count`, `is_read`, `summary`. Bir bildirimin tam metni yalnızca `notification_id` ile
  istenince döner
- **İki GANO aracı aynı kararı veriyor:** `obs_calculate_gpa` ile `obs_simulate_cumulative_gpa`
  seçmeli ders kredisini, ders adı karşılaştırmasını, plan satırı okumayı ve senaryo anahtarı
  eşleştirmesini artık tek bir yerden (`gpa_common`) alıyor. İkisinin her dönem için aynı krediyi
  ve aynı ortalamayı bulduğu ortak bir testle sınanıyor
- Kredisi 0 olan dersler (BL gibi) artık "kredisi eksik" sayılmıyor. Metin olmayan not değerleri
  "tanınmayan not" yerine "henüz not yok" olarak ele alınıyor
- Takvim dışa aktarma: takvimden gelen tarihler hatalıysa hata mesajı her tarihin kaynağını
  söylüyor. Bozuk bir takvim satırı ya da okunamayan tarih artık çökertmiyor
- Kayıt durumu: sayı olarak gelen sınıf düzeyi tanınıyor, aynı başlangıç ve bitişe sahip
  pencereler tek pencere sayılıyor, boş ders satırı kanıt sayılmıyor
- Açık OBS: boş bölüm kodu rastgele bir bölüme çözülmüyor. Yalnızca rakamdan oluşan girdi (ör. bir
  CRN) ders kodu olarak çözülmüyor. Boş dönem metni en son dönem anlamına geliyor
- Pano: kendi kodu bulunamayan ders komşu dersin kodunu ve CRN'ini almıyor
- Boşluktan ibaret ödev ya da ders adı başlıksız bir ödevle eşleşmiyor
- Bir test verisinde kalmış gerçek ad sahte adla değiştirildi

### Daha kısa cevaplar

- OBS araçları varsayılan olarak kısaltılmış sonuç döndürüyor: özet önce gelir, ham OBS yanıtı
  yalnızca `include_raw=true` ile eklenir. 16 araçta aynı parametre var, sonuçtaki
  `raw_available` alanı bunu tek satırda söyler. Örnek: mezuniyet durumu 29 KB'den 4 KB'ye,
  pano 12 KB'den 3 KB'ye indi
- Başarılı OBS yanıtlarındaki `statusCode`, `resultCode`, `resultMessage` alanları sonuçtan
  çıkarıldı. Hatalı yanıtlarda ve bir cevap taşıyan kodlarda (ör. `SCCSinifOgrenciYoklamaYok`)
  korunuyor
- Türkçe ve İngilizce gelen etiketler tek dilde veriliyor, ders adları farklıysa iki dilde
  kalıyor. Dönem bilgisi sonuçta bir kez yer alıyor
- `obs_get_schedule` artık `weekly_schedule` döndürüyor: gün, saat, ders, bina ve derslik, güne
  ve saate göre sıralı
- `obs_calculate_gpa`: kredi ve not kaynağı sonuçta bir kez bildiriliyor, sabit açıklamalar araç
  tanımına taşındı, `ff_risk` ders kodlarını veriyor
- `explain_course_eligibility` sonucu kararla başlıyor
- `obs_get_registration_status` her program için `term_history` (tüm dönemlerin ortalaması)
  döndürüyor
- `archive_grade_distribution` varsayılan olarak son 6 dönemi ve yalnızca not sayılarını
  döndürüyor. Yüzdeler için `include_percentages=true`, daha fazla dönem için `limit_terms`
- Arşiv: kontenjanı hiç alınmamış dönemlerde (ör. 2022-2023 Güz) `capacity` artık 0 değil boş
  dönüyor ve dönem `capacity_not_captured` ile işaretleniyor. Geçmiş araçları bir dönemin
  verisinin alınıp alınmadığına dönem geneline bakarak karar veriyor, küçük bir branşın gerçekten
  boş şubeleri "alınmamış" sayılmıyor
- En ağır araçların varsayılan sonuç boyutu test ediliyor, boyut fark edilmeden büyüyemez

### Yükseltirken bilmen gerekenler

- `submit_assignment` sonucunda `ok: true` artık yalnızca yükleme seçilen alanda doğrulandıysa
  gelir. `status: "not_confirmed"` başarı değildir, Ninova'dan kontrol edilmelidir
- `obs_get_notifications` listesinde `content` alanı yok, tam metin `notification_id` ile gelir
- Ham OBS verisini okuyan bir betiğin varsa ilgili araca `include_raw=true` eklemen gerekir.
  `obs_calculate_gpa` içinde kaldırılan sabit alanların (`note`, `scale`, `calculated_term_gpa`,
  `credit_fallback_courses` ve benzerleri) geri alma seçeneği yoktur
- `find_open_course_sections` içinde `available_seats` anlam değiştirdi: toplam boş yer değil,
  alınabilecek yer
- `get_upcoming_deadlines` kayıt eskiyse kendiliğinden istek atabiliyor
- `get_academic_calendar` filtresiz çağrıldığında son 14 gün ile önümüzdeki 90 günü listeliyor
- `obs_get_profile` daha fazla alanı gizliyor. Görmek için `NINOVA_ALLOW_SENSITIVE_OUTPUT=1`
  gerekiyor
- `check_course_conflicts` sonucunda `error` alanı yerine `status` var
- `estimate_relative_grade` 10 puandan az sınıfta harf notu vermiyor

## v1.1.0

### Güvenlik

- **Yazma işlemlerinde kullanıcı onayı:** `submit_assignment` ve `obs_save_registration_draft`
  artık göndermeden hemen önce MCP elicitation ile kullanıcıya doğrudan soruyor. Modelin
  verdiği `confirm=true` bu soruyu atlatamaz. Reddetme, pencereyi kapatma ve geçersiz yanıtta
  hiçbir şey gönderilmez
- Elicitation desteklemeyen istemcilerde eski davranış sürer, sonuçta
  `confirmation.method = "argument_only"` yazar
- Yeni `NINOVA_REQUIRE_ELICITATION=1` ayarı, onay penceresi gösteremeyen istemcilerde yazma
  işlemini reddeder. Varsayılan kapalı. `true`, `yes` ve `on` da kabul edilir, tanınmayan bir
  değer hata verir ve yazma yapılmaz

#### Ağ sınırı

- **Host denetimi gerçekten gönderilen adres üzerinden yapılıyor:**
  `https://baska.example\@ninova.itu.edu.tr/` gibi bir adres `urlparse` için Ninova, `requests`
  için başka bir sunucuydu ve istek o sunucuya gidiyordu. Artık adres `requests`'in hazırladığı
  haliyle doğrulanıyor. Ters eğik çizgi, boşluk, kontrol karakteri ya da `kullanici@` içeren
  adresler ve yönlendirmeler hiçbir istek gönderilmeden reddediliyor
- **Araç argümanı host seçemiyor:** `read_page`, `download_resource`, `read_resource_text`,
  `snapshot_page`, `diff_snapshot`, `crawl_course`, `get_assignment_upload_slots` ve
  `submit_assignment` yalnızca `ninova.itu.edu.tr` adreslerini kabul ediyor. `*.itu.edu.tr` sonek
  eşleşmesi kaldırıldı. Portal, OBS ve yardım masasına yalnızca kendi araçlarının sabit
  adreslerinden erişilir. Giriş zincirine yeni bir İTÜ sunucusu eklenirse
  `NINOVA_EXTRA_SSO_HOSTS` ile tanıtılır
- **Şifre yalnızca giriş sayfasına gidiyor:** giriş formu `girisv3.itu.edu.tr` dışında bir yerde
  görünürse şifre gönderilmiyor, tarayıcıyla giriş de aynı denetimi yapıyor. Yönlendirme, giriş
  formunu ya da yüklenen dosyayı başka bir sunucuya taşıyamıyor
- İTÜ Mail yalnızca `imap.itu.edu.tr:993` adresine bağlanıyor. Başka bir `NINOVA_MAIL_HOST` ya
  da `NINOVA_MAIL_PORT` değeri bağlantı kurulmadan reddediliyor
- Ders arşivi araçları dönem ve branş kodunu istek göndermeden önce biçim olarak doğruluyor

#### Dosya sınırı

- `read_resource_text(path=...)` yalnızca indirme klasörünü (`~/.ninova_state/downloads`)
  okuyor. `download_resource` ve `obs_download_transcript` yalnızca oraya yazıyor.
  `diff_snapshot(snapshot_path=...)` yalnızca anlık görüntü klasörünü okuyor. Oturum dosyası ve
  durum klasörünün diğer dosyaları hiçbir koşulda okunamıyor. Başka klasörler yalnızca
  `NINOVA_EXTRA_READ_DIRS` ve `NINOVA_EXTRA_DOWNLOAD_DIRS` ile açılır
- İndirilen dosyalarda açıldığında kod çalıştıran türlerin (`.exe`, `.bat`, `.ps1`, `.lnk` ve
  benzerleri) adına `.download` ekleniyor, Windows'un ayrılmış aygıt adları reddediliyor, mevcut
  dosyanın üzerine yazılmıyor. İndirme boyutu 200 MiB ile sınırlı (`NINOVA_MAX_DOWNLOAD_MB`)
- Metin çıkarmada 25 MiB üstü dosyalar okunmuyor, PDF'lerde ilk 50 sayfa okunuyor ve sonuç bunu
  belirtiyor. Kapatılmamış `<script>` etiketleri artık işlemi yavaşlatmıyor
- Oturum çerezleri, takip durumu ve kontenjan izleme dosyaları Linux ve macOS'ta `0600`, durum
  klasörü `0700` izniyle yazılıyor. Sayfa anlık görüntüleri, indirilen dosyalar ve indirme
  klasörü için de aynısı geçerli. Windows'ta koruma kullanıcı profili klasörünün erişim
  listesinden gelir

#### Ödev yükleme ve hassas bilgi

- Yükleme sayfası Ninova'da ve `/Sinif/<id>.<id>/Odev/<id>/OdevGonder` biçiminde olmalı,
  sayfadaki form da aynı ödevin yükleme sayfasına gönderim yapmalı. Onay penceresi dosyanın
  gerçekten gönderileceği adresi, boyutunu ve SHA-256 özetinin başını gösteriyor. Dosya onaydan
  önce bir kez okunuyor, diskte sonradan değişse bile onaylanan içerik gönderiliyor
- `submit_assignment` ağ yolundaki (`\\sunucu\paylasim`) dosyaları ve durum klasörünün kendi
  dosyalarını (oturum çerezleri gibi) yüklemeyi reddediyor. İndirme klasörü ve bilgisayarındaki
  diğer dosyalar yüklenebilir
- `obs_get_profile`, `obs_get_contacts` ve `get_help_ticket` araçlarında `include_sensitive=true`
  artık tek başına yeterli değil. TC kimlik no, telefon, adres ve adlar yalnızca
  `NINOVA_ALLOW_SENSITIVE_OUTPUT=1` ayarlıysa gizlenmeden döner. Varsayılan kapalı

#### Ayar dosyası

- `.env` artık yalnızca çalışma klasöründe aranıyor, üst klasörler taranmıyor. Başka bir dosya
  için `NINOVA_ENV_FILE` kullan
- Çalışma klasöründe bulunan `.env` güvenlikle ilgili anahtarları ayarlayamıyor: adres ve sunucu
  ayarları, `NINOVA_STATE_DIR`, `NINOVA_OBS_REGISTRATION_WRITES`, ek klasörler, hassas çıktı izni
  ve uzak sunucu ayarlarının çoğu. Yok sayılan anahtarların adları stderr'e yazılır, değerleri
  yazılmaz. `NINOVA_ALLOW_UPLOADS` ve `NINOVA_REQUIRE_ELICITATION` oradan yalnızca sıkılaştırma
  yönünde değişir

#### Uzak HTTP sunucusu

- **Artık varsayılan olarak kapalı:** `itu-mcp-remote`, `127.0.0.1` dışında bir adrese
  bağlanıyorsa `NINOVA_REMOTE_API_KEY` verilmeden başlamaz. Aynı durumda `NINOVA_ALLOWED_HOSTS`
  ya da `NINOVA_PUBLIC_BASE_URL` da zorunludur. Eksik değişken hata mesajında yazar, süreç 2
  koduyla kapanır
- Yerel adreste anahtar verilmezse sunucu her açılışta rastgele bir anahtar üretir ve bir kez
  stderr'e yazar. Host ve Origin denetimi her bağlanma adresinde açık
- Bilerek açık sunucu çalıştırmak isteyenler için iki ayar var, ikisi de her açılışta uyarı
  basar: `NINOVA_REMOTE_ALLOW_UNAUTHENTICATED=1` ve `NINOVA_DISABLE_DNS_REBINDING_PROTECTION=1`
- `NINOVA_REMOTE_MCP_PATH` artık boş, `/` ya da `/healthz` olamaz. Bu değerlerle anahtar ve hız
  sınırı devre dışı kalıyordu
- Anahtar ve hız sınırı `GET /` ile `GET /healthz` dışındaki her yola ve her metoda uygulanıyor.
  `NINOVA_REMOTE_PROTECT_ALL` yok sayılıyor
- `GET /` ve `GET /healthz` artık MCP yolunu, sürümü, durum klasörünü ve ayarları döndürmüyor
- Vekil sunucu arkasında istemci adresi `X-Forwarded-For` başlığının sağından okunuyor. Yeni
  `NINOVA_REMOTE_TRUSTED_PROXY_HOPS` (varsayılan 1) güvenilen vekil sayısını belirler
- `submit_assignment` ve `obs_save_registration_draft` uzak sunucuda hiçbir ayarla açılamaz
- Çalışma klasöründeki `.env` içinde yok sayılan bir uzak ayar varsa sunucu başlamaz ve
  anahtarın adını yazar. `NINOVA_REMOTE_API_KEY` de bunlardan biri: o dosyayı yazabilen biri
  anahtarı seçebilirdi
- Docker imajı root olmayan `itumcp` kullanıcısıyla (uid 10001) çalışıyor, durum dosyaları
  `/data` biriminde tutuluyor, taban imaj özet değeriyle sabitlendi

#### Yayın hattı ve bağımlılıklar

- GitHub Actions adımları commit SHA'sına sabitlendi, iş izinleri daraltıldı. `mcp-publisher` ve
  pakete giren CPython çalışma zamanı sabit sürümden indirilip SHA-256 ile doğrulanıyor
- Bağımlılık alt sınırları yükseltildi: `pypdf>=6.19.0`, `starlette>=1.3.1`, `requests>=2.33.0`,
  `mcp>=1.28.1`, `lxml>=6.1.0`
- Depodaki `mcp-publisher` ikili dosyaları ve `scripts/_probe_onsart.py` kaldırıldı

### Yeni araçlar

- **Kontenjan izleme:** `watch_course_sections`, `unwatch_course_sections`,
  `list_watched_course_sections`, `check_watched_course_sections`. İzlenen CRN'ler için herkese
  açık ders programını branş başına tek istekle okur ve son kontrolden bu yana değişeni
  bildirir: dolu şubede yer açıldı, açık şube doldu, kontenjan artırıldı, şube programdan
  kalktı. Giriş gerekmez, en fazla 20 şube izlenir. Sunucu arka planda çalışmaz, kontrol
  yalnızca araç çağrıldığında yapılır. Eksik veri "yer açıldı" sayılmaz, `unknown` olarak döner
- **Takvime aktarma:** `export_course_schedule_ics` ve `export_exam_schedule_ics`. Herkese açık
  ders programından ve final takviminden iCalendar (`.ics`) metni üretir. Derslerin ilk ve son
  günü verilmezse ve akademik takvimde de yoksa araç tarih uydurmaz, `term_dates_required`
  döner. Saati belli olmayan şubeler yazılmaz, `skipped` altında listelenir
- **Yeni MCP kaynakları:** `itu://calendar/academic`, `itu://archive/terms`,
  `itu://campus/buildings` ve üç şablon: `itu://archive/catalog/{course_code}`,
  `itu://archive/grades/{course_code}`, `itu://degree-plan/{program_code}`. Hepsi herkese açık
  veridir. Giriş gerektiren hiçbir veri kaynak olarak sunulmuyor
- **Kayıt haftası istemi:** `registration_week(candidates)`. Aday dersleri çakışma, ön şart,
  geçmiş doluluk ve not dağılımı açısından karşılaştırır. Hiçbir şeyi kaydetmez

### Araç grupları

- Araçlar 12 gruba ayrıldı: `core`, `ninova`, `files`, `obs`, `registration`, `portal`,
  `planning`, `public`, `campus`, `library`, `archive`, `mail`. Her araç tam olarak bir gruba
  ait, grubu olmayan bir araç eklenirse test başarısız olur
- `NINOVA_TOOLSETS` yalnızca seçilen grupları açar, `NINOVA_DISABLED_TOOLSETS` seçilen grupları
  kapatır. İkisi de yoksa davranış eskisiyle aynı: bütün araçlar açık
- `core` grubu (`auth_status`, `refresh_session`, `obs_auth_status`) her zaman açık kalır.
  Bilinmeyen bir grup adı sunucuyu başlatmaz ve geçerli adları listeler
- Aynı seçim uzak sunucuda da geçerli ve yalnızca daraltır
- CLI: yeni `--list-toolsets`, `--list-tools` artık etkin seçimi yazdırır

### İyileştirmeler ve düzeltmeler

- **İlerleme bildirimi:** `sync_all_courses`, `crawl_course`, `obs_get_course_prerequisites`
  ve `obs_get_elective_group` uzun süren işlemlerde adım adım ilerleme gönderiyor
- Ders programı artık `NINOVA_PUBLIC_SCHEDULE_CACHE_TTL_SECONDS` süresince (varsayılan 60
  saniye) önbellekte tutuluyor. Önceden bu ayar uygulanmıyor, kontenjan sayıları bir saate
  kadar eski kalabiliyordu. Sonuçlara okuma zamanını veren `fetched_at` alanı eklendi
- CI: testler artık Windows'ta da koşuyor (Python 3.11 ve 3.14) ve `ruff check` derlemeyi
  durduruyor

### Yükseltirken bilmen gerekenler

- **Adres alan araçlar** Ninova dışındaki İTÜ adreslerini reddeder. Yardım talepleri için
  `get_help_ticket`, OBS ve Portal için kendi araçlarını kullan
- **`output_dir` ve `path`** artık indirme klasörünün içinde olmalı. Göreli bir ad indirme
  klasörünün alt klasörü sayılır. Başka klasör için `NINOVA_EXTRA_DOWNLOAD_DIRS` ya da
  `NINOVA_EXTRA_READ_DIRS` kullan
- **Üst klasördeki `.env` okunmaz.** Kimlik bilgilerin oradaysa asistanının `env` bloğuna taşı
  ya da `NINOVA_ENV_FILE` ile dosyayı göster
- **Uzak sunucu anahtarı çalışma klasöründeki `.env`'den okunmaz.** `NINOVA_REMOTE_API_KEY`
  değerini ortam değişkeni olarak ya da `NINOVA_ENV_FILE` ile gösterdiğin dosyada ver, yoksa
  sunucu başlamaz
- **Uzak sunucu:** `NINOVA_REMOTE_HOST=0.0.0.0` ile anahtarsız ya da `NINOVA_ALLOWED_HOSTS`
  olmadan çalışan kurulumlar (yalnızca `docker run` ile başlatılanlar dahil) bu sürümde
  başlamaz. Docker'da durum klasörü `/root/.ninova_state` yerine `/data` oldu. İki vekil
  arkasındaki kurulumlarda `NINOVA_REMOTE_TRUSTED_PROXY_HOPS=2` gerekir. `/` ve `/healthz`
  yanıtındaki `mcp_path`, `version` gibi alanları okuyan izleme betikleri güncellenmeli
- `pip install` starlette'i 0.x sürümünden 1.x sürümüne yükseltebilir
- Bir onay penceresi açıkken diğer araç çağrıları bekler: bütün çağrılar tek bir kilitten geçer
- Kontenjan izleme listesi `NINOVA_STATE_DIR` altında `seat-watch-state.json` dosyasında
  tutulur. Uzak sunucuda bu liste sunucuya erişen herkes için ortaktır

## v1.0.0

İlk kararlı sürüm. 0.7.2'den bu yana araç sayısı iki katına yaklaştı, test sayısı 321'den
761'e çıktı ve README baştan yazıldı.

### Yeni araçlar

- **İTÜ Mail (salt okunur):** `mail_status`, `mail_list_inbox`, `mail_get_message`,
  `mail_get_attachment`. Okunmamış durumu değiştirmez, ekleri bellekte inceler
- **Kayıt planlama:** `obs_get_registration_draft`, `obs_get_elective_group`,
  `obs_validate_registration_plan`. CRN listesini çakışma, ön şart, kontenjan ve kredi
  limiti açısından OBS'nin taslak kontrolüyle doğrular
- **Kayıt taslağı kaydetme:** `obs_save_registration_draft`. Varsayılan olarak kapalı,
  yalnızca yerel sunucuda, taslaktan ders silinecekse ayrı onay ister. Gerçek OBS üzerinde
  henüz başarılı bir kayıtla doğrulanmadı
- **Not dağılımı:** `obs_get_grade_distribution` (canlı OBS) ve `archive_grade_distribution`
  (arşiv)
- **Yardım talepleri:** `get_help_ticket` ile talep detayı. Yalnızca kendi taleplerini okur,
  kişi adlarını varsayılan olarak gizler
- **Ders programı:** `get_public_course_schedule` artık ada göre filtre ve sayfalama alıyor
- **Arşiv:** aşağıda anlatılan altı yeni araç

### Düzeltmeler

- OBS ders araması yeniden çalışıyor (eski adres 404 dönüyordu), ön şartlar resmi branş
  tablosundan okunuyor
- Harf notları dönem kimliğiyle, kampüs kartı ve kota Portal'ın JSON servislerinden okunuyor
- Kütüphane varsayılan olarak yeni Sirsi kataloğuna bağlanıyor. Eski hesap araçları yalnızca
  eski sunucu elle ayarlanırsa çalışır
- GANO hesabı eksik notlu dönemlerde uydurma bir sayı yerine boş dönüyor, resmi dönem
  ortalamasıyla karşılaştırma eklendi
- Akademik takvim ve kayıt durumu yeniden yazıldı
- Ninova takibinde eksik okunan sayfalar artık yanlış "silindi" bildirimi üretmiyor
- Windows'ta `tzdata` eksikliği yüzünden çöken takvim, kayıt durumu ve not dağılımı
  araçları düzeltildi
- Yoklama aracı verinin Kepler'den mi Ninova'dan mı geldiğini bildiriyor
- Boş derslik aracı OBS'nin yer tutucu derslik ve bina değerlerini gerçek oda saymıyor
- Ders arşivi yeni adresinden (`itu-ders.com`) okunuyor

### Yükseltirken bilmen gerekenler

- İlk `sync_all_courses` çağrısı takip durumunu yeni biçime çevirir ve o çağrıda fark
  üretmez
- `obs_get_help_tickets` artık varsayılan olarak talep sayfalarını tek tek açmıyor,
  istersen `include_details=true` ver
- `obs_validate_registration_plan` ve `obs_get_elective_group` OBS'ye kontrol isteği
  gönderdiği için istemcilere "salt okunur" olarak bildirilmiyor

Bu sürümdeki araçların ve düzeltmelerin büyük kısmı [tzi4](https://github.com/tzi4)
tarafından katkı olarak eklendi.

### Arşiv: altı yeni salt okunur araç

Arşiv sitesinin yayınladığı ama sunucunun okumadığı veri setleri için araçlar eklendi.
Hepsi kimlik gerektirmez ve mevcut `ItuArchiveClient` üzerinden çalışır (tek host izin
listesi, önbellek, güvenli yönlendirme).

- `archive_grade_distribution(course_code, term?)`: dersin dönem dönem harf notu dağılımı
  (2023-2024'ten itibaren), yayınlanan toplam, yüzdeler ve OBS kaynak adresi. Yalnızca tam
  kod okunur; `BLG 212` ile `BLG 212E` birleştirilmez, kardeş kod `related_codes` altında
  listelenir, arşivin iki kod altında da aynı sayıları tuttuğu dönemler `same_counts_as` ile
  işaretlenir. `+` notları dahil etiketler yayınlandığı gibi kalır, veride olmayan not için
  sıfır uydurulmaz. Yayınlanan toplam ile sayıların toplamı tutmuyorsa ikisi de korunur ve
  `total_mismatch` ile işaretlenir
- `archive_course_catalog(course_code)`: ders adı (TR/EN), dil, krediler, tanım, öğrenme
  çıktıları, haftalık konular, kaynak kitaplar ve kaynak adresi
- `archive_course_unlocks(course_code)`: dersi ön şart olarak anan dersler. Yalnızca bir
  sonraki düzeyi verir; Ve/Veya seçeneklerini ve en düşük notu göstermez, gerçek kural için
  `explain_course_eligibility` aracına yönlendirir
- `archive_search_sections(term?, course_code?, course_name?, instructor?, day?, limit?)`:
  bir dönemin tüm branşlarında tek seferde arama. Türkçe karakterlere duyarlı eşleşme,
  varsayılan olarak arşivin güncel dönemi, toplam eşleşme sayısı ve `truncated` bilgisi
- `archive_exam_schedule(term, branch?, course_code?, limit?)`: dönemin arşive kaydedilmiş
  sınav programı. Dosyası olmayan dönem "sınav yok" olarak değil
  `exam_schedule_not_recorded` olarak döner
- `archive_status`: son tarama, son başarılı tarama, şube sayısı, kısmi tarama bilgisi,
  başarısız branşlar ve gün cinsinden veri yaşı. Yalnızca bilgi amaçlıdır; arşiv kayıt ve
  ekle-bırak haftaları dışında taramayı bilerek durdurduğu için eski tarih uyarı üretmez

Yeni kod `archive_tools.py` içinde; `server.py` yalnızca araçları kaydeden birkaç satır
aldı. URL yoluna giren branş kodu ve dönem kodu, adres kurulmadan önce doğrulanıyor.
9.3 MB'lık `prereq/graph.json` hiçbir araç tarafından indirilmiyor.

## v0.7.2

Gerçek bir kullanım raporundan bulunan OBS oturum kırıklığı düzeltildi:
`plan_next_term` gibi OBS'e giren prompt'lar, `obs_auth_status` "ok: true"
derken bile `obs_get_profile` ham İTÜ giriş sayfası HTML'i döndürüyordu.

Kök neden zinciri:

- `ObsClient.ensure_ready()` (`obs_auth_status`'ın arkasındaki fonksiyon)
  Ninova oturumunu hiç doğrulamıyordu (`ensure_logged_in()` `verify=True`
  olmadan çağrılıyordu) ve JWT'yi yalnızca "hafızada var, TTL dolmamış" diye
  kontrol ediyordu, sunucuya gerçekten geçerli mi diye sormuyordu
- OBS, oturum ölmüşse 401/403 değil, HTTP 200 ile İTÜ giriş sayfasının
  HTML'ini döndürüyor; `api_get` yalnızca `{401, 403}`'ü hata sayıyordu, bu
  yüzden giriş sayfası HTML'i gerçek veriymiş gibi ham metin olarak
  dönüyordu
- `refresh_session`, Ninova'da yeniden login oluyordu ama `ObsClient`'ın
  önbelleğe aldığı eski JWT'yi hiç temizlemiyordu, o yüzden yeniden login
  bile OBS tarafını düzeltmiyordu

Düzeltmeler (`obs_client.py`, `server.py`):

- `ensure_ready()` artık `ensure_logged_in(verify=True)` ile gerçek bir
  doğrulama yapıyor ve JWT'yi zorla tazeliyor, böylece `obs_auth_status`
  artık yanlış "ok" dönmüyor
- Yeni `_looks_like_obs_login_page()`: HTTP 200 + İTÜ giriş sayfası HTML'ini
  tanıyor (content-type ve gövde şekline bakarak)
- `_get_jwt()` artık JWT gibi görünen ama aslında giriş sayfası olan
  yanıtları reddediyor (eski nokta-sayma kontrolü tek başına HTML'i
  kolayca JWT sanabiliyordu)
- `api_get()` giriş sayfası tespit ettiğinde Ninova oturumunu da yeniden
  doğrulayıp JWT'yi tazeliyor, bir kez daha deniyor; hâlâ giriş sayfasıysa
  net bir `ObsError` fırlatıyor (ham HTML dönmek yerine)
- `refresh_session` artık `ObsClient`'ın önbelleğe aldığı JWT'yi de
  temizliyor

## v0.7.1

README güncellemesi.

- Başlıktaki statik logo, animasyonlu `docs/logo.gif` ile değiştirildi
- `docs/cli_demo.gif` eklendi: `--version`, `--list-tools`, `--list-prompts`
  komutlarının gerçek çıktısıyla oluşturulmuş bir terminal demosu, Örnekler
  bölümüne kondu
- README ton olarak yeniden yazıldı, açılış paragrafı ve birkaç bölüm daha
  samimi bir dille genişletildi; bilinen bir sınırlamaya (OBS uç noktalarının
  hesaba göre tutarsız davranabilmesi) açıkça değinildi
- `estimate_relative_grade` ve yeni prompt/resource'lar için kısa açıklayıcı
  bölümler eklendi, "Ne sorabilirsin?" listesine iki örnek daha kondu

## v0.7.0

### Yeni tool: `estimate_relative_grade`

İTÜ'nün bağıl değerlendirme (T-skor) yönetmeliğindeki iki resmi yöntemi uygular:
sınıfın ham puanlarını ve kendi puanını verince, Yöntem 1 (T-skor + örnek sınıf-düzeyi
tablosu) ve Yöntem 2 (sınıf ortalaması ± standart sapma katları) ile muhtemel harf
notunu tahmin eder. İki yöntem farklı sonuç verebilir — ikisi de raporlanır.

- Tamamen yerel hesaplama, OBS/ağ çağrısı yok
- Yöntem 1'in dayandığı Tablo 1, yönetmelikte açıkça "(Örnektir)" — gerçek T-skor
  sınırlarını ders bazında öğretim üyesi belirler; bu, hem tool description'ında hem
  her sonucun `kaynak_tablo` alanında açıkça belirtiliyor
- Standart sapma sıfırsa (tüm puanlar eşit, T-skoru tanımsız) Yöntem 1 atlanıyor,
  Yöntem 2 yine de hesaplanıyor — hata fırlatmıyor
- `my_score`, `class_scores` listesinde yoksa otomatik ekleniyor (ortalama/STD hesabına
  dahil olması gerektiği için) ve bu açıkça bildiriliyor
- Yeni modül: `src/ninova_mcp/relative_grading.py` (`gpa.py` gibi saf fonksiyonlar)

## v0.6.2

Gerçek bir hesapla canlı doğrulama sırasında bulunan iki `obs_calculate_gpa`/`gpa.py`
düzeltmesi. İkisi de aynı kalıp: bir not/veri sessizce hesaplamadan düşüyordu.

### `LETTER_TO_GRADE`'e ara ("+") notlar eklendi

İTÜ bağıl değerlendirme yönetmeliğinin resmi katsayı tablosunda (Tablo 1) DD+, DC+, CC+,
CB+, BB+, BA+ notları var (1.25/1.75/2.25/2.75/3.25/3.75), ama `gpa.py`'deki tablo bunları
hiç içermiyordu. Sonuç: bu notlardan biriyle geçilen bir ders `calculate_gpa`'da **tamamen
kayboluyordu** — ne ortalamaya girdi, ne `ungraded` listesine düştü, sessizce yok oluyordu.
Gerçek bir hesapta bu, tamamlanan derslerin %25'inden fazlasını (14/55) etkiliyordu.
VF'yle aynı hata sınıfı, ama çok daha sık rastlanan notlarda.

### `obs_calculate_gpa`: harfNotu boş geldiğinde mezuniyet verisine düşüyor

`list_registered_courses`'ın `harfNotu` alanı, test edilen hesapta **her dönemde** (2023'e
kadar giden, kesinlikle notu girilmiş dönemler dahil) `None` dönüyordu — `obs_calculate_gpa`
bu yüzden hangi dönem sorulursa sorulsun hep `gpa: None` veriyordu. Artık boş geldiğinde
`obs_get_graduation_remaining`'in taşıdığı gerçek not, **aynı döneme ait** kayıttan alınıyor
(tekrarlanan bir dersin hangi denemesinin notu sorulduğu döneme ait olduğunu karıştırmamak
için kod-bazlı değil kod+dönem-bazlı eşleştirme). Sonuç `grade_fallback_courses` alanında
bildiriliyor. Test edilen hesapta 9 dönemin 0'ı çalışıyordu, düzeltme sonrası 8'i çalışıyor.

## v0.6.1

Hedefli sağlamlaştırma turu: tool description netleştirme, ölü alias kaldırma, tüm tool
registry'sini tek seferde doğrulayan test, ve taramada bulunan birkaç gerçek düzeltme.
Kırıcı değişiklik yok (tek istisna: `get_courses` alias'ının kaldırılması, aşağıda).

### Netlik

- `get_course_grades`/`obs_get_course_grades` ve `get_course_attendance`/`obs_get_attendance`
  description'ları artık hangisinin Ninova LMS girişi, hangisinin OBS'nin resmî kaydı
  olduğunu karşılıklı belirtiyor
- `obs_get_course_prerequisites` description'ı en başa "Public, no login required." ekledi
  (zaten public bir uç noktaydı, `obs_` öneki authenticated bir tool izlenimi veriyordu)
- `get_courses` kaldırıldı — `list_courses`'ın birebir aynısı tek satırlık bir alias'tı
  (86 → 85 tool)

### Yeni test: `tests/test_tool_registry.py`

Daha önce hiçbir test tüm `TOOLS` listesini tek seferde doğrulamıyordu — her dosya kendi
alt kümesini kontrol ediyordu. Yeni dosya tüm tool'lar için: `inputSchema`'nın geçerli bir
JSON-Schema nesnesi olduğunu, `description`/`title`'ın boş olmadığını, her tool adının
`NinovaMcpApp` üzerinde gerçek bir metoda karşılık geldiğini, ve **şema ile metod imzasının
birebir uyuştuğunu** (parametre adları + zorunluluk durumu) doğruluyor.

### Düzeltmeler

- `obs_download_transcript`, kullanıcı kontrollü `output_dir`'a yerel diske yazdığı için
  `download_resource`/`snapshot_page` gibi araçların yanına, uzak HTTP transport'unun
  dışlama listesine eklendi (yalnızca uzak transport'u ayrıca barındıranları etkiler)
- `tracking-state.json` ve snapshot dosyaları artık atomik yazılıyor (write-then-rename,
  `session_store.py`'nin zaten kullandığı örüntü); yarıda kesilen bir yazma artık dosyayı
  kalıcı olarak bozup her sonraki çağrıyı çökertmiyor
- `NinovaClient` yeniden login'de eski `requests.Session`'ı artık kapatıyor (üç noktada:
  session restore, zorla yeniden login, Playwright fallback) — uzun süre çalışan bir
  process'te (özellikle uzak transport) biriken soket sızıntısını önler
- `NinovaMcpApp`'in lazy client property'lerine kilit eklendi — uzak transport eşzamanlı
  isteklerde aynı client'ı iki kez inşa edip (her biri kendi login'iyle) auth state'i
  bölünmüş bırakabiliyordu
- Rate limiter artık boşalan client bucket'larını periyodik olarak temizliyor (önceden her
  görülen client kalıcı bir dict girdisi bırakıyordu) ve `X-Forwarded-For` header'ı artık
  yalnızca `NINOVA_REMOTE_TRUST_PROXY_HEADERS=1` ile açıkça güvenilir kılınırsa kullanılıyor
  (önceden koşulsuz güveniliyordu — sahte header ile rate limit atlatılabiliyordu)

## v0.6.0

### Prompts (yeni)

MCP istemcilerinde `/` menüsünden seçilen 5 hazır akış eklendi. Her biri tool
zincirini ve sonucu okurken kolayca kaçırılan kuralları içeriyor:

- `weekly_briefing` — yaklaşan teslimler + duyurular; `is_fully_uploaded` ile
  teslim edilmemişleri ayırır
- `plan_next_term` — `plan_remaining_courses` → önşart → kontenjan → çakışma;
  seçmeli slotların neden `unresolved_courses`'a düştüğünü açıklar
- `check_course_eligibility` — `prerequisite_status` / `cross_check` /
  `archive_seasonality` üçünü birden raporlatır; `unknown` ≠ "önşartı yok"
- `research_course` — arşiv geçmişi; `coverage` alanını daima raporlatır
- `gpa_scenario` — mevcut GANO, what-if projeksiyon, hedef ortalama

### Resources (yeni)

Ağ ve kimlik gerektirmeyen iki sabit referans tablosu:

- `itu://reference/grade-scale` — harf notu katsayıları, GANO'ya katılmayan
  notlar, GANO yorum bantları
- `itu://reference/program-types` — `program_type` için geçerli değerler
  (LS/LU/ÖL/LUİ) ve kabul edilen alias'lar

Her ikisi de hem stdio hem uzak HTTP transport'unda kayıtlı.

### Davranış değişikliği: VF notu artık GANO'ya giriyor

`VF` (devamsızlıktan kalma) `gpa.py`'deki katsayı tablosunda hiç yoktu; bu
yüzden VF alınan dersler hesaplamadan **sessizce düşüyor**, kredisi paydaya
girmiyordu ve ortalama olduğundan yüksek çıkıyordu. Artık `VF = 0.00` olarak
tabloda ve `FF` gibi işleniyor:

- VF dersinin kredisi toplam krediye eklenir, katsayısı 0.00 sayılır →
  **hesaplanan GANO düşer** ve OBS'nin resmî rakamına yaklaşır
- VF artık `ff_risk` listesinde "tekrar alınması gerekir" notuyla görünür
- `GE`/`KF`/`IA`/`NA`/`TR`/`MU`/`EK` davranışı değişmedi; bunlar hâlâ
  ortalamaya katılmaz

`LETTER_TO_GRADE` tip anotasyonu da `dict[str, float | None]` olarak düzeltildi
(13 değeri zaten `None` idi).

### Diğer

- CLI: `--list-prompts` ve `--list-resources` bayrakları

## v0.5.0

- `plan_remaining_courses`: `obs_get_graduation_remaining`'in kalan zorunlu derslerini arşivden
  mevsimsellik ve `who_taught` geçmişiyle birleştirip her ders için tek satır planlama önerisi
  üretiyor (örn. "CEN 411E yalnızca Güz'de açılıyor, en sık Uyar veriyor, ort. doluluk 0.95").
  Daha önce ders başına elle `archive_course_history` çağırıp birleştirmek gerekiyordu.
- `archive_search_courses(query)`: arşivin tam kod/isim indeksinde arama; yalnızca kod bilinmediğinde
  "sayısal yöntemler" gibi bir isim parçasından doğru kodu buluyor. `obs_search_courses`'tan farklı
  olarak yalnızca aktif dönemi değil, arşivin gördüğü tüm dönemleri tarıyor.
- `archive_list_branches(term)`: bir dönemin dökümünde hangi branşların bulunduğunu doğrudan
  listeliyor; artık `archive_term_sections`'ı branş branş deneyip `coverage` alanına bakmaya gerek yok.
- `archive_compare_terms(course_code, term_a, term_b)`: iki dönem arasında bir dersin
  hoca/kontenjan/doluluk değişimini adlandırarak (eklenen/çıkan hocalar, şube sayısı farkı) döndürüyor.
- `explain_course_eligibility` artık `archive_seasonality` alanı taşıyor: ön şart karşılansa bile
  dersin arşivde yalnızca tek bir dönemde açıldığı otomatik olarak bildiriliyor.

## v0.4.1

- `explain_course_eligibility` artık bağımsız, üçüncü taraf bir topluluk veri setiyle
  çapraz doğrulama yapıyor: OBS'ten çıkarılan kural, bağımsız bir ikinci kaynakla
  karşılaştırılıp `cross_check` alanında raporlanıyor. OBS her zaman yetkili kaynak kalır;
  anlaşmazlık sessizce çözülmez, bildirilir. Kaynağa erişilemezse veya ders veri setinde
  yoksa `available: false` ile bildirilir, ana yanıtı etkilemez.
- `PREREQ_CROSSCHECK_BASE_URL` / `PREREQ_CROSSCHECK_CACHE_TTL_SECONDS` ile yapılandırılabilir.

## v0.4.0

### Arşiv entegrasyonu

- [İTÜ Ders Arşivi](https://github.com/yatuk/itu-archive) araçları: `archive_who_taught`,
  `archive_course_history`, `archive_fill_rate`, `archive_instructor_courses`,
  `archive_term_sections`, `archive_list_terms`. OBS'nin sildiği 27 dönemlik geçmiş
  canlı OBS verisinin yanında sorgulanabiliyor.
- Arşiv sonuçları `coverage` alanı taşıyor: "dönem hiç kaydedilmemiş", "branş dökümde
  yok" ve "filtreye uyan şube yok" durumları ayrı ayrı bildiriliyor; boş sonuç artık
  sessizce "ders açılmadı" gibi okunmuyor.
- Arşiv istemcisi ayrı çerezsiz oturum, HTTPS zorunluluğu ve tek-host allowlist ile
  çalışıyor; `ITU_ARCHIVE_BASE_URL` ve `ITU_ARCHIVE_CACHE_TTL_SECONDS` ile ayarlanabilir.

### Ön şart verisi

- Ön şartlar artık resmî branş tablosundan (`/public/GenelTanimlamalar/OnsartAra`)
  okunuyor: tam Ve/Veya ifadesi, ders bazlı minimum not ve kredi şartı ile.
- `prerequisite_status` alanı "ön şartı yok" (resmî tabloda kanıtlanmış yokluk) ile
  "bilinmiyor" (tablo okunamadı) durumlarını ayırıyor. Boş liste artık iki farklı
  anlama gelmiyor.
- 4 haneli ders kodları (`CEN 4901E`, bitirme tasarımı) ve iki harfli ekler
  (`FIZ 101EL`) destekleniyor; `explain_course_eligibility` bu kodlarda artık hata
  vermiyor.
- `explain_course_eligibility` minimum not şartlarını değerlendiriyor;
  `completed_courses` girdisi `KOD:NOT` biçimini kabul ediyor.

### Eksik veri düzeltmeleri

- `obs_get_graduation_remaining` artık `summary` döndürüyor: hangi gerçek dersin hangi
  seçmeli slotu doldurduğu (`BLG 422E → 7th Sems. Elect. Course I (MT)`), boş slotlar,
  kalan zorunlu dersler ve kredi dökümü.
- `obs_calculate_gpa` notu girilmemiş derslerin kredisini ders planından tamamlıyor;
  hangi derslerin bu yolla çözüldüğü `credit_fallback_courses` ile bildiriliyor.

## v0.3.0

- Public final sınav programı, İTÜ rehberi, bina kodları, mekik saatleri,
  spor tesisi çalışma saatleri ve resmî duyuru toplama araçları
- Ders programından açık kontenjan ve kapsamı açıkça belirtilen boş derslik tahmini
- Fakülte/program/ders planı akışı, önşart uygunluk açıklaması ve kişisel final takvimi
- Public kütüphane arama/kopya durumu; ayrı hesapla ödünç listesi, yenileme ve
  ayırtma için `confirm=true` korumalı akış
- İTÜ Portal yemek menüsünde tarih/öğün/vegan seçimi, besin değerleri ve alerjenler;
  bildirim ve yardım bileti API/fallback desteği
- GPA projeksiyon düzeltmeleri, hedef GPA hesabı, çok bölümlü çakışma taraması ve
  tarih/kategori/sorgu filtreli akademik takvim
- Public istemcilerde ayrı çerezsiz oturumlar, exact HTTPS host allowlist'leri ve
  her yönlendirme hedefini istekten önce doğrulayan SSRF koruması
- Harici içerik sonuçlarında prompt-injection köken işaretleri; kütüphane TLS
  doğrulamasında güvenli hata verme
- README Mermaid mimarisi, araç haritası, ileri kullanım ve güvenlik belgeleri güncellendi
- PyPI kaynak paketi manifesti; Python 3.14, `pip-audit`, Bandit ve Twine kontrollü CI/yayın akışı

## v0.2.2

- README görselleri için absolute GitHub URL'leri (PyPI uyumluluğu)
- MCP Registry'de yayınlandı (`io.github.yatuk/itu-mcp`)
- `server.json` eklendi
- `SERVER_VERSION` 0.2.2'ye güncellendi

## v0.2.1

- Güvenlik: `client.py`'de `_check_domain()` — sadece `*.itu.edu.tr` domain'lerine istek
- Güvenlik: `remote_security.py` API key query param fallback'i kaldırıldı
- Güvenlik: `read_resource_text`, `read_page` remote modda devre dışı (SSRF/path traversal)
- Portal sayfası 5 yerine tek HTTP isteğiyle çekiliyor (`_get_portal_page` cache)
- GPA `credit=0` falsy-zero fix'i
- `is_fully_uploaded` bool kontrolü düzeltildi
- Building adlarında HTML kalıntısı temizlendi

## v0.2.0

- Rebrand package to **itu-mcp** (yatuk).
- OBS student portal: JWT + `/api/ogrenci/*` tools (`obs_*`).
- PDF/DOCX text extraction (`read_resource_text`).
- Assignment upload with dry-run / `confirm=true`.
- Course list TTL cache, request delay, compact responses.
- Session cookie persistence, remote API key + rate limit.
- CLI: `--help`, `--version`, `--check-auth`, `--list-tools`.
- OBS public: ders programı, önşart zinciri, ders arama
- Portal widget'ları: kampüs kart, yemekhane, bildirim, yardım biletleri, kota
- GPA hesaplayıcı, ders çakışma kontrolü, akademik takvim
- Yoklama devamsızlık risk özeti
- Mermaid mimari diyagramı, logo, 55 MCP aracı

## v0.1.x

Upstream lineage: [hikmedit/ninova-mcp](https://github.com/hikmedit/ninova-mcp) through early 0.1.x releases.
