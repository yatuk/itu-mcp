<!-- mcp-name: io.github.yatuk/itu-mcp -->

<div align="center">

  <h1>İTÜ MCP</h1>

  <p>Ödevlerini, notlarını, yoklamanı ve ders programını Claude, ChatGPT ya da Cursor'a sorabilmen için yazılmış bir MCP sunucusu.<br/>
  Bir İTÜ öğrencisi tarafından, İTÜ öğrencileri için.</p>

  <p>
    <a href="https://pypi.org/project/itu-mcp/"><img src="https://img.shields.io/badge/s%C3%BCr%C3%BCm-v2.5.0-0a5fb4?style=flat-square" alt="Sürüm 2.5.0" /></a>
    <a href="https://github.com/yatuk/itu-mcp/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/yatuk/itu-mcp/tests.yml?branch=main&style=flat-square&label=testler" alt="Test durumu" /></a>
    <a href="https://pypi.org/project/itu-mcp/"><img src="https://img.shields.io/pypi/pyversions/itu-mcp?style=flat-square&label=python" alt="Desteklenen Python sürümleri" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/github/license/yatuk/itu-mcp?style=flat-square&label=lisans" alt="Lisans: MIT" /></a>
  </p>

  <p><sub>Çalıştığı asistanlar</sub></p>

  <p>
    <a href="https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop"><img src="https://img.shields.io/badge/Claude-24292f?style=flat-square&logo=claude&logoColor=white" alt="Claude" /></a>
    <a href="https://code.claude.com/docs/en/mcp"><img src="https://img.shields.io/badge/Claude_Code-24292f?style=flat-square&logo=claude&logoColor=white" alt="Claude Code" /></a>
    <a href="https://learn.chatgpt.com/docs/extend/mcp"><img src="https://img.shields.io/badge/ChatGPT-24292f?style=flat-square" alt="ChatGPT" /></a>
    <a href="https://learn.chatgpt.com/docs/extend/mcp"><img src="https://img.shields.io/badge/Codex-24292f?style=flat-square" alt="Codex" /></a>
    <a href="https://cursor.com/docs/mcp"><img src="https://img.shields.io/badge/Cursor-24292f?style=flat-square&logo=cursor&logoColor=white" alt="Cursor" /></a>
    <a href="https://code.visualstudio.com/docs/agent-customization/mcp-servers"><img src="https://img.shields.io/badge/VS_Code-24292f?style=flat-square" alt="VS Code" /></a>
    <a href="https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers"><img src="https://img.shields.io/badge/GitHub_Copilot-24292f?style=flat-square&logo=githubcopilot&logoColor=white" alt="GitHub Copilot" /></a>
    <a href="https://antigravity.google/docs/mcp"><img src="https://img.shields.io/badge/Antigravity-24292f?style=flat-square" alt="Antigravity" /></a>
    <a href="https://github.com/google-gemini/gemini-cli/blob/main/docs/tools/mcp-server.md"><img src="https://img.shields.io/badge/Gemini_CLI-24292f?style=flat-square&logo=googlegemini&logoColor=white" alt="Gemini CLI" /></a>
    <a href="https://docs.x.ai/build/features/mcp-servers"><img src="https://img.shields.io/badge/Grok-24292f?style=flat-square" alt="Grok" /></a>
    <a href="https://docs.devin.ai/desktop/devin-local/customizations"><img src="https://img.shields.io/badge/Devin_%2F_Windsurf-24292f?style=flat-square&logo=windsurf&logoColor=white" alt="Devin / Windsurf" /></a>
    <a href="https://www.jetbrains.com/help/ai-assistant/mcp.html"><img src="https://img.shields.io/badge/JetBrains-24292f?style=flat-square&logo=jetbrains&logoColor=white" alt="JetBrains" /></a>
    <a href="https://zed.dev/docs/ai/mcp"><img src="https://img.shields.io/badge/Zed-24292f?style=flat-square&logo=zedindustries&logoColor=white" alt="Zed" /></a>
    <a href="https://docs.cline.bot/mcp/mcp-overview"><img src="https://img.shields.io/badge/Cline-24292f?style=flat-square&logo=cline&logoColor=white" alt="Cline" /></a>
    <a href="https://opencode.ai/docs/mcp-servers/"><img src="https://img.shields.io/badge/OpenCode-24292f?style=flat-square&logo=opencode&logoColor=white" alt="OpenCode" /></a>
    <a href="https://kiro.dev/docs/mcp/configuration/"><img src="https://img.shields.io/badge/Kiro-24292f?style=flat-square" alt="Kiro" /></a>
    <a href="https://moonshotai.github.io/kimi-code/en/customization/mcp.html"><img src="https://img.shields.io/badge/Kimi_Code-24292f?style=flat-square&logo=kimi&logoColor=white" alt="Kimi Code" /></a>
    <a href="https://github.com/QwenLM/qwen-code/blob/main/docs/users/features/mcp.md"><img src="https://img.shields.io/badge/Qwen_Code-24292f?style=flat-square&logo=qwen&logoColor=white" alt="Qwen Code" /></a>
    <a href="https://lmstudio.ai/docs/app/mcp"><img src="https://img.shields.io/badge/LM_Studio-24292f?style=flat-square&logo=lmstudio&logoColor=white" alt="LM Studio" /></a>
    <a href="https://goose-docs.ai/docs/getting-started/using-extensions/"><img src="https://img.shields.io/badge/goose-24292f?style=flat-square" alt="goose" /></a>
    <a href="https://docs.warp.dev/knowledge-and-collaboration/mcp"><img src="https://img.shields.io/badge/Warp-24292f?style=flat-square&logo=warp&logoColor=white" alt="Warp" /></a>
    <a href="https://ampcode.com/manual"><img src="https://img.shields.io/badge/Amp-24292f?style=flat-square&logo=amp&logoColor=white" alt="Amp" /></a>
  </p>

  <p>
    <a href="#kurulum">Kurulum</a> ·
    <a href="#asistanını-bağla">Asistanını bağla</a> ·
    <a href="#neler-yapabilir">Neler yapabilir</a> ·
    <a href="#güvenlik-ve-gizlilik">Güvenlik</a> ·
    <a href="docs/advanced.md">Dokümantasyon</a> ·
    <a href="#english">English</a>
  </p>

  <img src="https://raw.githubusercontent.com/yatuk/itu-mcp/main/docs/demo.gif" alt="İTÜ MCP tanıtımı" width="100%" />

  <sub><a href="docs/demo.mp4">Sesli ve tam çözünürlüklü video</a></sub>

</div>

## Ne işe yarar?

Ödev Ninova'da, not OBS'de, yemek Portal'da, fizik yoklaması başka bir sitede. Bunu kurunca hepsini kullandığın yapay zeka asistanına sorabiliyorsun. Program kendi hesabınla siteye girip bilgiyi okuyor, asistan da sana anlatıyor.

Örneğin şunları sorabilirsin:

| Soru | Kaynak |
|:---|:---|
| Bu hafta neler var? | Ninova, Moodle, OBS, fizik havuz, mail |
| Son baktığımdan beri ne değişti? | Hepsi, tek çağrıda |
| Hangi derste kaç devamsızlık hakkım kaldı? | OBS, Ninova, fizik havuz |
| Vize notlarım açıklandı mı? Hepsinden BB alırsam ortalamam kaç olur? | OBS |
| Bu dersten BA için finalde kaç almalıyım? | OBS, Ninova |
| Fizik yoklamam ve kısa sınav notlarım nasıl? | Fizik havuz sitesi |
| Bu dersi geçen yıl kim verdi, kaç kişi AA aldı? | Ders arşivi |
| Bu CRN'ler çakışıyor mu, hangi şubede yer var? | OBS ders programı |
| Mezuniyetime ne kaldı, gelecek dönem ne almalıyım? | OBS ve ders arşivi |
| Ödevim için hakemli makale bul. | OpenAlex, kütüphane |
| Bugün yemekte ne var, mekik kaçta? | Portal, SKS |
| Geçen yıl staj ofisinden gelen mailleri bul. | İTÜ Mail |

## Kurulum

### En kolayı: asistanına kurdur

Claude Code, Codex, Cursor ya da terminal komutu çalıştırabilen başka bir asistan kullanıyorsan, aşağıdaki metni kopyalayıp ona gönder. Kurulumu o yapar. Şifreni yalnız sen, kendi terminalinde girersin.

```text
Bilgisayarıma itu-mcp kur (https://github.com/yatuk/itu-mcp). Adımlar:
1. Python 3.11 veya üstü var mı bak. Yoksa nasıl kuracağımı söyle ve dur.
2. pipx yoksa kur: python -m pip install --user pipx, sonra python -m pipx ensurepath.
3. pipx install "itu-mcp[keyring]" çalıştır. Zaten kuruluysa pipx upgrade itu-mcp çalıştır.
4. İTÜ şifremi bana sorma ve hiçbir dosyaya yazma. Bunun yerine kendi terminalimde
   itu-mcp setup komutunu çalıştırmamı söyle ve bitirdiğimi yazana kadar bekle.
5. itu-mcp connect çalıştır. Asistanlarımı kendisi bulup bağlar.
6. itu-mcp doctor çalıştır. Sorun çıkarsa doctor'un önerdiği çözümü uygula.
7. Asistanı yeniden başlatmamı söyle. Sonra "Ninova'daki derslerimi listele" diye denememi iste.
```

### Claude Desktop, terminal kullanmadan

[Son sürümden](https://github.com/yatuk/itu-mcp/releases/latest) işletim sistemine uygun `.mcpb` dosyasını indir ve çift tıkla. Claude Desktop kullanıcı adını ve şifreni sorar. Python gerekmez.

### Diğer tüm asistanlar

Python 3.11 veya üstü ve [pipx](https://pipx.pypa.io) gerekir.

```bash
pipx install "itu-mcp[keyring]"
itu-mcp setup
itu-mcp connect
```

| Komut | Ne yapar |
|:---|:---|
| `itu-mcp setup` | İTÜ e-postanı ve şifreni sorar, işletim sisteminin anahtar zincirine kaydeder. |
| `itu-mcp connect` | Claude Desktop, Claude Code, Cursor, Codex, ChatGPT masaüstü, VS Code, GitHub Copilot ve Antigravity'yi bulup bağlar. Ayar dosyasına şifre yazmaz, önce yedek alır. |
| `itu-mcp doctor` | Kurulumu denetler, sorun varsa çözümünü yazar. |

Asistanı yeniden başlatıp "Ninova'daki derslerimi listele" yaz. Liste geldiyse kurulum tamam.

Şifre vermeden de kullanabilirsin: `setup` adımını atla. Ders programı, sınav takvimi, ders arşivi, not dağılımları, kütüphane kataloğu ve mekik saatleri giriş istemez.

## Asistanını bağla

`itu-mcp connect` şunları kendisi bağlar: Claude Desktop, Claude Code, Cursor, Codex, ChatGPT masaüstü, VS Code, GitHub Copilot ve Google Antigravity. Diğerlerinde ya da elle kurmak istersen bir kez şu adımı yap:

| Asistan | Bağlama |
|:---|:---|
| [Claude Code](https://code.claude.com/docs/en/mcp) | `claude mcp add --scope user itu -- itu-mcp` |
| [Codex CLI, Codex IDE eklentisi, ChatGPT masaüstü](https://learn.chatgpt.com/docs/extend/mcp) | `codex mcp add itu -- itu-mcp` (üçü aynı ayarı paylaşır) |
| [VS Code](https://code.visualstudio.com/docs/agent-customization/mcp-servers) | Komut paletinde `MCP: Add Server` |
| [GitHub Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers) | `copilot mcp add itu -- itu-mcp` |
| [Google Antigravity](https://antigravity.google/docs/mcp) | `agy mcp add itu itu-mcp` |
| [Gemini CLI](https://github.com/google-gemini/gemini-cli/blob/main/docs/tools/mcp-server.md) | `gemini mcp add -s user itu itu-mcp` |
| [Grok Build](https://docs.x.ai/build/features/mcp-servers) | `grok mcp add --scope user itu -- itu-mcp` |
| [OpenCode](https://opencode.ai/docs/mcp-servers/) | `opencode mcp add itu --global -- itu-mcp` |
| [Cline](https://docs.cline.bot/mcp/mcp-overview) | `cline mcp add itu --yes -- itu-mcp` ya da MCP Servers > Configure |
| [Qwen Code](https://github.com/QwenLM/qwen-code/blob/main/docs/users/features/mcp.md) | `qwen mcp add itu itu-mcp` |
| [Amp](https://ampcode.com/manual) | `amp mcp add itu -- itu-mcp` |
| [goose](https://goose-docs.ai/docs/getting-started/using-extensions/) | `goose configure` > Add Extension > Command-line Extension |
| [Zed](https://zed.dev/docs/ai/mcp) | Settings > AI > MCP Servers > Add Local Server |
| [JetBrains AI Assistant](https://www.jetbrains.com/help/ai-assistant/mcp.html) | Settings > Tools > AI Assistant > MCP, aşağıdaki JSON |
| [Devin Desktop (eski Windsurf)](https://docs.devin.ai/desktop/devin-local/customizations) | `~/.config/devin/mcp_config.json`, aşağıdaki JSON |
| [Kiro](https://kiro.dev/docs/mcp/configuration/) | `~/.kiro/settings/mcp.json`, aşağıdaki JSON |
| [Kimi Code](https://moonshotai.github.io/kimi-code/en/customization/mcp.html) | `~/.kimi-code/mcp.json`, aşağıdaki JSON |
| [LM Studio](https://lmstudio.ai/docs/app/mcp) | Program > Install > Edit mcp.json, aşağıdaki JSON |
| [Warp](https://docs.warp.dev/knowledge-and-collaboration/mcp) | `/add-mcp`, aşağıdaki JSON |

JSON isteyen istemciler için:

```json
{
  "mcpServers": {
    "itu": { "command": "itu-mcp" }
  }
}
```

Asistan komutu bulamazsa `itu-mcp` yerine tam yolunu yaz. Yolu Windows'ta `where itu-mcp`, macOS ve Linux'ta `which itu-mcp` gösterir. Anahtar zinciri kullanmadan kurulum: [docs/installation.md](docs/installation.md).

**Web ve mobil:** claude.ai ve chatgpt.com yerel programlara bağlanamaz, kendi uzak sunucunu kurman gerekir. Anlatımı [docs/advanced.md](docs/advanced.md#remote-http-server-chatgpt--claudeai-custom-connectors) içinde.

**Antigravity eklentisi:** hazır sorular ve hangi soruya hangi aracın baktığını anlatan beceriyle gelir. Önce `itu-mcp setup` ile hesabını kaydet, [uv](https://docs.astral.sh/uv/) kur, sonra:

```bash
git clone https://github.com/yatuk/itu-mcp.git
agy plugin install itu-mcp/plugin/itu-mcp
```

`itu-mcp connect` zaten bağladıysa ikisinden yalnız birini kullan, yoksa her araç iki kez görünür: `agy mcp remove itu`.

Listede olmayan bir asistan kullanıyorsan ve yerel (stdio) MCP sunucusu ekleyebiliyorsa, komut olarak `itu-mcp` yazman yeterli.

## Neler yapabilir?

| Grup | Kapsam | Giriş |
|:---|:---|:---:|
| `ninova`, `files` | Ödev, duyuru, not, yoklama, ders dosyaları, teslim takibi, ödev yükleme | İTÜ |
| `obs`, `registration` | Notlar, devamsızlık, transkript, program, mezuniyet durumu, OBS duyuruları, anketler, kayıt geçmişi, kayıt taslağı ve seçmeli gruplar | İTÜ |
| `moodle` | Moodle dersleri. Fizik, kimya, matematik havuz belgeleri. Fizikte yoklama, kısa sınav ve sınav sonucu | Karma |
| `portal` | Yemekhane, kampüs kartı, etkinlik, burs, yurt, staj, bildirimler, yardım talepleri | İTÜ |
| `kovan` | Kovan dosya bulutu: listeleme, arama, okuma, indirme, kota, paylaşımlar; yükleme, taşıma, çöpe silme, herkese açık bağlantı | İTÜ |
| `mail` | Tüm klasörlerde arama, yazışma ve ek okuma, taslak, gönderme, yanıtlama ve taşıma | İTÜ |
| `calendar` | Sınav, quiz ve teslimleri webmail takvimine (CalDAV) yazma; iPhone takvimine bir kez eklenir | Webmail CalDAV |
| `planning` | GANO simülasyonu, finalde gereken not, hedef ortalama, çakışma, ön şart ve dönem planı | Karma |
| `public`, `campus` | Ders programı, boş kontenjan ve derslik, resmi ders denklikleri, sınav takvimi, rehber, mekik, takvim (.ics) | Yok |
| `archive` | 2016'dan bugüne açılan dersler, hocalar, doluluk ve not dağılımları | Yok |
| `library` | Makale arama ve lisanslı veritabanları. Katalog ve hesap araçları şu an çalışmıyor, site tarayıcı doğrulaması istiyor. ProQuest isteğe bağlı | Karma |
| `hocametre` | notkutusu.com'daki öğrenci puanları ve şubelerin hocaya göre karşılaştırması | Yok |
| `itu_sites` | Akademisyen profilleri, yarı zamanlı öğrenci işleri | Yok |
| `ceremony` | Mezuniyet töreni katılımı ve misafirler | İTÜ |

Araçların tamamı ve parametreleri: [docs/advanced.md](docs/advanced.md#exposed-tools).

Genel bakış için dört araç var. Hangisini ne zaman kullanacağın:

| Soru | Araç |
|:---|:---|
| "Güncel bak", "ne değişti?" | `get_digest`: mail, duyuru, not, teslim, yoklama ve fizik havuzu tek çağrıda; önce son kontrolden beri değişenler. Okunamayan kaynak varsa en başta söyler |
| "Bu hafta neyim var?" | `get_week_overview`: tarih sırasıyla teslimler, sınavlar, quizler, devamsızlık riski |
| Ninova eşitleme geçmişi | `get_updates`: yalnızca kaydedilmiş Ninova değişiklikleri, siteye bağlanmaz |
| Ninova ana sayfası | `get_dashboard`: yalnızca Ninova'nın kendi özeti |


Çoğu araç grubu açık gelir (114 aracın 90'ı). Kapalı gelenler: `library`, `kovan`, `calendar` ve `ceremony` (mezuniyet töreni). Bunları istediğinde aç, kullanmadığın grupları da kapat:

```bash
NINOVA_TOOLSETS=all                  # hepsi
NINOVA_TOOLSETS=default,kovan        # açık gelenler ve Kovan
NINOVA_DISABLED_TOOLSETS=campus,portal  # bunları kapat
```

`itu-mcp setup`, Claude Code'u `all` ile kurar; Claude Code araç tanımlarını yalnızca gerektiğinde yüklüyor.

Hazır akışlar, asistanın destekliyorsa `/` menüsünde çıkar: `weekly_briefing`, `plan_next_term`, `registration_week`, `check_course_eligibility`, `research_course`, `gpa_scenario`.

## Güvenlik ve gizlilik

Program senin bilgisayarında çalışır. Arada bize ait bir sunucu yok, kullanım verisi de toplamıyoruz.

İTÜ şifren yalnızca İTÜ'nün giriş, Moodle ve e-posta sunucularına, `kovan` grubunu açtıysan bir de Kovan'a gider. Kütüphane hesabının şifresi ayrıdır. Onu kütüphane kataloğu kullanır, ProQuest'i açtıysan bir de İTÜ'nün OpenAthens giriş sayfası.

Hesabında değişiklik yapan araçlar önce ne yapacağını gösterir, sonra onayını ister:

| Ne yapar | Baştan | Ayarı |
|:---|:---|:---|
| Ödev yükleme | Açık | |
| Mail gönderme, taslak, taşıma | Açık | `NINOVA_MAIL_WRITES=0` kapatır |
| Kovan'da yükleme, taşıma, silme, paylaşım bağlantısı | Grup kapalı | `NINOVA_KOVAN_WRITES=0` kapatır |
| OBS iletişim bilgisi ve fotoğraf | Açık | `NINOVA_OBS_PROFILE_WRITES=0` kapatır |
| Mezuniyet töreni katılımı ve misafirler | Grup kapalı | `NINOVA_OBS_CEREMONY_WRITES=0` kapatır |
| Kayıt taslağını silme | Açık | `NINOVA_OBS_REGISTRATION_WRITES=0` kapatır |
| Kayıt taslağını kaydetme | Kapalı | `NINOVA_OBS_REGISTRATION_WRITES=1` açar |
| Gerçek ders kaydı | Kapalı | `NINOVA_OBS_REGISTRATION_SUBMIT=1` açar |

Kovan'a yalnızca programın kendi `downloads` klasöründeki dosyalar yüklenir. Mailleri kalıcı olarak silmez. Asistanında `mail_send` için "her zaman izin ver" seçme, çünkü asistan yabancılardan gelen mailleri de okuyor.

Bazı araçlar İTÜ dışındaki sitelere de sorgu atar. Hiçbirine İTÜ şifren gitmez:

- `itu-ders.com` ve itu-helper veri seti: ders arşivi ve ön şartlar
- OpenAlex: makale araması
- notkutusu.com: hoca puanları, yalnızca hoca adı gönderilir
- ProQuest: yalnızca sen açarsan

Okunan bilgiler kullandığın asistana gider. Orada ne olduğu o şirketin gizlilik politikasına bağlı.

Oturum bilgileri ve indirdiğin dosyalar `~/.ninova_state` klasöründe durur, klasörü silersen hepsi gider. Kayıtlı şifreyi silmek için `itu-mcp logout --forget-password` yaz.

Duyuruları ve mailleri başkaları yazıyor. İçlerinde asistana yönelik bir talimat görürsen uymasına izin verme. Kayıt, not ve mezuniyet gibi konularda da karar vermeden önce OBS'ye bak.

Ayrıntılar: [docs/security.md](docs/security.md). Güvenlik açığı için [özel bildirim](https://github.com/yatuk/itu-mcp/security/advisories/new).

## Sorun giderme

| Belirti | Çözüm |
|:---|:---|
| Ne olduğunu bilmiyorum | `itu-mcp doctor --online` |
| `itu-mcp` komutu bulunamadı | `pipx ensurepath` çalıştır, yeni terminal aç |
| OBS oturumu düştü | Kendisi bir kez yeniden giriş yapar. Yine olmazsa asistana "oturumu yenile" de, OBS'nin tarayıcıda açıldığına bak |
| İTÜ girişte CAPTCHA ya da kod istiyor | Araç şifreyi tekrar tekrar göndermez ve bunu söyler. Ninova'yı tarayıcıda açıp ne istediğine bak, sonra asistana "oturumu yenile" de |
| Giriş başarısız | Kullanıcı adını tam e-posta olarak yaz: `ad.soyad@itu.edu.tr` |
| Asistan araçları görmüyor | Asistanı tamamen kapatıp aç, olmazsa komutun tam yolunu yaz |
| Codex bağlı ama araçları görmüyor | Codex 0.163'te bu sorun var, 0.180 ile çalışıyor: `npm install -g @openai/codex@latest` |

Çözülmezse [sorun kaydı aç](https://github.com/yatuk/itu-mcp/issues). Şifreni ve öğrenci numaranı yazma.

## Dokümantasyon ve katkı

| | |
|:---|:---|
| [Kurulum](docs/installation.md) | Tüm kurulum yolları ve elle yapılandırma |
| [Gelişmiş kullanım](docs/advanced.md) | Araçlar, ayarlar, uzak sunucu, Docker |
| [Kayıt planlama](docs/registration-planning.md) | Taslak, seçmeli grup ve plan kontrolü |
| [Kütüphane](docs/library-catalog.md) | Katalog, veritabanları, makale arama, ProQuest |
| [Değişiklik günlüğü](CHANGELOG.md) | Sürüm notları |
| [Katkı rehberi](CONTRIBUTING.md) | Geliştirme ortamı, testler ve PR |

Kimya ve matematik havuz siteleri için katkı bekleniyor: [#13](https://github.com/yatuk/itu-mcp/issues/13).

## English

İTÜ MCP is an unofficial, open source [Model Context Protocol](https://modelcontextprotocol.io) server for students of Istanbul Technical University. It runs on your own computer and lets an AI assistant read your Ninova, OBS, Moodle, Portal, library and mail data, plus the public course schedule and a course archive going back to 2016.

```bash
pipx install "itu-mcp[keyring]"
itu-mcp setup
itu-mcp connect
```

It works with the clients listed [above](#asistanını-bağla) and any other client that supports local stdio servers. Uploading an assignment asks for confirmation first. Sending mail needs your approval of a preview, and saving a registration draft or registering for courses is off until you enable it. There is no telemetry. Your İTÜ password is sent only to İTÜ's own sign-in, Moodle and mail servers, and to Kovan if you turn that group on. See [installation](docs/installation.md), [advanced usage](docs/advanced.md) and [security](docs/security.md).

## Teşekkür

[Hikmet Gultekin](https://github.com/hikmedit)'in [ninova-mcp](https://github.com/hikmedit/ninova-mcp) projesi üzerine kuruldu. [tzi4](https://github.com/tzi4) İTÜ Mail, kayıt planlama ve not dağılımı araçlarıyla pek çok OBS düzeltmesini ekledi.

## Lisans

[MIT](LICENSE). İstanbul Teknik Üniversitesi ile resmi bir bağlantısı yoktur.
