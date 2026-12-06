# Veri modeli

`places` tablosu saat ve Ã¼cretin yanÄ± sÄ±ra eriÅŸilebilirlik iÃ§in deÄŸer, kaynak ve son doÄŸrulama zamanÄ±nÄ± ayrÄ± saklar. Bu alanlar boÅŸsa katalog gÃ¶zlemi `unknown` kalÄ±r; eski kayÄ±tlar `stale` olarak iÅŸaretlenir.

```mermaid
erDiagram
    PLANS ||--o{ PLAN_STOPS : icerir
    PLACES ||--o{ PLAN_STOPS : kullanilir
    PLANS ||--o{ AGENT_RUNS : calistirir
    AGENT_RUNS ||--o{ TOOL_CALLS : kaydeder
    PLANS |o--o{ PLANS : revizyon
```

| Tablo | Saklanan veri ve amaç |
| --- | --- |
| `places` | Sağlayıcı kimliği, koordinat ve etiketler. Saat ve ücret verilerinin kaynakları ve doğrulama zamanları ayrı tutulur. Sağlayıcı ve dış kimlik çifti benzersizdir. |
| `plans` | Özgün istek, tercihler, durum, tahmini toplamlar, API sonucu ve önceki plan kimliği. JSONB sonuç, eski revizyonun aynı görünümle açılmasını sağlar. |
| `plan_stops` | Plan içindeki sıra, mekân referansı, tahmini zamanlar, ziyaret süresi ve rota özeti. Plan ve sıra çifti benzersizdir. |
| `agent_runs` | Çalışma durumu, başlama ve bitiş, Planner kararları ile rota/doğrulama denemelerinin toplam iterasyon sayısı ve güvenli hata özeti. |
| `tool_calls` | İlişkili çalışma, araç adı, durum, başlama, süre ve operasyonel özet. |

Plan silinirse durak, çalışma ve çağrılar zincirleme silinir. Bir durağın referans verdiği mekân korunur. Önceki plan silinirse revizyonun üst referansı boşalır. Favori seçimi PostgreSQL’e yazılmaz, tarayıcı plan kimliğini saklar.

`0001` başlangıç şemasını kurar. `0002` sonuç anlık görüntüsü ile revizyon ilişkisini ekler. `0003` erişilebilirlik katalog alanlarını ekler. `alembic check` SQLAlchemy şemasıyla farkı denetler.

`0004` `agent_runs.agent_trace` JSONB alanını ekler. Yeni veya mevcut veritabanlarında API'yi başlatmadan önce backend dizininde `alembic upgrade head` çalıştırılmalıdır; otomatik PostgreSQL migration testi yalnızca izole test veritabanı yapılandırıldığında çalışır.
