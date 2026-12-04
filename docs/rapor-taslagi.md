# Ders raporu taslağı

## Problem ve amaç

İstanbul’da kısa bir gezinin duraklarını, ulaşımını ve belirsiz mekân bilgilerini tek yerde değerlendirmek. Kullanıcının doğal dildeki isteğini yapılandırılmış ve doğrulanabilir bir gezi sonucuna dönüştürmek.

## Mimari ve teknoloji

React, TypeScript, Vite, Leaflet ve OSM. FastAPI, PostgreSQL, SQLAlchemy ve Alembic. Yapılandırılabilir gerçek LLM, resmî Python SDK ile FastMCP stdio ve HeiGIT Pelias/ORS. Dizinler `frontend/` arayüzü, `backend/app/` API ve agent’ı, `backend/alembic/` şema sürümlerini, `docs/` sözleşmeleri içerir. [Mimari](architecture.md) · [API](api-spec.md) · [Veri modeli](data-model.md)

## Araçlar ve senaryo sonuçları

`search_places` mekân arar, `geocode_location` adresi çözer, `get_place_details` kaynaklı bilgileri alır, `get_route` GeoJSON rota oluşturur, `validate_itinerary` koşulları doğrular, `find_alternatives` değiştirme adayı arar. [Beş senaryonun komutları ve beklenen sonuçları](demo.md)

Teslim doğrulamasında 27 backend ve 4 tarayıcı testi geçti. PostgreSQL migration’ları boş şemaya uygulanıp geri alındı ve yeniden uygulandı. Canlı Gemini ve HeiGIT ile tek araçlı aramada 5 aday geldi. İki duraklı gezi 6 başarılı araç çağrısından sonra taslak olarak döndü. Selam isteği araç çağırmadan yanıtlandı. Başarısız rota, kategori uyuşmazlığı ve kota testleri kontrollü servis yanıtlarıyla tekrarlandı.

## Sınırlılıklar

Eksik saat, ücret ve erişilebilirlik verisi kesin sonuç vermez. Gezi taslağının kalitesi LLM çıktısı ve sağlayıcı kapsamına bağlıdır. Favoriler tarayıcıya bağlıdır. REST API yerel ders demosu içindir. Trafik ve süre değerleri tahmindir.

## Katkılar

Teslim sırasında ekip, gerçek katkıları isimleriyle birlikte kaydeder. Ayrı başlıklar olarak ürün ve mimari, MCP/agent, API/veri, arayüz ile test ve demo katkıları kullanılabilir.
