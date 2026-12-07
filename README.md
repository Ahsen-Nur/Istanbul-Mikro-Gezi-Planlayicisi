# İstanbul Mikro Gezi Planlayıcısı

İstanbul’da birkaç saatlik gezi planlamak isteyen ziyaretçiler ve şehir sakinleri için tasarlanan bir ders projesi. Kullanıcı gezi isteğini doğal dille yazar. MCP tabanlı agent, uygun durakları ve ulaşım seçeneklerini değerlendirerek izlenebilir bir gezi planı önerir.

**Proje durumu** · MCP sunucusu, agent, REST API ve Türkçe gezi planlama arayüzü hazır.

Aşama 11 doğrulaması: **123/123 benzersiz backend testi** (izole PostgreSQL dahil), **19/19 Playwright testi** (toplam **142/142** benzersiz otomatik test), TypeScript kontrolü ve production build başarılı. Kaynaklı açılış saati, giriş ücreti, erişilebilirlik ve bağlama duyarlı priz/Wi-Fi/bilgisayar uygunluğu zenginleştirmesi tamamlandı. [Güncel Aşama 11 kanıtı](docs/validation/stage11-results.json) ve [Aşama 09 kaydı](docs/validation/stage09-results.json) kontrollü testler ile canlı servis sonuçlarını ayırır.

## Temel özellikler

- Doğal dille gezi isteği ve isteğe bağlı tercih formu. İlgi alanı, bütçe, tarih ve saat, toplam süre, başlangıç noktası, ulaşım tercihi ve erişilebilirlik gereksinimleri belirtilebilir.
- Mekân arama, adresleri koordinata dönüştürme, durakları sıralama ve rota hesaplama. Plan, ziyaret sürelerini ve kaynağı doğrulanmış çalışma saatleri ile giriş ücretlerini hesaba katar.
- Planın süre, bütçe, açılış saati ve erişilebilirlik açısından kontrolü. Bir koşul karşılanmadığında agent alternatifleri değerlendirir ve çözülemeyen kısıtları kullanıcıya açıklar.
- Durak sırası, tahmini süre ve mesafe, rota haritası, kullanılan varsayımlar ve doğrulanamayan bilgilerin gösterimi.
- Planı, tekil mekân önerilerini ve öneri listelerini ayrı ayrı kaydetme, yeniden açma ve planı kullanıcı geri bildirimiyle revize etme. Favori kayıtları kullanılan tarayıcıda saklanır.
- MCP çağrılarının araç adı, durum, süre ve güvenle paylaşılabilir kısa sonuç özetiyle gösterimi. Modelin gizli akıl yürütmesi kaydedilmez.

## Mimari ve tasarım belgeleri

React arayüzü FastAPI üzerinden agent ile iletişim kurar. Agent, yapılandırılabilir bir sağlayıcı üzerinden gerçek bir LLM kullanır ve öğrenci tarafından geliştirilen MCP sunucusuna MCP istemcisiyle bağlanır. İstemci araçları protokol üzerinden keşfeder. Özel MCP sunucusu altı işlevsel MCP aracını sunar: `search_places`, `geocode_location`, `get_place_details`, `get_route`, `validate_itinerary` ve `find_alternatives`.

Agent, planın mevcut durumunu takip ederek gerekli araçları dinamik seçer, sonuçları değerlendirir ve gerekirse yeniden planlar. Araç gerektirmeyen istekler araç çağrısı olmadan yanıtlanır. Geçerli bir plan bulunduğunda, kullanıcıdan bilgi gerektiğinde veya deneme sınırı dolduğunda süreç sonlanır. Harici servis hatalarında varsa uygun alternatif, kısmi sonuç veya haritasız durak listesi sunulur. Eksik rota verisi kullanıcıya bildirilir.

| Belge | İçerik |
| --- | --- |
| [Ürün gereksinimleri](docs/PRD.md) | Kullanıcılar, iş akışları, kapsam ve kapsam dışı özellikler |
| [Mimari](docs/architecture.md) | Bileşenler, Mermaid veri akışı, MCP iletişimi, agent döngüsü ve hata davranışları |
| [API belirtimi](docs/api-spec.md) | REST uçları, istek ve yanıt örnekleri, hata kodları |
| [Veri modeli](docs/data-model.md) | ER şeması, alanlar, ilişkiler, indeksler ve saklama gerekçeleri |
| [Beş dakikalık demo](docs/demo.md) | Canlı örnekler ve tekrar edilebilir testler |
| [Rapor taslağı](docs/rapor-taslagi.md) | Mimari, araçlar, teknoloji, senaryolar, sınırlılıklar ve katkılar |

Ders demosunda hem canlı servis akışı hem tekrarlanabilir test senaryoları kullanılabilir.

## Önerilen teknoloji yığını

| Alan | Öneri |
| --- | --- |
| Backend | [Python](https://docs.python.org/3/) ve [FastAPI](https://fastapi.tiangolo.com/) |
| MCP | Resmî [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) ve SDK içindeki FastMCP |
| Frontend | [React](https://react.dev/), [TypeScript](https://www.typescriptlang.org/docs/) ve [Vite](https://vite.dev/guide/) |
| Veritabanı | [PostgreSQL](https://www.postgresql.org/docs/current/), [SQLAlchemy](https://docs.sqlalchemy.org/) ve [Alembic](https://alembic.sqlalchemy.org/) |
| Harita | [Leaflet](https://leafletjs.com/reference.html) ve [OpenStreetMap](https://www.openstreetmap.org/copyright) |
| Rota ve konum | [openrouteservice](https://giscience.github.io/openrouteservice/api-reference/) adaptörü |
| Dil modeli | Sunucu tarafında yapılandırılabilen gerçek bir LLM sağlayıcısı (canlı doğrulama: Google Gemini `gemini-3.5-flash-lite`) |

## Kurulum ve çalıştırma

GitHub sayfası kaynak kodu ve belgeleri gösterir. Uygulama yerel olarak çalışır. Docker Desktop açıkken VS Code terminalinde depo kökünden çalıştırın.

```sh
cp -n .env.example .env
# Yerel .env içinde sağlayıcınızın gerçek LLM/ORS ayarlarını tamamlayın.
bash dev.sh
```

`.env` zaten varsa koruyun; örnek dosyadaki boş servis anahtarları canlı planlama sağlamaz. `LLM_BASE_URL` ve `LLM_MODEL` seçtiğiniz sağlayıcıyla uyumlu olmalıdır (yerel nihai doğrulamada OpenAI uyumlu Gemini ucu ve `LLM_MODEL=gemini-3.5-flash-lite` kullanılmıştır). Yerelde 5432 başka bir projede kullanılıyorsa `POSTGRES_PORT=5433` seçin; mevcut kurulumumuz 5433 kullanır.

Komut eksik bağımlılıkları kurar, PostgreSQL’i başlatır, migration’ı uygular ve iki geliştirme sunucusunu açar. İlk kurulum için Python 3.13 ve Node.js 22.12+ ile npm gerekir.

`bash dev.sh` çalışırken aşağıdaki adresleri uygulamayı başlattığınız bilgisayarda tarayıcının adres çubuğuna yapıştırın. Terminali açık bırakın.

- Yerel arayüz · `http://127.0.0.1:5173/`
- Backend sağlık kontrolü · `http://127.0.0.1:8000/health` · Beklenen yanıt `{"status":"ok"}`

`Ctrl+C` backend ve frontend’i durdurur. PostgreSQL’i durdurmak için depo kökünde `docker compose down` çalıştırın.

- [Backend ve PostgreSQL kurulumu](backend/README.md) · Python ortamı, Docker Compose, Alembic ve health kontrolü.
- [Frontend kurulumu](frontend/README.md) · Vite API yönlendirmesi, TypeScript denetimi, üretim derlemesi ve tarayıcı testleri.
- [MCP keşfi ve araç örnekleri](backend/README.md#mcp-sunucusu) · Stdio üzerinden çalıştırma ve test komutları.

Kök dizindeki `.env.example`, yerel PostgreSQL ve backend servis ayarlarını içerir. Vite varsayılan olarak `/api` isteklerini yerel FastAPI sunucusuna iletir. Farklı bir hedef için `FRONTEND_API_PROXY_TARGET` ayarlanabilir.

## Veri kaynakları ve atıf gereklilikleri

- **Harita.** Harita üzerinde görünür biçimde “© OpenStreetMap contributors” atfı ve lisans bağlantısı gösterilecek. Standart OSM harita döşemeleri kullanılırsa önbellekleme ve toplu indirme kuralları dâhil döşeme kullanım politikasına uyulacak. [OpenStreetMap lisans ve atıf bilgileri](https://www.openstreetmap.org/copyright) · [OSMF döşeme politikası](https://operations.osmfoundation.org/policies/tiles/)
- **Rota ve konum.** Güncel HeiGIT taban adresi `https://api.heigit.org` üzerinden `GET /pelias/v1/search` ve `POST /openrouteservice/v2/directions/{profile}/geojson` kullanılır. Ham anahtar `Authorization` başlığında iletilir. Rota başına en fazla 50 nokta kabul edilir. Standard pano örneğinde günlük 2.000 Directions ve 3.000 Geocoding isteği yer alır. Uygulamada etkin günlük ve varsa dakikalık sınırlar, ilgili anahtar ve uç için HeiGIT panosundan doğrulanmalı. Kota hataları otomatik tekrar edilmez. [Güncel API örnekleri](https://playground.heigit.org/) · [Barındırılan API kısıtları](https://giscience.github.io/openrouteservice/hosted-api-restrictions) · [HeiGIT kota açıklaması](https://ask.openrouteservice.org/t/quota-exceeded-on-directions-while-dashboard-shows-full-quota-standard-key/8068) · [Hesap planları](https://account.heigit.org/info/plans)
- **Rota ve konum atfı.** Sunucu "© openrouteservice.org by HeiGIT | Map data © OpenStreetMap contributors" atfını sonuçla birlikte döndürür. Sonuçları gösterirken atfı görünür tutun ve Pelias sonucunda belirtilen kaynak veri kümesinin lisansına uyun. HeiGIT, güncel API sonuçlarının CC BY-SA 4.0 kapsamında olduğunu belirtiyor. OSM verisi için ODbL atıf ve paylaşım koşulları ayrıca geçerlidir. [HeiGIT kullanım koşulları](https://account.heigit.org/info/tos) · [HeiGIT lisans açıklaması](https://ask.openrouteservice.org/t/free-plan-in-an-app-with-a-paid-tier-license-cc-by-sa-4-0-personal-data-and-attribution-questions/8079) · [OSM lisansı](https://www.openstreetmap.org/copyright)
- **Mekân bilgileri.** Çalışma saatleri, ücret ve erişilebilirlik bilgileri için her alanın kaynağı ve son doğrulanma zamanı saklanacak. Kaynağı doğrulanamayan alanlar bilinmiyor olarak gösterilecek. Tahmini ziyaret süresi planlama varsayımı olarak işaretlenecek.
- **Kategori keşfi.** İlçe/kategori aramaları Overpass idari alan sorgusunu, boş veya başarısız sonuçta aynı HeiGIT hesabının POI servisini kullanır. Yedek POI adaylarının İstanbul ve ilçe bağlamı reverse geocoding ile kontrol edilir; 2 km/10 aday ve kısa süreli önbellek sınırları vardır. [Ayrıntılar](docs/integration-validation.md).
- **OSM mekân zenginleştirmesi.** Pelias aramasından gelen OpenStreetMap nesne kimlikleri, mevcut MCP araçları içinde Overpass API ile toplu sorgulanır. Overpass kullanılamadığında yalnızca bu kimlikler Nominatim lookup ile yedek olarak sorgulanır; sonuçlar kullanıcı cache dizinindeki SQLite önbelleğinde yedi gün saklanır ve istekler en az 1,1 saniye aralıkla sınırlandırılır. Tanınan turistik mekân türleri ve desteklenen açılış saati/ücret etiketleri kullanılır; bulunmayan veya çözümlenemeyen bilgiler doğrulanmış sayılmaz. Her iki servis kullanılamadığında doğrulanmamış işletmeler gezi durağı olarak sunulmaz. OpenStreetMap verisi ODbL kapsamındadır; atıf ve lisans koşulları geçerlidir. Canlı servis erişimi ve veri kapsamı ortama göre değişebilir.

## Yapılandırma ve test

| Değişken | Kullanımı |
| --- | --- |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_PORT` | Yerel veritabanı ve portu |
| `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` | OpenAI uyumlu LLM erişimi |
| `ORS_API_KEY` | HeiGIT geocoding ve rota erişimi |
| `FRONTEND_API_PROXY_TARGET` | İsteğe bağlı Vite API sunucusu adresi |

Örnek dosyada servis anahtarları boştur. Gerçek değerleri Git tarafından yok sayılan yerel `.env` içinde tutun.

```sh
PYTHONPATH=backend .venv/bin/python -m unittest discover -s backend/tests -v
npm --prefix frontend run build
npm --prefix frontend exec -- playwright install chromium
npm --prefix frontend test
```

Backend test komutu paket kurulumu sonrasında çalıştırılır; bağımsız çalıştırmak için `cd backend` ile backend dizinine geçip `python -m unittest discover -s tests -v` kullanın.

PostgreSQL entegrasyon testi ve migration kontrolleri için [backend rehberine](backend/README.md), beş dakikalık sunum için [demo akışına](docs/demo.md) bakın.

Güncel kategori keşfi, HeiGIT POI yedeği, karar sözleşmesi, Aşama 09 canlı senaryo süreleri/MCP çağrı sayıları ve dinamik araç seçimi kanıtları: [teknik entegrasyon notları](docs/integration-validation.md#aşama-09-doğrulaması) ve [Aşama 09 doğrulama kaydı](docs/validation/stage09-results.json).

Nihai teknik kabul matrisi, ready/partial/failed ayrımı ve kalıcı test kanıtları: [teknik teslim denetimi](docs/technical-delivery-audit.md).


## Desteklenen kapsam ve kaydedilen öneriler

Sistem İstanbul mikro gezileri içindir. Kategori keşfi: **kafe, kütüphane, park/bahçe, müze, tarihî yapı/anıt/saray, sanat galerisi/kültür merkezi, sahil, ibadet yeri ve manzara noktası**. Geniş tarih/kültür teması uyumlu türleri birlikte değerlendirir. Açık kategori odaklı istekler ilgisiz türlerle tamamlanmaz; sahil+kafe gibi karma istekler korunur. Coğrafi bölge izinsiz genişletilmez. Sosyal tesis için güvenilir ayrı etiket eşlemesi bulunmadığından destek vaat edilmez; hastane, eczane, benzinlik, okul ve mağaza arama kapsamı dışındadır. Yeni kategori veya servis eklenmedi.

Listeleme sayısı gezi durak sayısından ayrıdır: “Fatih'te yedi kütüphane öner” 7 öneri hedefler. Varsayılan 5, tek liste üst sınırı 20'dir. Tek MCP çağrısı en fazla 10 arama / 9 alternatif adayı alır; Planner gerekirse sonuçları tekilleştirerek birleştirir. Yeterli aday varsa tek araçla biter; yetersiz havuzda aynı bölge/kategoride Gemini kararı veya sınırlı fallback ile `find_alternatives` çalışır. Tekrarlanan havuzda durur. Sonuçta bulunan/istenen sayı ve eksiklik nedeni görünür; daha çok aday için ilgisiz mekân eklenmez.

Favoriler üç ayrı türdür: gezi rotaları (`istanbul-mikro-gezi:favorites`), tekil mekânlar (`istanbul-mikro-gezi:places`) ve kaydedilen öneri listeleri (`istanbul-mikro-gezi:lists`). Rotalar mevcut plan kimlikleriyle, mekânlar kaynak kimliği/ad/kategori/koordinatlarıyla; listeler özgün istek, filtreler ve aday anlık görüntüsüyle tarayıcıda saklanır. Liste sonucu ve araç izi PostgreSQL'de mevcut `Plan.result` JSON kaydında kalıcıdır. Yeniden açılan liste/mekân haritada gösterilir; rota üretimi zorunlu değildir. Tarayıcı kayıtları cihazlar arasında senkronize olmaz; tarayıcı verisi silinirse favori referansları da kaybolur. Mevcut migration **0004 (`head`)**, yeni migration gerekmez. Canlı servislerde Overpass kesintisi, HeiGIT POI 2 km/10 aday sınırı, geçici `llm_timeout` ve kaynak çalışma saati eksiklikleri (`partial`) gerçek dış servis sınırlılıklarıdır; saat/ücret/çalışma imkânları kayıt anından sonra değişebilir ve bilinmeyen bilgiler doğrulanmış sayılmaz.
