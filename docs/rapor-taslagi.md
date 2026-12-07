# Ders raporu taslağı

## Problem ve amaç

İstanbul’da kısa bir gezinin duraklarını, ulaşımını ve belirsiz mekân bilgilerini tek yerde değerlendirmek. Kullanıcının doğal dildeki isteğini yapılandırılmış ve doğrulanabilir bir gezi sonucuna dönüştürmek.

## Mimari ve teknoloji

React, TypeScript, Vite, Leaflet ve OSM. FastAPI, PostgreSQL, SQLAlchemy ve Alembic. Yapılandırılabilir gerçek LLM, resmî Python SDK ile FastMCP stdio ve HeiGIT Pelias/ORS. Dizinler `frontend/` arayüzü, `backend/app/` API ve agent’ı, `backend/alembic/` şema sürümlerini, `docs/` sözleşmeleri içerir. [Mimari](architecture.md) · [API](api-spec.md) · [Veri modeli](data-model.md)

## Araçlar ve senaryo sonuçları

`search_places` mekân arar, `geocode_location` adresi çözer, `get_place_details` kaynaklı bilgileri alır, `get_route` GeoJSON rota oluşturur, `validate_itinerary` koşulları doğrular, `find_alternatives` değiştirme adayı arar. [Beş senaryonun komutları ve beklenen sonuçları](demo.md)

Nihai doğrulamada Python 3.13 ile 108 benzersiz backend testi çalıştırıldı: varsayılan koşuda 107 test geçti, izole PostgreSQL gerektiren kayıt/revizyon testi ise `mikro_gezi_stage04_test` veritabanında (`0004 (head)`) ayrıca çalıştırılarak 1/1 geçti (toplam 108/108). Frontend production build ve TypeScript kontrolü (`tsc --noEmit`) başarılı; 10 Playwright tarayıcı testi geçti. Google Gemini `gemini-3.5-flash-lite`, gerçek FastMCP stdio sunucusu, HeiGIT Pelias/ORS/POI ve PostgreSQL ile 8 canlı fonksiyonel senaryo ve 6 adımlı canlı tarayıcı akışı doğrulandı; kontrollü protokol testleri ile canlı sağlayıcı sonuçları [teknik teslim denetiminde](technical-delivery-audit.md) ayrı raporlanmıştır. Selam ve kapsam dışı şehir istekleri araç çağırmadan yanıtlanır.

## Sınırlılıklar

Eksik saat, ücret ve erişilebilirlik verisi kesin sonuç vermez. Gezi taslağının kalitesi LLM çıktısı ve sağlayıcı kapsamına bağlıdır. Favoriler tarayıcıya bağlıdır. REST API yerel ders demosu içindir. Trafik ve süre değerleri tahmindir.

## Katkılar

Teslim sırasında ekip, gerçek katkıları isimleriyle birlikte kaydeder. Ayrı başlıklar olarak ürün ve mimari, MCP/agent, API/veri, arayüz ile test ve demo katkıları kullanılabilir.
