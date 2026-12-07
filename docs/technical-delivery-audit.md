# Teknik teslim denetimi — Aşama 11 güncellemesi

**Aşama 11 güncel doğrulama:** [Güncel kanıt](validation/stage11-results.json): **123/123 benzersiz backend testi** (izole PostgreSQL dahil), **19/19 Playwright** (toplam **142/142** benzersiz otomatik test), TypeScript ve production build başarılı. HeiGIT POI kısmi etiketlerinin tam OSM/Nominatim `extratags` sorgusuyla zenginleştirilmesi, Pelias `addendum.osm` desteği, genişletilmiş `opening_hours` ayrıştırıcısı (`off/closed`, kural ezme, virgüllü gün blokları, tek haneli saatler), `fee=yes` / `socket:*` / `wifi` / `wheelchair=limited` çıkarımı ve rota+liste kartlarında kaynaklı saat/ücret/erişim gösterimi doğrulandı. Altı MCP aracı ve akademik mimari korundu.

**Önceki Aşama 09 doğrulaması:** [Aşama 09 kanıtı](validation/stage09-results.json): 121/121 benzersiz backend testi (izole PostgreSQL dahil), 18/18 Playwright, TypeScript ve production build başarılı. Listeleme hedefi/dinamik alternatif döngüsü, kategori kapsamı, mekân favorileri ve liste snapshot kayıtları eklendi. Altı MCP aracı ve aşağıdaki akademik teknik gereksinimler korunur. Önceki test sayıları tarihseldir.

**Önceki Aşama 08 doğrulaması (7 Aralık 2026):** [Aşama 08 kanıtı](validation/stage08-results.json) bu sürümün güncel teknik sonuçlarını içerir: **113/113 benzersiz backend testi** (112 varsayılan + 1 ayrı gerçek PostgreSQL), **15/15 Playwright**, TypeScript ve production build başarılı. Altı yeni canlı senaryo; kütüphane keşfi, geniş/katı kültürel kategori ayrımı ve bağlama duyarlı kart/favori regresyonları doğrulandı. MCP protokolü, altı araç, dinamik keşif/karar, state, agent loop, sonlanma ve hata sınırları korundu. Ayrıntılar [entegrasyon kaydındadır](integration-validation.md#aşama-08-devralma-ve-son-regresyonlar).

Aşağıdaki S1–S8 ve 108/10 sayıları önceki teslimin **tarihsel kanıtıdır**; güncel 113/15 toplamına eklenmez. Aşama 08 canlı planları bilinmeyen saatler nedeniyle `partial` kaldı; hazır plan koşulları kontrollü regresyon testlerinde doğrulanmaya devam eder. Kullanıcı rapor ve sunumun hazır olduğunu bildirdi; bu belgeler yeniden oluşturulmadı. İçlerindeki test sayıları 113/15 olarak güncellenmelidir.

Tarihsel denetim tarihi: 7 Aralık 2026. Temel gereksinim: `NLP_Project_TR.pdf`, beş sayfanın tamamı. Branch `codex/final-integration`; taban commit `ca002ed566405ed9b6e8e7feab8b363069b4cf53`. Nihai canlı LLM modeli: **`gemini-3.5-flash-lite`**. Bu belge teknik denetim kaydıdır; beş sayfalık akademik rapor veya sunum değildir.

## Akademik kabul matrisi

Kanıt kimlikleri: S1–S8 `gemini-3.5-flash-lite` ile doğrulanan [nihai canlı teslim kanıtındaki](validation/final-delivery-results.json) senaryolardır; C1–C10 ise önceki [Aşama 04 kaydıdır](validation/stage04-results.json). B = nihai tek koşuda çalışan 108 benzersiz backend testi (107 varsayılan + 1 izole PostgreSQL), P = izole PostgreSQL testi (`1/1`), F = 10 Playwright tarayıcı testi (`10/10`), M = gerçek MCP stdio keşif/hata denetimi.

| Gereksinim | Karşılanma durumu | İlgili kaynak kod | Test kanıtı | Kalan eksiklik / sınır |
| --- | --- | --- | --- | --- |
| LLM Integration ve doğal dilde niyet | Karşılanıyor | `backend/app/planning_llm.py`: `ChatInterpreter.interpret`, `_complete_json`, `_normalize_llm_intent_payload` | S2–S8, gerçek `gemini-3.5-flash-lite`; B `test_model_interpretation_uses_configured_endpoint`, `test_llm_connection.py` | Canlı sağlayıcı erişimine bağlı |
| Öğrencilerin geliştirdiği MCP Server | Karşılanıyor | `backend/app/mcp_server.py`: `create_server`, FastMCP stdio giriş noktası | B/S `test_all_six_tools_via_stdio`; C9 keşif | Yerel stdio, uzak sunucu gerekmez |
| En az üç farklı işlevsel MCP Tool | Karşılanıyor: altı araç | `mcp_server.py`: `search_places`, `geocode_location`, `get_place_details`, `get_route`, `validate_itinerary`, `find_alternatives` | Altısının B/S protokol testi; C3/C4/C7/C10 çok araçlı gerçek servis akışı | Her istekte hepsinin çağrılması gerekmez |
| MCP Client ve gerçek MCP protokolü | Karşılanıyor | `backend/app/mcp_client.py`: `mcp_session`; `planner.py`: `_tools`, `Tools.call` | `initialize`, `list_tools`, `call_tool`; ayrı sunucu süreci, B/S ve C9/C10 | Model native function calling kullanmaz; çağrıyı resmî MCP Client yapar |
| Tool Discovery | Karşılanıyor | `planner.py`: `_tools` şemaları keşfeder; `planning_llm.py`: `select_tool` keşfedilen tanımları alır | B `test_tool_selection_sends_discovered_schemas_and_current_state`; C9 altı araç listesi | İzinli eylemler keşfedilmiş araçların alt kümesidir |
| Dynamic Tool Selection | Karşılanıyor | `planning_llm.py`: `select_tool`; `planning_contracts.py`: karar/argüman şemaları; `planner.py`: izinli araç ve `query_id` çözümleme | S3 (2 karar), S4 (3 karar, 6 MCP aracının tamamı), S5 (2 karar), S7 (3 karar); B `test_llm_selector_uses_search_result_to_choose_next_mcp_tool` | LLM keşfi seçer; geocoding/ayrıntı/rota/doğrulama gerekli aşamalarda Planner tarafından yürütülür |
| Ara sonuçları değerlendirme ve yeni karar | Karşılanıyor | `planner.py`: observations, aday havuzları, `reuse_sufficient_pool`, `budget_rejections` | S4: sahil araması (1 aday) → kafe araması (7 aday) → `find_alternatives` (5 aday); S7: süre aşımı sonrası alternatif ve yeni kategori kararları | Sonraki canlı çalışmada aynı sorgu sırası garanti edilmez |
| Planning | Karşılanıyor | `planner.py`: `_plan`, seçim, zaman çizelgesi, rota ve yeniden planlama; `travel/validation.py`: `validate` | S3: Sultanahmet 3/3 tarihî yapı, 99 dk ≤ 180 dk; S4: Kadıköy 3/3 sahil+kafe, 115 dk ≤ 120 dk; S7: 10 dk bütçede `failed` | Ziyaret ve seyahat süreleri tahmindir |
| State Management | Karşılanıyor | `planner.py`: `PlanningState`; `plan_repository.py`; `models.py`; `0004_agent_run_trace` migration | P `test_saved_plan_and_immutable_revision_with_safe_tool_calls`: kayıt, değişmez önceki revizyon, araçlar ve trace | Kalıcı veriler yerel PostgreSQL'dedir; çok kullanıcılı kimlik ayrımı yok |
| Agent Loop | Karşılanıyor | `planner.py`: keşif döngüsü ve yeniden doğrulama turları | C7/C10; B dinamik seçim ve rota hatası sonrası yeniden planlama | Hibrit LLM + sınırlı Planner fallback; sabit bir araç zincirinden ibaret değil |
| Termination ve hedefin tamamlanması | Karşılanıyor | `planner.py`: hedef/done/adım/çağrı/zaman sınırları ve sonuç durumu; `plan_repository.py`: `goal_met` | B `test_agent_tool_step_limit_stops_discovery_safely`, `test_llm_done_still_runs_mandatory_itinerary_validation`; S ready/partial/failed; C8 | 3 LLM kararı, 16 keşif adımı, 50 MCP çağrısı, 90 sn, 3 doğrulama turu |
| Error Handling | Karşılanıyor | `travel/heigit.py`: ProviderError; `travel/discovery.py`: timeout/yedek; `planner.py`: Tools.call; `main.py`: güvenli hata yanıtları | C9: HTTP422/MCP isError; B kota/TLS/timeout/bozuk veri, güvenli fallback ve redaksiyon testleri | Overpass/HeiGIT kesintisi veya kota tamamen ortadan kaldırılamaz |
| Anlaşılır Final Response ve görünür araç sonuçları | Karşılanıyor | `planning_contracts.py`: PlanResult; `frontend/src/PlanDetails.tsx`: duraklar, uyarılar, ToolActivity | F karar özeti/bilinmeyen özellikler; C3/C4/C10 sonuç+trace; Aşama 04 gerçek tarayıcı 3/3 park gösterimi | Bilinmeyen bilgiler açıkça belirtilir; hazır olmayan taslak ready değildir |
| En az üç senaryo ve beş test türü | Karşılanıyor | `backend/tests/`, `frontend/tests/planner.spec.ts` | S1/S8 araçsız; S2 tek araç; S3/S4/S5 çok araç; S3/S4/S5/S7 ara sonuç kararı; S7/M başarısız hedef ve geçersiz MCP çağrısı | Mock, kontrollü MCP, PostgreSQL ve canlı kanıtlar ayrı |
| Kaynak kod, bağımlılıklar, README ve sır koruması | Karşılanıyor | `backend/pyproject.toml`, `frontend/package.json`, `frontend/package-lock.json`, README'ler, `.gitignore` | Çalışma ağacı ve erişilebilir yerel geçmiş taraması; mevcut build/test kanıtları | Başka bilgisayarda temiz kurulum fiilen denenmedi; Aşama 08 yayını kullanıcı tarafından yetkilendirildi |

PDF §1–3 ve §10'daki doğal dil, gözlem/karar döngüsü ve protokol koşulları yukarıdaki maddelerle karşılanır. §5 örnek konular ve §6 örnek teknolojiler zorunlu bir teknoloji seçimi getirmez. Model eğitimi, fine-tuning, multi-agent, uzak sunucu, OAuth, MCP Resources/Prompts ve grafik arayüz zorunlu değildir; eklenmedi.

PDF §8.1 rapor (en fazla 5 sayfa), §8.3 sunum (en fazla 3 slayt), toplam 5 dakikalık canlı sunum ve grup katkılarının açıklanması ayrıca teslim yükümlülüğüdür. Bu aşamada hazırlanmadı/gerçekleştiği doğrulanmadı. Grup büyüklüğü ve bireysel katkıların yeterliliği koddan kesin doğrulanamaz. Teknik uygunluk bütün akademik teslimin veya notun garantisi değildir.

## Sonuç durumlarının anlamı

- `ready`: MCP doğrulaması passed, gerekli rota etapları tam, hedef durak sayısı tamam. Etkin kullanıcı kısıtları değerlendirilmiş olmalıdır.
- `partial`: kullanılabilir taslak var; eksik durak, bilinmeyen saat/istenen özellik veya eksik rota nedeniyle tam doğrulama yok.
- `failed`: uygun aday yok veya sert kısıtlar sağlanamıyor. HTTP200 bir hedef başarısı değildir.
- `AgentRun.status=succeeded`, partial sonuçta da görülebilir. `trace.plan_status` ve `trace.goal_met` ayrıca değerlendirilir. Listelemede `goal_met=null` olur.

Ücret bilinmiyorsa toplam ücret `null` kalır. Ücret bütçesi istenmişse eksik ücret `budget_unknown` üretir; ücret kısıtı istenmemişse yalnızca bilinmeyen ücret her zaman ready'yi engellemez. Erişilebilirlik, talep edildiğinde kısıttır. Wi-Fi/priz/laptop uygunluğu kaynak yoksa unknown kalır; bu özellikler için garantili filtre sunulduğu iddia edilmez. Ready, sorulmamış bütün mekân özelliklerinin doğrulandığı anlamına gelmez. Ziyaret süreleri ready planda da estimated olabilir.

### Deterministik ready kanıtı

Mevcut `test_complete_plan_passes_validation` testine ek olarak `test_complete_plan_with_source_backed_constraints_is_ready` eklendi. Test LLM ve HTTP sağlayıcı yanıtlarını kontrol eder; gerçek FastMCP stdio kullanır. Özel sentetik 401–403 kimlikleriyle üç park; 08:00–20:00 kaynaklı saatler, fee=no, wheelchair=yes ve kaynaklı Wi-Fi/priz/laptop etiketleri vardır. Üretim verisine veya kataloğa yazılmaz. Testte doğal dil anlama değil, hazır plan koşulları doğrulanır.

150 dakika, 0 TRY giriş bütçesi, 10:00–13:00 pencere, üç durak, park ve erişilebilirlik tercihlerinde: `ready`, validation=passed, findings=[], 3/3 durak, 128 dakika, 0 TRY ve tam iki rota etabı doğrulandı. Alanların known durumu, kaynağı ve zamanı; ziyaretlerin estimated kalması ve MCP çağrı başarıları assert edilir. Bu sonuç **canlı Gemini/gerçek mekân doğrulaması değildir**.

Nihai sürümde tüm backend test paketi tek koşuda yeniden çalıştırıldı: **108 benzersiz testten 107'si geçti, 1'i (izole PostgreSQL testi) varsayılan koşuda atlandı; bu test izole `mikro_gezi_stage04_test` veritabanında ayrıca çalıştırılarak 1/1 geçti (toplam 108/108).** Frontend Playwright testleri **10/10** geçti; `tsc --noEmit` ve Vite production build sıfır hatayla tamamlandı.

## Nihai canlı fonksiyonel doğrulama (`gemini-3.5-flash-lite`)

Tüm canlı sonuçlar ve kabul edilen dinamik karar izleri [final-delivery-results.json](validation/final-delivery-results.json) içinde kayıtlıdır. Kısaltmalar: G `geocode_location`, S `search_places`, A `find_alternatives`, D `get_place_details`, R `get_route`, V `validate_itinerary`.

| Test | Kullanıcı isteği | MCP araçları / toplam | Sonuç ve işlevsel değerlendirme | Süre |
| --- | --- | --- | --- | --- |
| S1 | `Selam!` | Yok / 0 | `answer`; araçsız selam yanıtı | 0,01 sn |
| S2 | `Fatih ilçesindeki kafeleri listele.` | S1 / 1 | `locations`; Fatih'te 5 gerçek kafe; rota zorlanmadı, doğrulanamayan özellikler belirtildi | 13,01 sn |
| S3 | `Sultanahmet'te yürüyerek gezebileceğim, tarihi yapılardan oluşan 3 duraklı ve 3 saatlik bir gezi planla.` | G1 S1 A1 D3 R4 V1 / 11 | `partial`; 3/3 tarihî yapı (Magnaura Sarayı, Cankurtaran Mescidi, Bizans Lahdi), ≤1500 m sınır kutusu, 99 dk ≤ 180 dk, 2 kabul edilmiş karar; `hours_unknown` | 12,83 sn |
| S4 | `Kadıköy'de iki saatlik, üç duraklı sahil ve kafe gezisi planla.` | G1 S2 A1 D3 R4 V1 / 12 | `partial`; 3/3 karma kategori (Caddebostan Plajı, Beltur Caddebostan Sahil Kafe, Les Calins Compagnie des Cafe), 115 dk ≤ 120 dk, **6 MCP aracının tamamı**, 3 kabul edilmiş karar; `hours_unknown` | 21,12 sn |
| S5 | `Kartal'da beş duraklı bir gezi planla.` | G1 S1 A1 D5 R4 V1 / 13 | `partial`; Kartal'da 5/5 park durağı, 195 dk, 4 rota etabı, 2 kabul edilmiş karar; `hours_unknown` | 6,47 sn |
| S6 | `5-6 saat kadar çalışabileceğim, prize erişimi kolay olan, ulaşımı Marmaray üzerinde Anadolu Yakası kafeleri?` | Yok / 0 | `clarification`; çalışma süresi gezi bütçesi sayılmadı; Marmaray istasyonu/ilçe soruldu, hat/priz/çalışma uygunluğunun doğrulanmadığı belirtildi | 0,84 sn |
| S7 | `Kadıköy'de 10 dakikada üç duraklı gezi planla.` | G1 S9 A6 / 16 | `failed`; 3 kabul edilmiş karar ve 80 süre bütçesi elemesi sonrası 0/3 durak; süreye sığmayan plan başarılı gösterilmedi | 15,02 sn |
| S8 | `Ankara'da üç duraklı gezi planla.` | Yok / 0 | `answer`; İstanbul dışı kapsam araç çağrılmadan açıklandı | 3,16 sn |
| M1 | Gerçek MCP boş koordinatlı `get_route` ve boş REST isteği | Başarısız R1 / 1 | MCP keşfinde 6 araç; geçersiz `get_route` için `isError=true`; boş REST isteğinde HTTP 422 | <0,6 sn |

S4 dinamik karar kanıtı (`run_id`: `2bd9ab06-ba7d-4354-bb7b-021c8efc2f5a`, `selector_status=active`):
1. `accepted` · `search_places` (`"Kadıköy sahili için mekân araması yapılıyor."`) → 1 sahil adayı (`Caddebostan Plajı`).
2. `accepted` · `search_places` (`"Kadıköy'de kafe durakları için arama yapılıyor."`) → 7 kafe adayı.
3. `accepted` · `find_alternatives` (`"Yeterli kafe havuzunu değerlendirmek için alternatifler aranıyor."`) → yeni arama yerine mevcut havuzdan 5 alternatif değerlendirilerek 3/3 sahil+kafe planı tamamlandı.

Canlı tarayıcı doğrulaması (`http://127.0.0.1:5173/`): varsayılan form tercihi, S3 harita/rota geometrisi ve `Planlama araçları` karar izi, favoriye ekleme, doğal dilde revizyon, S7 başarısız isteğin önceki Sultanahmet duraklarıyla karışmaması ve favoriden geri yükleme sıfır konsol/HTTP hatasıyla doğrulandı.

## Önceki Aşama 04 korunan test sonuçları (`gemini-3.1-flash-lite`)

Bütün girdiler ve kısa karar izleri [stage04-results.json](validation/stage04-results.json) dosyasında bulunur. Kısaltmalar: G geocode_location, S search_places, A find_alternatives, D get_place_details, R get_route, V validate_itinerary.

| Test | Kullanıcı isteği (kısa) | MCP araçları / toplam | Sonuç ve kısa açıklama | İşlem süresi |
| --- | --- | --- | --- | --- |
| C1 | Selam! | Yok / 0 | answer; araçsız yanıt | 0,02 sn |
| C2 | Fatih kafelerini listele | S1 / 1 | locations; 5 gerçek kafe, rota zorlanmadı | 13,54 sn |
| C3 | Kadıköy, iki saat, üç durak, sahil+kafe | G1 S4 D3 R4 V1 / 13 | partial; 3/3, 102 dk, hours_unknown | 19,91 sn |
| C4 | Kartal, beş durak | G1 S7 D5 R4 V1 / 18 | partial; 5/5, 218 dk; süre sınırı istenmedi; hours_unknown | 18,06 sn |
| C5 | Fatih sur içi, bilgisayar ve prizli kafe | S1 / 1 | locations; 5 kafe; istenen özellikler ve alt bölge kesin doğrulanmadı | 2,62 sn |
| C6 | Ankara, üç durak | Yok / 0 | clarification; İstanbul kapsamı açıklandı | 1,09 sn |
| C7 | Beşiktaş kültür gezisi, üç durak | G1 S3 A1 D3 R2 V1 / 11 | partial; 3/3, 135 dk; boş aramalar sonrası galeri; hours_unknown | 6,63 sn |
| C8 | Kadıköy, 10 dakika, üç durak, park+kafe | G1 S2 / 3 | failed; 16 aday bütçe elemesine takıldı; model done seçti | 16,19 sn |
| C9 | Boş REST isteği; boş rota koordinatları | Başarısız R1 / 1 | HTTP422; gerçek MCP isError=true; keşifte 6 araç | REST 0,003 sn; MCP oturum+keşif+hata 0,55 sn |
| C10 | Kartal üç park; aday havuzunu değerlendir | G1 S2 A1 D3 R2 V1 / 10 | partial; 3/3, 117 dk; üç kabul edilmiş dinamik karar; hours_unknown | 16,38 sn |

C3/C4/C7/C10 partial sonucunun doğrudan doğrulama nedeni `hours_unknown`dur. Bilinmeyen ücret/erişilebilirlik/Wi-Fi/priz alanları da korunmuştur; eksik bilgi ücretin sıfır olduğu anlamına gelmez. C3'te ayrıca bir durak için yumuşak kategori tercihi notu vardır; failed değildir. C8, mevcut 30 dakikalık ziyaret varsayımıyla 10 dakikaya sığmaz; her ziyaretin gerçek asgari süresinin 30 dakika olduğu iddia edilmez.

C10 dinamik karar kanıtı, run `8ef47d42-b456-46a8-874d-b59320801926`: `search_places` 0 aday → Gemini farklı izinli sorgu seçer, 9 aday → Gemini `find_alternatives` seçer, 8 aday. Üç karar accepted; üç farklı park seçilir. İkinci arama araç olarak başarılı fakat ilk arama boş sonuçtur; sağlayıcı hatası ile karıştırılmamalıdır. Aynı park havuzunun seçili kimlikler çıkarılarak kullanılması yeni benzersiz duraklar sağlar.

Aşama 04 otomatik sonuçlar: backend 90 test (89 geçti, 1 atlandı); izole PostgreSQL testi ayrıca 1/1 geçti, migration0004/head ve şema farkı yok; Chromium frontend 8/8; TypeScript ve production build başarılı. Bunlar gerçek dış sağlayıcı başarıları olarak sunulmaz. Kaynak logların özetleri ve SHA256 değerleri JSON'da korunur; ham loglar repository'ye alınmadı. SHA256 bir dijital imza veya bağımsız test sertifikası değildir.

## Güvenlik ve kaynak teslimi

`.env` ve `_env` ignored ve tracked değildir; ikisi de 0600 izinlidir. Çalışma ağacındaki PDF/ignored çıktılar hariç 70 dosyada bilinen sır veya güçlü kimlik bilgisi imzası bulunmadı. Bilinen API anahtarları ve aktif DB parolası değerleri ekrana basılmadan kaynak/dokümantasyon ve yerel erişilebilir Git geçmişi tarandı. Erişilebilir geçmişte 134 blob içinde bilinen sır eşleşmesi ve güçlü anahtar/özel anahtar imzası bulunmadı. Bu tarama erişilemeyen uzak/deleted objeleri, bilinmeyen eski sırları veya bütün olası biçimleri garanti etmez. Geçmiş yeniden yazılmadı; fetch/push yapılmadı.

Runtime bağımlılıkları `backend/pyproject.toml` ve `frontend/package.json` içinde; frontend kilidi `package-lock.json` ile korunuyor. Backend sürüm aralıkları tanımlı, tam transitive lock yok; başka bilgisayarda birebir paket sürümü garantisi verilmez. Python 3.13, Node22.12+, npm ve Docker Compose V2 önerilir. Playwright tarayıcısı ayrıca kurulmalıdır. PDF denetim aracı uygulamanın runtime bağımlılığı değildir.

`.venv`, node_modules, dist, pycache, egg-info ve test-results yerel/ignored dosyalardır; teslim listesine girmez. Önceki keşif modülleri ve regresyon dosyaları kaynak paketindedir; Aşama 08 değişiklikleri ayrıca teslim kapsamındadır. Yönerge PDF'i kullanıcı dosyasıdır; akademik kaynak kod paketine eklenmesi zorunlu değildir, silinmedi. Yerel anahtarlar ve test veritabanları gönderilmez.

Gönderilecek değişiklikler: Aşama 04 backend/frontend düzeltmeleri ve testleri; Aşama 05 yeni test+test fixture; `.gitignore`; README'ler ve teknik mimari/API/entegrasyon/demo belgeleri; bu denetim ve `docs/validation/stage04-results.json`. Ham `/tmp` logları, ortam dosyaları, cache/veritabanı ve generated build çıktıları dahil edilmez. Bu paragraf önceki teslim kapsamını kaydeder. Aşama 08 commit/push ve güvenli main entegrasyonu kullanıcı tarafından açıkça yetkilendirildi; nihai SHA Git üzerinden doğrulanır.

Önerilen commit mesajı: `fix: MCP gezi planlamasını doğrula ve teknik teslim kanıtlarını koru`

## Teslim değerlendirmesi ve sınırlılıklar

Teknik kaynak paketi, test kanıtları ve çalışma yönergeleri teslim incelemesine hazırdır. Aşama 08 GitHub yayını yetkilendirilmiştir; kullanıcı rapor/sunumu hazırladığını bildirmiştir. Grup katkılarının doğruluğu kod incelemesiyle kesinleştirilemez. Teknik gereksinimlerde saptanan engelleyici açık yoktur; canlı servislerle hazır plan garantisi yoktur.

Overpass kesintileri devam edebilir; mevcut HeiGIT yedeği 2 km/10 aday ve idari reverse doğrulama ile sınırlıdır. Kota, veri güncelliği ve POI kapsamı hedef sayıyı etkileyebilir. Mahalle/sur içi geometrisi ve mekânda priz/çalışma uygunluğu garantisi yoktur. Güvenli partial/failed sonuç da beklenen doğru davranıştır. Health yalnızca API'nin yanıt verdiğini kanıtlar; DB bağlantısı ve migration ayrıca kontrol edilmelidir.

Demo girdileri ve beş dakikalık uygulama akışı [demo.md](demo.md) içindedir. Uygulamayı yeniden başlatma: depo kökünde `PYTHONPATH=backend bash dev.sh`. Yerel PostgreSQL portu5433 korunur; `down -v` kullanılmaz. Arayüz `http://127.0.0.1:5173/`, Swagger `http://127.0.0.1:8000/docs`.

Son salt okunur çalışma kontrolü: frontend, health, Swagger ve kayıtlı dinamik trace HTTP200; PostgreSQL select1 başarılı, port5433, migration0004, container healthy. Aşama 05 için yeni canlı LLM isteği yapılmadı; önceki kanıtlar korundu.
