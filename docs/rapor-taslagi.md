# Ders raporu taslağı

## Problem ve amaç

İstanbul’da kısa bir gezinin duraklarını, ulaşımını ve belirsiz mekân bilgilerini tek yerde değerlendirmek. Kullanıcının doğal dildeki isteğini yapılandırılmış ve doğrulanabilir bir gezi sonucuna dönüştürmek.

## Mimari ve teknoloji

React, TypeScript, Vite, Leaflet ve OSM. FastAPI, PostgreSQL, SQLAlchemy ve Alembic. Yapılandırılabilir gerçek LLM, resmî Python SDK ile FastMCP stdio ve HeiGIT Pelias/ORS. Dizinler `frontend/` arayüzü, `backend/app/` API ve agent’ı, `backend/alembic/` şema sürümlerini, `docs/` sözleşmeleri içerir. [Mimari](architecture.md) · [API](api-spec.md) · [Veri modeli](data-model.md)

## Araçlar ve senaryo sonuçları

`search_places` mekân arar, `geocode_location` adresi çözer, `get_place_details` kaynaklı bilgileri alır, `get_route` GeoJSON rota oluşturur, `validate_itinerary` koşulları doğrular, `find_alternatives` değiştirme adayı arar. [Beş senaryonun komutları ve beklenen sonuçları](demo.md)

Aşama 09 nihai doğrulamasında Python 3.13 ile 121 benzersiz backend testi çalıştırıldı: varsayılan koşuda 120 test geçti, izole PostgreSQL gerektiren kayıt/revizyon/liste snapshot testi ise `mikro_gezi_stage04_test` veritabanında (`0004 (head)`, yeni migration gerekmedi) ayrıca çalıştırılarak 1/1 geçti (toplam 121/121). Frontend production build ve TypeScript kontrolü (`tsc --noEmit`) başarılı; 18/18 Playwright tarayıcı testi geçti. Google Gemini `gemini-3.5-flash-lite`, gerçek FastMCP stdio sunucusu, HeiGIT Pelias/ORS/POI ve PostgreSQL ile 8 canlı Aşama 09 senaryosu (5 ve 7 kütüphane listelemesi, kütüphane rotası, tarih/kültür rotası, 6 MCP aracının tamamını ve 3 dinamik LLM kararını içeren sahil+kafe rotası, çalışma kafesi araması ve araçsız kapsam dışı sosyal tesis/hastane yanıtları) ile canlı tarayıcı kayıt/revizyon akışı doğrulandı. Kontrollü protokol testleri ile canlı sağlayıcı sonuçları [Aşama 09 kanıtında](validation/stage09-results.json) ve [teknik teslim denetiminde](technical-delivery-audit.md) ayrı raporlanmıştır.

## Sınırlılıklar

Eksik saat, ücret, priz/Wi-Fi ve erişilebilirlik verisi kesin sonuç vermez; bilinmeyen çalışma saatleri nedeniyle canlı planlar `partial` kalabilir. Gezi taslağının kalitesi ve hızı LLM yanıt süresine (`llm_timeout` olasılığı) ve Overpass/HeiGIT POI sağlayıcı kapsamına bağlıdır. Sosyal tesis, hastane, eczane ve benzinlik gibi turistik olmayan kategoriler kapsam dışıdır. Favori rotalar, tekil mekânlar ve kaydedilen öneri listeleri tarayıcıya bağlıdır (`localStorage`); cihazlar arası senkronizasyon yoktur. REST API yerel ders demosu içindir. Trafik ve süre değerleri tahmindir.

## Katkılar

Teslim sırasında ekip, gerçek katkıları isimleriyle birlikte kaydeder. Ayrı başlıklar olarak ürün ve mimari, MCP/agent, API/veri, arayüz ile test ve demo katkıları kullanılabilir.
