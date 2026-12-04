# Mimari

```mermaid
flowchart LR
    U[React ve Leaflet] -->|REST JSON| API[FastAPI]
    API --> P[Planlama döngüsü]
    API --> DB[(PostgreSQL)]
    P -->|İstek türü ve tercihler| LLM[OpenAI uyumlu LLM]
    P -->|initialize · tools/list · tools/call| MCP[FastMCP stdio]
    MCP -->|Konum ve rota| GEO[HeiGIT Pelias ve ORS]
    MCP -->|Doğrulanmış mekân ayrıntıları| DB
    U -->|Görünür harita karoları| OSM[OpenStreetMap]
```

LLM isteğin türünü, isteğe bağlı tercihleri ve arama terimlerini çıkarır. Agent araçları SDK üzerinden keşfeder, sonuçları tipli şemalarla doğrular, gerekirse rota ve alternatif ister. Araçsız mesajlar MCP süreci olmadan yanıtlanır. Plan en fazla üç değerlendirme ve 25 araç çağrısı yapar. Kısıt tatmin edilmezse veya gerekli bir rota etabı alınamazsa alternatif aranır ve yeni taslak tekrar doğrulanır.

PostgreSQL planı, durak sırasını, revizyon ilişkisini ve çalışmayı kaydeder. Araç kayıtlarında ad, durum, süre ve güvenli özet bulunur. Anahtarlar backend yapılandırmasında okunur. Favori listesi tarayıcıda plan kimlikleriyle saklanır, seçilen kayıt REST API’den alınır.

Doğrulanmamış mekân bilgisi ile planlama tahmini ayrı kavramlardır. Saat veya ücret bilinmiyorsa arayüz bunu açıkça gösterir. Bir rota etabı eksikse toplam süre verilmez. Harici servis zaman aşımı, kota ve erişim hataları sınıflandırılır. Yeniden deneme sınırlıdır.

- **Stdio MCP.** Ayrı bir ağ servisi kurmadan gerçek protokol keşfi ve çağrısı yapılır. Yeni planlama oturumları istemci süreci açar.
- **Plan sürümleri.** Revizyon yeni bir UUID alır. Önceki planın görünümü ve araç kayıtları korunur.
- **Yerel çalışma.** Vite `/api` trafiğini FastAPI’ye yönlendirir. Kimlik doğrulama olmadığı için bu yapı yerel demo içindir.

[API sözleşmesi](api-spec.md) · [Veri modeli](data-model.md) · [Doğrulama senaryoları](demo.md)
