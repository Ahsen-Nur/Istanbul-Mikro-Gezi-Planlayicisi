# Beş dakikalık teslim demosu

Docker Desktop açıkken depo kökünden `bash dev.sh` çalıştır. Canlı akış için yerel `.env` dosyasında LLM ve ORS anahtarlarını hazırla. Sunum öncesi [uygulamayı](http://127.0.0.1:5173/) ve [Swagger arayüzünü](http://127.0.0.1:8000/docs) aç. Canlı servis yanıtları, limitleri ve mekân ayrıntılarının kapsamı değişebilir.

| Süre | Gösterim | Beklenen akış |
| --- | --- | --- |
| 0:00–0:45 | «Gülhane Parkı adlı mekânı bul.» | `search_places` ve aday listesi |
| 0:45–2:00 | «Gülhane Parkı ve Sultanahmet Meydanı için yürüyerek iki duraklı kısa gezi rotası oluştur.» | `search_places` → `get_place_details` → `get_route` → `validate_itinerary`. Arayüzde çizgiyi, durakları, belirsiz alanları ve operasyonel özeti aç. |
| 2:00–2:50 | Planı favoriye ekle, aç ve «Son durağı daha kısa bir yürüyüşle ulaşılabilecek bir yerle değiştir.» isteğini gönder. | Favori kayıtlı UUID üzerinden açılır. Revize plan ayrı kimlikle döner. |
| 2:50–3:50 | Aşağıdaki deterministik rota ve tercih testlerini göster. | Başarısız etap veya uymayan kategori → `find_alternatives` → yeni `validate_itinerary`. |
| 3:50–5:00 | «Selam!» gönder, ardından geçersiz istek ve kota senaryosunu göster. | Selamda sıfır araç. Geçersiz istekte güvenli 422. Kota hatasında kısa kullanıcı mesajı ve başarısız araç durumu. |

## Tekrar edilebilir kontroller

Depo kökünde çalıştır. Senaryo testleri LLM ve servis yanıtlarını kontrol altında tutar, gerçek FastMCP sunucusuyla stdio üzerinden konuşur.

```sh
.venv/bin/python -m unittest discover -s backend/tests -p 'test_planner_api.py' -k test_search_uses_one_tool
.venv/bin/python -m unittest discover -s backend/tests -p 'test_planner_api.py' -k test_complete_plan_passes_validation
.venv/bin/python -m unittest discover -s backend/tests -p 'test_planner_api.py' -k test_replans_when_category_fails
.venv/bin/python -m unittest discover -s backend/tests -p 'test_planner_api.py' -k test_route_failure_replans_and_validates_replacement
.venv/bin/python -m unittest discover -s backend/tests -p 'test_planner_api.py' -k test_greeting_works_without_llm_database_or_tools
.venv/bin/python -m unittest discover -s backend/tests -p 'test_mcp_tools.py' -k test_protocol_errors_and_empty_result
curl -i -H 'Content-Type: application/json' -d '{"message":" "}' http://127.0.0.1:8000/api/v1/plans
```

Hata testinde bilinmeyen sorgu boş liste döndürür, geçersiz argüman reddedilir ve kota yanıtı ham sağlayıcı içeriğini göstermez. Tam plan senaryosunda doğrulanmış saatler test kataloğunda tanımlıdır. Canlı katalog boşsa aynı gezi doğrulanamayan saatler nedeniyle taslak olabilir.
