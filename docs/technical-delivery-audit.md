# Aşama 05 teknik teslim denetimi

Denetim tarihi: 7 Aralık 2026. Temel gereksinim: [NLP_Project_TR.pdf](../NLP_Project_TR.pdf), beş sayfanın tamamı. Branch `codex/final-integration`; taban commit `d7bc25ec1fb458dd4380aae05ba92a6a9c7cd83f`. Çalışma ağacı commit edilmemiştir. Bu belge teknik denetim kaydıdır; beş sayfalık akademik rapor veya sunum değildir.

## Akademik kabul matrisi

Kanıt kimlikleri: C1–C10 [kalıcı canlı test özetindeki](validation/stage04-results.json) senaryolardır. B = Aşama 04 backend 90 test, P = izole PostgreSQL testi, F = 8 frontend testi, S = Aşama 05 seçilmiş 5 test. B/P/F daha önce tamamlanmış kanıtlardır; bu aşamada tüm paketler yeniden çalıştırılmadı. JSON dosyası ham logların özeti ve SHA256 değerlerini içerir.

| Gereksinim | Karşılanma durumu | İlgili kaynak kod | Test kanıtı | Kalan eksiklik / sınır |
| --- | --- | --- | --- | --- |
| LLM Integration ve doğal dilde niyet | Karşılanıyor | `backend/app/planning_llm.py`: `ChatInterpreter.interpret`, `_complete_json` | C2–C8/C10, gerçek `gemini-3.1-flash-lite`; B `test_model_interpretation_uses_configured_endpoint` | Canlı sağlayıcı erişimine bağlı |
| Öğrencilerin geliştirdiği MCP Server | Karşılanıyor | `backend/app/mcp_server.py`: `create_server`, FastMCP stdio giriş noktası | B/S `test_all_six_tools_via_stdio`; C9 keşif | Yerel stdio, uzak sunucu gerekmez |
| En az üç farklı işlevsel MCP Tool | Karşılanıyor: altı araç | `mcp_server.py`: `search_places`, `geocode_location`, `get_place_details`, `get_route`, `validate_itinerary`, `find_alternatives` | Altısının B/S protokol testi; C3/C4/C7/C10 çok araçlı gerçek servis akışı | Her istekte hepsinin çağrılması gerekmez |
| MCP Client ve gerçek MCP protokolü | Karşılanıyor | `backend/app/mcp_client.py`: `mcp_session`; `planner.py`: `_tools`, `Tools.call` | `initialize`, `list_tools`, `call_tool`; ayrı sunucu süreci, B/S ve C9/C10 | Model native function calling kullanmaz; çağrıyı resmî MCP Client yapar |
| Tool Discovery | Karşılanıyor | `planner.py`: `_tools` şemaları keşfeder; `planning_llm.py`: `select_tool` keşfedilen tanımları alır | B `test_tool_selection_sends_discovered_schemas_and_current_state`; C9 altı araç listesi | İzinli eylemler keşfedilmiş araçların alt kümesidir |
| Dynamic Tool Selection | Karşılanıyor | `planning_llm.py`: `select_tool`; `planning_contracts.py`: karar/argüman şemaları; `planner.py`: izinli araç ve `query_id` çözümleme | C10 üç kabul edilmiş karar; B `test_llm_selector_uses_search_result_to_choose_next_mcp_tool`; geçersiz sorgu kimliği regresyonu | LLM keşfi seçer; geocoding/ayrıntı/rota/doğrulama gerekli aşamalarda Planner tarafından yürütülür |
| Ara sonuçları değerlendirme ve yeni karar | Karşılanıyor | `planner.py`: observations, aday havuzları, `reuse_sufficient_pool`, `budget_rejections` | C10: 0 aday → başka sorguda 9 aday → alternatifte 8 aday; C8 bütçe elemesi → done | Sonraki canlı çalışmada aynı sorgu sırası garanti edilmez |
| Planning | Karşılanıyor | `planner.py`: `_plan`, seçim, zaman çizelgesi, rota ve yeniden planlama; `travel/validation.py`: `validate` | C3: 3/3, 102 dk <120 dk; C8: süreye uymayan hedef failed; B bütçe/rota regresyonları | Ziyaret ve seyahat süreleri tahmindir |
| State Management | Karşılanıyor | `planner.py`: `PlanningState`; `plan_repository.py`; `models.py`; `0004_agent_run_trace` migration | P `test_saved_plan_and_immutable_revision_with_safe_tool_calls`: kayıt, değişmez önceki revizyon, araçlar ve trace | Kalıcı veriler yerel PostgreSQL'dedir; çok kullanıcılı kimlik ayrımı yok |
| Agent Loop | Karşılanıyor | `planner.py`: keşif döngüsü ve yeniden doğrulama turları | C7/C10; B dinamik seçim ve rota hatası sonrası yeniden planlama | Hibrit LLM + sınırlı Planner fallback; sabit bir araç zincirinden ibaret değil |
| Termination ve hedefin tamamlanması | Karşılanıyor | `planner.py`: hedef/done/adım/çağrı/zaman sınırları ve sonuç durumu; `plan_repository.py`: `goal_met` | B `test_agent_tool_step_limit_stops_discovery_safely`, `test_llm_done_still_runs_mandatory_itinerary_validation`; S ready/partial/failed; C8 | 3 LLM kararı, 16 keşif adımı, 50 MCP çağrısı, 90 sn, 3 doğrulama turu |
| Error Handling | Karşılanıyor | `travel/heigit.py`: ProviderError; `travel/discovery.py`: timeout/yedek; `planner.py`: Tools.call; `main.py`: güvenli hata yanıtları | C9: HTTP422/MCP isError; B kota/TLS/timeout/bozuk veri, güvenli fallback ve redaksiyon testleri | Overpass/HeiGIT kesintisi veya kota tamamen ortadan kaldırılamaz |
| Anlaşılır Final Response ve görünür araç sonuçları | Karşılanıyor | `planning_contracts.py`: PlanResult; `frontend/src/PlanDetails.tsx`: duraklar, uyarılar, ToolActivity | F karar özeti/bilinmeyen özellikler; C3/C4/C10 sonuç+trace; Aşama 04 gerçek tarayıcı 3/3 park gösterimi | Bilinmeyen bilgiler açıkça belirtilir; hazır olmayan taslak ready değildir |
| En az üç senaryo ve beş test türü | Karşılanıyor | `backend/tests/`, `frontend/tests/planner.spec.ts` | C1 araçsız; C2 tek araç; C3 çok araç; C10 ara sonuç kararı; C9 geçersiz çağrı. Toplam 10 canlı senaryo | Mock ve canlı kanıtlar ayrı |
| Kaynak kod, bağımlılıklar, README ve sır koruması | Karşılanıyor, yayın onayı bekliyor | `backend/pyproject.toml`, `frontend/package.json`, `frontend/package-lock.json`, README'ler, `.gitignore` | Çalışma ağacı ve erişilebilir yerel geçmiş taraması; mevcut build/test kanıtları | Başka bilgisayarda temiz kurulum fiilen denenmedi; GitHub'a son değişiklikler henüz gönderilmedi |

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

Aşama 05'te yalnızca beş ilgili test çalıştırıldı: eski ready, yeni kapsamlı ready, partial çok araçlı plan, bütçeye sığmayan failed ve altı aracın stdio testi. **5/5 geçti, toplam 3,327 saniye.** Yeni testle backend toplamı 91'dir; 91 testin tamamı bu aşamada topluca yeniden çalıştırılmadı.

## Korunan test sonuçları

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

`.venv`, node_modules, dist, pycache, egg-info ve test-results yerel/ignored dosyalardır; teslim listesine girmez. Yeni keşif modülleri ve regresyon dosyası **untracked olduğu için unutulmadan** sonraki onaylı commit'e eklenmelidir. Yönerge PDF'i kullanıcı dosyasıdır; akademik kaynak kod paketine eklenmesi zorunlu değildir, silinmedi. Yerel anahtarlar ve test veritabanları gönderilmez.

Gönderilecek değişiklikler: Aşama 04 backend/frontend düzeltmeleri ve testleri; Aşama 05 yeni test+test fixture; `.gitignore`; README'ler ve teknik mimari/API/entegrasyon/demo belgeleri; bu denetim ve `docs/validation/stage04-results.json`. Ham `/tmp` logları, ortam dosyaları, cache/veritabanı ve generated build çıktıları dahil edilmez. Commit/merge/push için kullanıcı onayı gerekir; henüz yapılmadı.

Önerilen commit mesajı: `fix: MCP gezi planlamasını doğrula ve teknik teslim kanıtlarını koru`

## Teslim değerlendirmesi ve sınırlılıklar

Teknik kaynak paketi, test kanıtları ve çalışma yönergeleri teslim incelemesine hazırdır. GitHub'a yayımlama onayı, akademik rapor/sunum ve katkı açıklamaları ayrı kalan işlerdir. Teknik gereksinimlerde saptanan engelleyici açık yoktur; canlı servislerle hazır plan garantisi yoktur.

Overpass kesintileri devam edebilir; mevcut HeiGIT yedeği 2 km/10 aday ve idari reverse doğrulama ile sınırlıdır. Kota, veri güncelliği ve POI kapsamı hedef sayıyı etkileyebilir. Mahalle/sur içi geometrisi ve mekânda priz/çalışma uygunluğu garantisi yoktur. Güvenli partial/failed sonuç da beklenen doğru davranıştır. Health yalnızca API'nin yanıt verdiğini kanıtlar; DB bağlantısı ve migration ayrıca kontrol edilmelidir.

Demo girdileri ve beş dakikalık uygulama akışı [demo.md](demo.md) içindedir. Uygulamayı yeniden başlatma: depo kökünde `PYTHONPATH=backend bash dev.sh`. Yerel PostgreSQL portu5433 korunur; `down -v` kullanılmaz. Arayüz `http://127.0.0.1:5173/`, Swagger `http://127.0.0.1:8000/docs`.

Son salt okunur çalışma kontrolü: frontend, health, Swagger ve kayıtlı dinamik trace HTTP200; PostgreSQL select1 başarılı, port5433, migration0004, container healthy. Aşama 05 için yeni canlı LLM isteği yapılmadı; önceki kanıtlar korundu.
