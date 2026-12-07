# İstanbul Mikro Gezi Planlayıcısı

İstanbul’da birkaç saatlik gezi planlamak isteyen ziyaretçiler ve şehir sakinleri için tasarlanan bir ders projesi. Kullanıcı gezi isteğini doğal dille yazar. MCP tabanlı agent, uygun durakları ve ulaşım seçeneklerini değerlendirerek izlenebilir bir gezi planı önerir.


## Temel özellikler

- Doğal dille gezi isteği ve isteğe bağlı tercih formu. İlgi alanı, bütçe, tarih ve saat, toplam süre, başlangıç noktası, ulaşım tercihi ve erişilebilirlik gereksinimleri belirtilebilir.
- Mekân arama, adresleri koordinata dönüştürme, durakları sıralama ve rota hesaplama. Plan, ziyaret sürelerini ve kaynağı doğrulanmış çalışma saatleri ile giriş ücretlerini hesaba katar.
- Planın süre, bütçe, açılış saati ve erişilebilirlik açısından kontrolü. Bir koşul karşılanmadığında agent alternatifleri değerlendirir ve çözülemeyen kısıtları kullanıcıya açıklar.
- Durak sırası, tahmini süre ve mesafe, rota haritası, kullanılan varsayımlar ve doğrulanamayan bilgilerin gösterimi.
- Planı, tekil mekân önerilerini ve öneri listelerini ayrı ayrı kaydetme, yeniden açma ve planı kullanıcı geri bildirimiyle revize etme. Favori kayıtları kullanılan tarayıcıda saklanır.
- MCP çağrılarının araç adı, durum, süre ve güvenle paylaşılabilir kısa sonuç özetiyle gösterimi. Modelin gizli akıl yürütmesi kaydedilmez.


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


## Yapılandırma ve test

| Değişken | Kullanımı |
| --- | --- |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_PORT` | Yerel veritabanı ve portu |
| `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` | OpenAI uyumlu LLM erişimi |
| `ORS_API_KEY` | HeiGIT geocoding ve rota erişimi |
| `FRONTEND_API_PROXY_TARGET` | İsteğe bağlı Vite API sunucusu adresi |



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
