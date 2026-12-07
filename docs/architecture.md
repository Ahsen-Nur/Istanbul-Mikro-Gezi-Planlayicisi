# Mimari

## Araç seçimi ve veri güveni

Gemini niyeti çıkarır ve keşif aşamasında izinli MCP araçlarını ara sonuçlara göre seçer. Planner, resmî Python MCP istemcisiyle `initialize`, `tools/list` ve `tools/call` işlemlerini yürütür; modelin kararlarını doğrular. Modelin native MCP function calling kullanması gerekmez. Ayrıntılı karar sözleşmesi ve servis yedekleme davranışı [entegrasyon notlarında](integration-validation.md) açıklanır.

Saat, ücret ve erişilebilirlik gözlemleri ancak kaynak ve doğrulama zamanı varsa `known` olur. Eski kayıtlar `stale`, eksik kayıtlar `unknown`, kategoriye dayalı ziyaret süresi `estimated` olarak taşınır. Eksik kanıt planın `partial` kalmasına neden olabilir.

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

LLM önce isteğin türünü, tercihleri ve arama sorgularını çıkarır. Planner MCP SDK ile altı aracın adını, açıklamasını ve parametre şemasını keşfeder; keşfedilen araç tanımlarını, izinli araç listesini, kullanıcı isteğini, plan state'ini ve önceki araç sonuçlarını araç seçimi çağrısında Gemini'ye verir. Arama aşamasında Gemini `search_places`, `find_alternatives` veya `done` kararı üretir. Karar ve argümanlar Pydantic ile doğrulanır; yalnızca keşfedilmiş ve o aşamada izinli araç MCP Client üzerinden çağrılır. LLM seçimi başarısız/geçersiz olursa kalan keşif adımları sınırlı deterministik Planner politikasına devredilir. `done`, zorunlu ayrıntı, rota ve `validate_itinerary` aşamalarını atlayamaz. Bu seçim mekân keşfiyle sınırlıdır; geocoding ile detay/rota/doğrulama çağrıları gerekli girdiler oluşunca Planner tarafından yürütülür. Gemini native MCP function calling kullanılmaz. Agent en fazla üç LLM araç kararı, 16 keşif aracı adımı, 50 toplam MCP çağrısı ve 90 saniyelik planlama süresiyle sınırlıdır. Rota/doğrulama yeniden planlaması en fazla üç tur sürer.

`max_total_minutes` varsa aday eklemeden önce ziyaret süresi tahminleri ve ORS çok-duraklı rota süresi birlikte hesaplanır; bütçeyi aşan veya rotası hesaplanamayan aday eklenmez. Doğrulama sonrası seçilen alternatifler de aynı bütçe kontrolünden geçer. Son doğrulama bu tahmini yeniden kontrol eder; kısıt başarısızsa plan `failed` kalır, hedefin altında kalan ama doğrulanabilir taslak `partial` olur. Planner mekân ayrıntısı çağrısında aynı Pelias adayını aktarır; kimlik eşleşmezse bu çağrıda metinle yeniden arama yapılmaz. AgentRun izi sınırlı ve redakte edilmiş karar, arama sayısı, durak seçimi ve bütçe eleme bilgilerini `/api/v1/agent-runs/{run_id}/trace` üzerinden sunar; ham prompt, LLM yanıtı ve araç argümanları trace alanında saklanmaz.

PostgreSQL planı, durak sırasını, revizyon ilişkisini ve çalışmayı kaydeder. Araç kayıtlarında ad, durum, süre ve güvenli özet bulunur. Anahtarlar backend yapılandırmasında okunur. Favori listesi tarayıcıda plan kimlikleriyle saklanır, seçilen kayıt REST API’den alınır.

Doğrulanmamış mekân bilgisi ile planlama tahmini ayrı kavramlardır. Saat veya ücret bilinmiyorsa arayüz bunu açıkça gösterir. Bir rota etabı eksikse toplam süre verilmez. Harici servis zaman aşımı, kota ve erişim hataları sınıflandırılır. Yeniden deneme sınırlıdır.

- **Stdio MCP.** Ayrı bir ağ servisi kurmadan gerçek protokol keşfi ve çağrısı yapılır. Yeni planlama oturumları istemci süreci açar.
- **Plan sürümleri.** Revizyon yeni bir UUID alır. Önceki planın görünümü ve araç kayıtları korunur.
- **Yerel çalışma.** Vite `/api` trafiğini FastAPI’ye yönlendirir. Kimlik doğrulama olmadığı için bu yapı yerel demo içindir.

[API sözleşmesi](api-spec.md) · [Veri modeli](data-model.md) · [Doğrulama senaryoları](demo.md)


## Aşama 09: listeleme döngüsü ve kayıt türleri

Tek araçla yeterli olan listeleme ilk `search_places` sonucu ile biter. Yetersiz sonuçta keşfedilen `find_alternatives` şeması, güvenli `a0` sorgu kimliği, bulunan/hedef sayıları ve önceki araç gözlemleri Gemini'ye sunulur. Planner bölgeyi, kategoriyi, hariç tutulan kaynak kimliklerini ve kalan sayıyı güvenilir state'den tamamlar. Erken `done` ve izin dışı argümanlar reddedilir; LLM hatasında mevcut sınırlı fallback devam eder. Tek listede en fazla 20 aday, en fazla 4 keşif çağrısı ve 3 LLM kararı vardır; dıştaki 90 saniye, 50 MCP çağrısı ve 16 agent adımı sınırları korunur. Yeni benzersiz aday gelmeyince döngü biter. Her gerçek MCP çağrısı ve kabul/red kararı trace'e kaydedilir.

Kategori sözlüğü bölge adlarından ayrılır: Bahçelievler'deki “bahçe” park isteği değildir. Açık kategori odağı Planner filtrelerinde ve rota doğrulamasında korunur. Kültürel geniş temalar farklı kültürel türleri değerlendirmeye devam eder. Desteklenmeyen sosyal tesis/sağlık/akaryakıt talepleri turistik kategoriye dönüştürülmez.

Kalıcılık yapısı değişmedi: `Plan.result` JSON snapshot liste hedefini, filtreleri ve adayları içerir; AgentRun/ToolCall izleri aynı tablolardadır. Tarayıcıdaki eski `istanbul-mikro-gezi:favorites` anahtarı korunur. Tekil mekânlar `istanbul-mikro-gezi:places`, listeler `istanbul-mikro-gezi:lists` anahtarında ayrı saklanır. Kaydetme başarısızsa in-memory başarı gösterilmez. Yeni tablo, migration, framework veya harici servis eklenmedi.
