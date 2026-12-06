# Ders raporu taslağı

## Problem ve amaç

İstanbul’da kısa bir gezinin duraklarını, ulaşımını ve belirsiz mekân bilgilerini tek yerde değerlendirmek. Kullanıcının doğal dildeki isteğini yapılandırılmış ve doğrulanabilir bir gezi sonucuna dönüştürmek.

## Mimari ve teknoloji

React, TypeScript, Vite, Leaflet ve OSM. FastAPI, PostgreSQL, SQLAlchemy ve Alembic. Yapılandırılabilir gerçek LLM, resmî Python SDK ile FastMCP stdio ve HeiGIT Pelias/ORS. Dizinler `frontend/` arayüzü, `backend/app/` API ve agent’ı, `backend/alembic/` şema sürümlerini, `docs/` sözleşmeleri içerir. [Mimari](architecture.md) · [API](api-spec.md) · [Veri modeli](data-model.md)

## Araçlar ve senaryo sonuçları

`search_places` mekân arar, `geocode_location` adresi çözer, `get_place_details` kaynaklı bilgileri alır, `get_route` GeoJSON rota oluşturur, `validate_itinerary` koşulları doğrular, `find_alternatives` değiştirme adayı arar. [Beş senaryonun komutları ve beklenen sonuçları](demo.md)

Bu denetimde Python 3.12 ile 75 backend testi çalıştırıldı: 74 test geçti, izole ve migration uygulanmış PostgreSQL gerektiren kayıt/revizyon testi atlandı. Frontend production build ve TypeScript kontrolü başarılı; 7 Playwright tarayıcı testi geçti. Alembic zincirinin `0004` başlığında olduğu ve offline SQL'in `agent_trace` JSONB sütununu eklediği doğrulandı; gerçek PostgreSQL'e migration uygulanmadı. MCP stdio testleri gerçek MCP protokolünü, fakat fixture sağlayıcı yanıtlarını kullanır; Gemini/HeiGIT canlı smoke testi çalıştırılmadı. Bu nedenle mock sonuçları canlı entegrasyon doğrulaması olarak sunulmamalıdır. Selam isteği araç çağırmadan yanıtlanır.

## Sınırlılıklar

Eksik saat, ücret ve erişilebilirlik verisi kesin sonuç vermez. Gezi taslağının kalitesi LLM çıktısı ve sağlayıcı kapsamına bağlıdır. Favoriler tarayıcıya bağlıdır. REST API yerel ders demosu içindir. Trafik ve süre değerleri tahmindir.

## Katkılar

Teslim sırasında ekip, gerçek katkıları isimleriyle birlikte kaydeder. Ayrı başlıklar olarak ürün ve mimari, MCP/agent, API/veri, arayüz ile test ve demo katkıları kullanılabilir.
