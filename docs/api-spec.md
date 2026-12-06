# Yerel REST API

Sürüm `/api/v1`. FastAPI, çalışan sözleşmeyi `/openapi.json` ve etkileşimli arayüzü `/docs` altında sunar. `/health` eski yerel kontrol adresi olarak çalışır.

| Yöntem ve yol | Girdi | HTTP 200 sonucu |
| --- | --- | --- |
| `POST /api/v1/plans` | `message`, opsiyonel `preferences` | `PlanResult` |
| `GET /api/v1/plans/{plan_id}` | Kaydedilmiş plan UUID’si | `PlanResult` |
| `POST /api/v1/plans/{plan_id}/revisions` | Plan UUID’si, `feedback`, opsiyonel `preferences` | Yeni `PlanResult`. Kaydedilirse yeni `plan_id` ve önceki `parent_plan_id` döner. |
| `GET /api/v1/places/search` | `query`, opsiyonel `limit` (1–10, varsayılan 5) | Tipli mekân adaylarından oluşan `candidates` listesi |
| `GET /api/v1/agent-runs/{run_id}/tool-calls` | Agent çalışmasının UUID’si | `run_id` ve kronolojik `tool_calls` |
| `GET /api/v1/agent-runs/{run_id}/trace` | Agent çalışmasının UUID’si | Seçici durumu, kararlar, redakte sorgu etiketleri, aday sayıları, seçim/bütçe gerekçeleri ve araç sonuç özetleri |
| `GET /api/v1/health` | Yok | `{"status":"ok"}` |

## Plan isteği

```json
{
  "message": "Kadıköy'de bir müze ve bir park gezmek istiyorum.",
  "preferences": {
    "earliest_start": "2026-12-06T10:00:00+03:00",
    "max_total_minutes": 120,
    "max_admission_try": "300.00",
    "transport_profile": "foot-walking"
  }
}
```

`preferences` ayrıca `start_location`, `latest_end`, `preferred_categories` ve `wheelchair_required` alır. Sağlanan form alanları metinden çıkarılan değerlerin önüne geçer. Para birimi TRY’dir ve sınır giriş ücretleri içindir. ISO 8601 tarih ve saatleri açık saat dilimi ofsetiyle iletin.

`kind` alanı sonucu ayırır.

- `answer` genel yanıt. Kaydedilmiş plan veya araç çalışması oluşmaz.
- `clarification` planı engelleyen bilgi için soru. Başlangıç noktası belirsizse seçilebilecek adaylar dönebilir.
- `locations` konum veya mekân adayları. Sonuç ve çalışma kimlikleri saklanır.
- `plan` plan üretme girişimi. `ready` kontrolü geçmiş plan, `partial` eksik doğrulama veya veri içeren taslak, `failed` kullanılabilir planın oluşturulamadığı sonuç. Plan kısıtları karşılanmadığında `validation.findings` nedenleri döndürür. Bu durum HTTP isteğinin başarıyla işlenmiş bir sonucudur.

Bir plan, durakların saatlerini, kaynaklı mekân ayrıntılarını, varsa ORS GeoJSON etaplarını, süre ve giriş ücreti tahminlerini ve `assumptions` listesini içerir. `max_total_minutes`, aday seçimi sırasında ziyaret süreleriyle birlikte rota tahmini olarak uygulanır ve son doğrulamada yeniden kontrol edilir. Eksik ücret veya rota verisi toplamı güvenilmez kılıyorsa ilgili tahmin `null` kalır. `validation.known_admission_try` yalnızca mevcut TRY ücretlerinin alt toplamıdır. Araç kayıtları araç adı, durum, başlangıç, süre ve hassas içerik taşımayan sonuç özetlerini içerir. Agent izi ham kullanıcı isteğini, prompt'u, LLM yanıtını veya araç argümanlarını içermez.

## Hatalar

```json
{"error":{"code":"plan_not_found","message":"Plan bulunamadı."}}
```

- `404` plan veya çalışma bulunamadı.
- `422` istek biçimi veya alanı geçersiz.
- `503` model, doğrudan arama aracı veya kayıt servisi çalıştırılamadı.

Geliştirme API’si yerelde çalışır. Kaydedilmiş sonuçlar UUID ile açılır ve kullanıcı hesabı ayrımı yoktur.

## Agent sonucu ve karar izi

`AgentRun.status=succeeded`, çalışmanın kullanılabilir bir sonuç ürettiğini belirtir; `partial` planlar da bu durumda olabilir. `trace.plan_status` planın `ready`, `partial` veya `failed` durumunu taşır. `trace.goal_met` yalnızca `ready` planlarda `true`, diğer planlarda `false`, mekân listelemede `null` olur. Eski izlerde yeni alanlar bulunmayabilir.

`trace.decisions[].status` kabul ve reddi `accepted` / `rejected` olarak ayırır; `reason` kısa gerekçedir. `rejection_code` ve `validation_errors` güvenli tanılardır. İzinli sorgular `q0` / `a0` kimlikleriyle seçilir; ilçe ve hariç tutulan durakları Planner güvenilir state'den tamamlar. Karar izleri ve araç sonuç özetleri mevcut arayüzde Planlama araçları bölümünde görünür.
