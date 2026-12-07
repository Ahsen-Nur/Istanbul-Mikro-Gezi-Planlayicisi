# Beş dakikalık teknik demo kontrolü

Aşama 09 güncel ölçümleri: [sekiz canlı senaryo, tarayıcı kontrolleri ve 121/18 otomatik test kanıtı](validation/stage09-results.json) ile [Aşama 09 entegrasyon özeti](integration-validation.md#aşama-09-doğrulaması). Fatih 5 ve 7 kütüphane listelemeleri birer `search_places` çağrısıyla; Kadıköy sahil+kafe gezisi 6 MCP aracının tamamı ve 3 kabul edilen Gemini dinamik kararıyla (`search_places` → `search_places` → `find_alternatives`); sosyal tesis ve hastane istekleri ise araçsız kapsam açıklamasıyla doğrulanmıştır. Önceki Aşama 08 ölçümleri [stage08-results.json](validation/stage08-results.json) içinde korunur. Bilinmeyen saatler ve geçici sağlayıcı hataları demoda açıkça belirtilmelidir.

Bu belge kısa demo girdileri ve operatör kontrol listesidir; akademik rapor veya slayt değildir. Nihai `gemini-3.5-flash-lite` canlı ölçümleri [teslim denetimi](technical-delivery-audit.md) ve [nihai teslim kanıtında](validation/final-delivery-results.json) bulunur. Yeni canlı çalışmanın süre, araç sırası ve adayları aynı olmak zorunda değildir.

## Hazırlık

Docker Desktop açık ve kökteki ignored `.env` içinde gerçek LLM/ORS anahtarları ayarlı olmalı. `PYTHONPATH=backend bash dev.sh` ile çalıştır. Mevcut yerel PostgreSQL5433 verisini koru. [Arayüzü](http://127.0.0.1:5173/) ve [Swagger'ı](http://127.0.0.1:8000/docs) aç; formun durak sayısı tercihi “İsteğimden belirle” kalsın. Önceden seçilmiş form değerleri metindeki tercihlerin önüne geçer.

Health200 tek başına DB sağlığı değildir. `PYTHONPATH=backend .venv/bin/python -m alembic -c backend/alembic.ini current` ile 0004/head ve kayıtlı plan/trace okumasını kontrol et. PostgreSQL durmuşsa veri silmeden `docker compose up -d --wait db` kullan. Ortam dosyalarını, sağlayıcı panosundaki anahtarları veya ham servis loglarını ekranda gösterme.

## Kısa girdiler

| Tür | Girdi | Doğrulanmış canlı sonuç / gösterilecek nokta |
| --- | --- | --- |
| Araçsız | `Selam!` | S1: 0 çağrı, `answer` |
| Tek araç | `Fatih ilçesindeki kafeleri listele.` | S2: tek `search_places`, Fatih'te 5 gerçek kafe; rota zorlanmaz |
| Semt + zorunlu tür | `Sultanahmet'te yürüyerek gezebileceğim, tarihi yapılardan oluşan 3 duraklı ve 3 saatlik bir gezi planla.` | S3: 3/3 tarihî yapı (≤1500 m), ~99 dk, 11 MCP çağrısı, 2 kabul edilmiş karar; `hours_unknown` nedeniyle `partial` |
| Çok araçlı + dinamik karar | `Kadıköy'de iki saatlik, üç duraklı sahil ve kafe gezisi planla.` | S4: 3/3 sahil+kafe, ~115 dk ≤ 120 dk, **6 MCP aracının tamamı**, 3 kabul edilmiş dinamik karar (`search_places` → `search_places` → `find_alternatives`) |
| 5 durak keşfi | `Kartal'da beş duraklı bir gezi planla.` | S5: 5/5 park durağı, 13 MCP çağrısı, 2 kabul edilmiş karar |
| Karmaşık niyet / açıklama | `5-6 saat kadar çalışabileceğim, prize erişimi kolay olan, ulaşımı Marmaray üzerinde Anadolu Yakası kafeleri?` | S6: çalışma süresi gezi bütçesi sayılmaz; Marmaray istasyonu/ilçe sorulur ve doğrulanamayan özellikler açıkça belirtilir |
| Yetersiz bütçe | `Kadıköy'de 10 dakikada üç duraklı gezi planla.` | S7: süre bütçesi elemesi sonrası 0/3 ve `failed`; hatalı başarı iddiası yapılmaz |
| Kapsam dışı | `Ankara'da üç duraklı gezi planla.` | S8: araçsız İstanbul kapsam açıklaması |

Özellikle Kartal girdisi ve sade `Kartal'da üç duraklı bir park gezisi planla.` girdisi Aşama 04'te gerçek Gemini/MCP/ORS ve tarayıcıyla çalışmıştır. C10 kaydı altı farklı araç türünün tamamını içerir. Arayüzde **Planlama araçları** bölümünü aç: accepted kararlar, kısa gerekçeler, araç adları, süre ve sonuç özetleri görünür. Araç sayısı model yanıtına ve aday havuzuna göre değişir; sırayı ezberletilmiş sabit zincir olarak anlatma.

## Önerilen süre dağılımı

| Süre | Gösterim |
| --- | --- |
| 0:00–0:30 | Doğal dil → Gemini niyet/karar → Planner → MCP Client → özel FastMCP Server akışını açıklama |
| 0:30–0:50 | Selam ile araçsız yanıt |
| 0:50–1:20 | Fatih kafe listesi, tek araç |
| 1:20–3:20 | Kartal üç park; harita, duraklar, partial nedeni ve Planlama araçları karar izi |
| 3:20–4:20 | Boş ilk arama → başka sorgu → alternatif kararını mevcut canlı izden gösterme; en az üç araç türünü belirtme |
| 4:20–5:00 | Kontrollü ready kanıtı ile canlı partial ayrımını ve kota/veri sınırlarını açıklama |

Bu dağılım sunum+demo için toplam 5 dakikadır; bağımsız bir sunum hazırlanmış olduğu anlamına gelmez. Kadıköy çok araçlı örneği, Kartal yerine kullanılabilecek önceki doğrulanmış girdidir; hepsini aynı demoya sığdırmak gerekmez.

## Servis kesilirse

Sınırsız yeniden deneme yapma. Kota veya kesintiyi açıkça belirt. `docs/validation/stage04-results.json` içindeki **önceki canlı kayıt** ile karar örneğini göster; bunu o anda yapılmış canlı çağrı olarak sunma. HTTP200'ü ready olarak yorumlama. Gerekirse aşağıdaki kontrollü protokol testini göster ve LLM/sağlayıcı yanıtlarının mock olduğunu söyle.

```sh
PYTHONPATH=backend:backend/tests .venv/bin/python -m unittest -v test_planner_api.PlannerTest.test_complete_plan_with_source_backed_constraints_is_ready
PYTHONPATH=backend:backend/tests .venv/bin/python -m unittest -v test_planner_api.PlannerTest.test_llm_selector_uses_search_result_to_choose_next_mcp_tool
PYTHONPATH=backend:backend/tests .venv/bin/python -m unittest -v test_mcp_tools.MCPToolsTest.test_protocol_errors_and_empty_result
```

Kontrollü ready testi gerçek mekânı veya gerçek Gemini erişimini kanıtlamaz. Gerçek stdio protokolünde doğrulama koşulları ve agent davranışını tekrar edilebilir biçimde sınar. Canlı unknown alanları sırf ready göstermek için değiştirilmez.
