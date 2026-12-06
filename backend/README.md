# Backend

Python 3.13, FastAPI, SQLAlchemy, Alembic ve PostgreSQL 17. Yerel geliştirmede PostgreSQL Docker Compose içinde, FastAPI ise ana makinede çalışır.

## Yerel kurulum

Depo kökünden çalıştırın. `.env` zaten varsa mevcut dosyayı kullanın. Yerel örnek parola yalnızca bu geliştirme ortamı içindir. 5432 kullanımda ise `.env` içindeki `POSTGRES_PORT` değerini değiştirin.

```sh
cp -n .env.example .env
docker compose up -d --wait db
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -e ./backend
cd backend
alembic upgrade head
alembic current
alembic check
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Başka bir terminalden `curl --fail http://127.0.0.1:8000/health` çalıştırın. HTTP 200 yanıtı `{"status":"ok"}` olmalı. Bu uç, API sürecinin yanıt verdiğini gösterir. Veritabanı bağlantısını ve migration durumunu `alembic current` ve `alembic check` ile denetleyin. OpenAPI arayüzü `http://127.0.0.1:8000/docs` adresindedir.

## Başlangıç şeması

- `places`, mekânı kaynak ve dış kimlik çiftiyle tanır. Çalışma saatleri ve ücret için ayrı kaynak ve doğrulama zamanı saklanabilir. Bilinmeyen değerler boş kalır.
- `plans`, özgün istek, isteğe bağlı tercihler, durum ve biliniyorsa toplam süre ile maliyet tahminini saklar. Maliyet, para birimiyle birlikte tutulur.
- `plan_stops`, bir planın sıralı duraklarını mekânlarla ilişkilendirir. Varış ve ayrılış zamanlarını, ziyaret süresini ve durağa giden rota etabının özetini tutabilir.
- `agent_runs` ve `tool_calls`, agent ve MCP işlemleri için durum, zamanlama ve kısa operasyonel özet alanları sağlar. Ham model çıktısı, gizli akıl yürütme ve araç yükleri için alan ayrılmadı.
- Plan silindiğinde duraklar, çalışmalar ve araç çağrıları veritabanında zincirleme silinir. Bir durağın kullandığı mekânın silinmesi kısıtlanır. Yerel MVP kayıtları UUID ile açılır.

Migration SQL’ini bağlantı kurmadan incelemek için `backend/` dizininde `alembic upgrade head --sql` çalıştırın.

Depo kökünde `docker compose down` çalıştırarak yerel PostgreSQL’i durdurabilirsiniz. Veriler adlandırılmış bir Docker biriminde saklanır.

## MCP sunucusu

Yerel geliştirme için resmî MCP Python SDK 1.x `FastMCP` sunucusu stdio üzerinden çalışır. İstemci süreci başlatır ve `ClientSession.initialize()`, `list_tools()`, `call_tool()` sırasıyla MCP protokolünü kullanır. Başarılı araç sonuçları `structuredContent` alanında, araç hataları `isError` işaretiyle döner. [Resmî SDK istemci örneği](https://github.com/modelcontextprotocol/python-sdk/blob/main/examples/clients/simple-chatbot/mcp_simple_chatbot/main.py)

Depo kökünde çalıştırın.

```sh
.venv/bin/python -m pip install -e ./backend
.venv/bin/python -m app.mcp_client
.venv/bin/python -m app.mcp_client validate_itinerary '{"stops":[{"place_id":"ornek","arrival":"2026-12-04T10:00:00+03:00","visit_minutes":30}]}'
.venv/bin/python -m unittest discover -s backend/tests -v
```

Arama ve rota araçları için HeiGIT anahtarını yerel `.env` dosyasına veya süreç ortamına `ORS_API_KEY` olarak tanımlayın. Örneğin `.venv/bin/python -m app.mcp_client search_places '{"query":"Kadıköy park","limit":3}'` komutu arama aracını çağırır. Araç keşfi ve `validate_itinerary` anahtarsız çalışır. Testler dış servise bağlanmadan, sabit test yanıtlarıyla gerçek MCP stdio oturumu açar.

| Araç                  | Örnek girdi                                                                                                          | Yanıt                                                                                                    |
| ---------------------- | --------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| `search_places`      | `{"query":"Kadıköy park","limit":3}`                                                                              | Pelias kimliği, ad, koordinat, varsa kategori ve kaynak bilgisi içeren `candidates` listesi           |
| `geocode_location`   | `{"query":"Kadıköy İskele","limit":1}`                                                                           | Koordinat ve adres etiketi olan adaylar                                                                   |
| `get_place_details`  | `{"place_id":"<aramadan gelen kimlik>","lookup_query":"<mekân adı>"}`                                             | Kategori, süre, saat ve ücret için değer ve bilgi durumu. Varsa alan kaynağı ve doğrulama zamanı. |
| `get_route`          | `{"profile":"foot-walking","coordinates":[{"longitude":29.01,"latitude":40.99},{"longitude":29.02,"latitude":41}]}` | `distance_m`, `duration_seconds` ve GeoJSON `LineString`                                            |
| `validate_itinerary` | Yukarıdaki 30 dakikalık örnek                                                                                      | `unknown`, `hours_unknown` ve `scheduled_minutes: 30`                                               |
| `find_alternatives`  | `{"query":"Kadıköy park","excluded_place_id":"<çıkarılan kimlik>"}`                                            | Bu kimlik hariç adaylar ve `requires_validation`                                                       |

- Pelias araması İstanbul çevresindeki yaklaşık bir dikdörtgenle sınırlıdır. `near` yakın sonuçları öne çıkarır. Arama metniyle eşleşme bulunmuyorsa aday listesi boş olabilir.
- Pelias sonuçlarında OpenStreetMap nesne kimliği varsa MCP arama/alternatif/ayrıntı akışı, kimlikleri tek Overpass isteğinde sorgulayarak turistik kategori ile desteklenen `opening_hours`, `fee` ve `charge` etiketlerini zenginleştirebilir. Varsayılan uç `https://overpass-api.de/api/interpreter`; farklı bir uyumlu uç için `OSM_OVERPASS_URL` ayarlanabilir. Overpass kullanılamadığında yalnızca bulunan OSM kimlikleri, Nominatim lookup uç noktasıyla yedek olarak sorgulanır (`OSM_NOMINATIM_URL` ile değiştirilebilir); arama uç noktası kullanılmaz. Lookup sonuçları kullanıcı cache dizinindeki SQLite önbelleğinde yedi gün saklanır ve istekler sistemler arası kilitle en az 1,1 saniye aralıkla yürütülür. Cache veya her iki sağlayıcı da kullanılamıyorsa doğrulanmamış alanlar bilinmiyor kalır. OSM etiketleri güncel veya kapsamlı olmayı garanti etmez, özellikle ücret ve saatler kullanıcıya gösterilmeden önce kontrol edilmelidir. Verinin atıf/lisans şartları için [OSM telif ve lisans bilgilerine](https://www.openstreetmap.org/copyright) bakın.
- Mekân kataloğunda `places.source=heigit-pelias` ve `external_id` eşleşmesi aranır. `opening_hours` haftalık `weekday` (Pazartesi 0), `opens`, `closes` kayıtlarıdır. `admission_fee` ise `amount` ve `currency` alanlarını taşır. Her iki alan kendi kaynağı ve doğrulama zamanı varsa kullanılır. Park için 30 ve müze için 60 dakika ürün varsayımı olarak `estimated` döner. Diğer kategorilerde süre bilinmiyor kalır.
- Doğrulama İstanbul yerel saatine göre haftalık çalışma saatlerini ve gece yarısını aşan aralıkları destekler. Kullanıcı tercihlerine göre en erken başlangıç, en geç bitiş, toplam süre, TRY giriş bütçesi, kategori, erişilebilirlik ve ulaşım profilini denetler. Eksik kanıt `unknown` döner. İlk durağa ulaşım süresi verilirse plan başlangıcına ve toplam süreye dâhil edilir. Tatil istisnaları ve giriş dışı masraflar bu sözleşmenin dışındadır.
- HeiGIT çağrıları en fazla iki deneme yapar. Zaman aşımı, bağlantı sorunu ve geçici 5xx yanıtları ikinci denemeye uygun olabilir. Kota ve kimlik doğrulama hataları hemen kullanıcıya dönülür. Anahtar, sağlayıcı yanıt gövdesi ve arama URL’si normal çalışma loglarına yazılmaz.

## Agent ve REST API

Yerel `.env` dosyasına JSON mode destekleyen OpenAI uyumlu bir model sağlayıcısının `LLM_API_KEY` değerini ekleyin. `LLM_BASE_URL` ve `LLM_MODEL` ile sağlayıcı ve model seçilebilir. Canlı mekân ve rota sorgularında ayrıca `ORS_API_KEY` kullanılır. [Chat Completions API](https://developers.openai.com/api/reference/resources/chat)

Depo kökünde `bash dev.sh` çalıştırın. Komut PostgreSQL’i açar ve `0002` migration’ı dâhil yeni migration’ları uygular. Ardından [yerel OpenAPI arayüzü](http://127.0.0.1:8000/docs) üzerinden uçları deneyin. Bir selam isteği yapılandırılmış bir model veya harici servis gerektirmez.

```sh
curl --fail http://127.0.0.1:8000/api/v1/health
curl --fail http://127.0.0.1:8000/api/v1/plans \
  -H 'Content-Type: application/json' \
  -d '{"message":"Selam!"}'
```

Model, isteğin türünü ve tercihlerini çıkarır. Agent, MCP keşfi sonrasında gerekli araçları seçer ve plan başına en fazla üç değerlendirme ile 50 MCP araç çağrısı yapar. Kısıt ihlalinde veya rota etabı oluşturulamadığında alternatif aday arar. Revizyonlar yeni plan kimliği alır. [REST sözleşmesi](../docs/api-spec.md)

`ruff check backend` kullanmak için sanal ortama `python -m pip install ruff` ile Ruff’u kurun.

`python -m unittest discover -s backend/tests -v` komutu dış ağ gerektirmeyen testleri çalıştırır. Kayıt ve revizyon entegrasyon testi için ayrı bir PostgreSQL test veritabanına migration’ları uygulayıp komutu `NLP_TEST_POSTGRES=1` ile çalıştırın.
