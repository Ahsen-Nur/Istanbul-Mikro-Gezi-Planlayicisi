# Beş dakikalık teknik demo kontrolü

Bu belge kısa demo girdileri ve operatör kontrol listesidir; akademik rapor veya slayt değildir. Önceki gerçek ölçümler [teslim denetimi](technical-delivery-audit.md) ve [kalıcı test kanıtında](validation/stage04-results.json) bulunur. Yeni canlı çalışmanın süre, araç sırası ve adayları aynı olmak zorunda değildir.

## Hazırlık

Docker Desktop açık ve kökteki ignored `.env` içinde gerçek LLM/ORS anahtarları ayarlı olmalı. `PYTHONPATH=backend bash dev.sh` ile çalıştır. Mevcut yerel PostgreSQL5433 verisini koru. [Arayüzü](http://127.0.0.1:5173/) ve [Swagger'ı](http://127.0.0.1:8000/docs) aç; formun durak sayısı tercihi “İsteğimden belirle” kalsın. Önceden seçilmiş form değerleri metindeki tercihlerin önüne geçer.

Health200 tek başına DB sağlığı değildir. `PYTHONPATH=backend .venv/bin/python -m alembic -c backend/alembic.ini current` ile 0004/head ve kayıtlı plan/trace okumasını kontrol et. PostgreSQL durmuşsa veri silmeden `docker compose up -d --wait db` kullan. Ortam dosyalarını, sağlayıcı panosundaki anahtarları veya ham servis loglarını ekranda gösterme.

## Kısa girdiler

| Tür | Girdi | Önceki gerçek kanıt / gösterilecek nokta |
| --- | --- | --- |
| Araçsız | `Selam!` | C1: 0 çağrı, answer |
| Tek araç | `Fatih ilçesinde bulunan kafeleri listele.` | C2: tek search_places, 5 aday; rota zorlanmaz |
| Çok araçlı | `Kadıköy'de iki saatlik, üç duraklı bir sahil ve kafe gezisi planla.` | C3: geocode/search/details/route/validate, 3/3, 102 dk; saatler bilinmediği için partial |
| Dinamik karar | `Kartal'da üç duraklı bir park gezisi planla. İlk arama farklı parklar getirirse aynı aramayı tekrarlamak yerine bu adaylardan alternatifleri değerlendir.` | C10: ilk arama0, farklı sorgu9, alternatif8 aday; üç accepted karar; 3/3 park |
| Kapsam dışı | `Ankara'da üç duraklı bir gezi planla.` | C6: araçsız clarification |
| Yetersiz bütçe | `Kadıköy'de on dakikalık üç duraklı bir park ve kafe gezisi planla.` | C8: iki kategori sonrası bütçe nedeniyle failed/done; başarılı hedef iddiası yok |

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
