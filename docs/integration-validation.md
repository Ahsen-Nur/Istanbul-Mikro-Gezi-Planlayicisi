# Teknik entegrasyon ve doğrulama

Bu belge uygulama davranışı ve tekrar edilebilir kontroller içindir; ders raporu değildir.

## Karar ve sonuç sözleşmesi

LLM niyet çıkarımı sonrasında keşfedilen altı MCP aracının şemalarını ve önceki araç sonuçlarını görür. Keşif kararlarında `query_options` / `alternative_options` listesindeki `q0`, `a0` gibi kimlikleri seçer. Bu kimlikler her karar için yeniden üretilir. MCP araç parametrelerini Planner tamamlar; model idari bölgeyi veya hariç tutulan mekânları değiştiremez. Eski istemcilerin birebir veya Türkçe-normalize eşdeğer sorguları desteklenir. Yeni, denetimsiz sorgular reddedilir.

Trace `decisions[].status` alanı `accepted` / `rejected` ayrımı yapar. Reddedilen kararlarda güvenli hata kodu ve alan/tür tanıları bulunur; ham argüman ve model çıktısı kaydedilmez. `done` keşfi bitirir; seçili aday varsa ayrıntı, rota ve doğrulama yine MCP üzerinden yapılır. Sınırlar 3 LLM kararı, 16 keşif adımı, 50 toplam MCP çağrısı, 90 saniye planlama ve 3 doğrulama turudur.

`AgentRun.status=succeeded` kullanılabilir bir sonuç üretildiğini belirtir; `partial` planlar da bu durumdadır. `failed` planın çalışması `failed` kaydedilir. Kullanıcı hedefinin tam doğrulanması `trace.goal_met=true` ve `plan_status=ready` ile belirtilir. Eksik durak, bilinmeyen saat veya eksik rota `partial`; karşılanamayan sert kısıt veya hiç uygun aday olmaması `failed` üretir. Arama sonuçlarında `goal_met=null`: listeleme, priz/çalışma imkânı gibi özellikleri doğrulamış sayılmaz.

## Konum ve mekân keşfi

Pelias il/ilçe bağlamı korunur; İstanbul dışı veya il bağlamı bulunmayan adaylar kabul edilmez. Türkçe `ı/i`, aksan ve büyük/küçük harfler normalize edilir. Belirsiz başlangıç/bitiş/bölge kullanıcıya sorulur.

Kategori POI keşfi mevcut Overpass üzerinde `TR-34` il alanı ve İstanbul içindeki ilçe idari alanıyla yapılır. Sonuçlar gerçek OSM kimliği, kaynak ve alınma zamanı taşır. Aynı kategori havuzu oturumda önbelleklenir; seçili kimlikler alternatiflerden çıkarılır. Eş kimlik ve yakın koordinat kopyaları ayıklanır. Çelişen işletme etiketleri ve açıkça alakasız mekân adları filtrelenir. Bir kaynak etiketi yerinde doğrulama garantisi değildir.

Overpass kesintisinde sınırlı devre kesici kullanılır: her kategori için tekrar tekrar beklenmez. Boş/başarısız Overpass keşfinde aynı HeiGIT hesabının `openpoiservice/v0/pois` ucu kullanılır. Her POI için Pelias reverse county bağlamı ayrıca doğrulanır; yalnızca İstanbul ve istenen ilçeye ait sonuçlar tutulur. Bu uç da kullanılamıyorsa yalnızca bölgesi ve kategorisi eşleşen Pelias/Nominatim sonuçları değerlendirilir. Doğrulanan en fazla 10 POI, kaynak zamanı ve OSM etiketleriyle özel izinli yerel önbellekte 15 dakika saklanır. Bozuk/kapasitesi dolu Overpass ucu için 60 saniyelik ortak bekleme işareti gereksiz tekrarları azaltır. Anahtarlar önbelleğe yazılmaz. Servis yokluğu ile gerçekten boş aday listesi kullanıcı notlarında ayrılır; sahte mekân üretilmez. Veri sağlayıcı erişimi ve kapsamı yeterli değilse hedef durak sayısı garanti edilmez.

Önceki havuz hedefe ve kategori çeşitliliğine yetecek kadar kullanılmamış aday içeriyorsa, state içindeki `reuse_sufficient_pool` bilgisiyle model yeni arama yerine `find_alternatives` seçer. Havuz yetersizse başka izinli sorgular açık kalır.

Kafe listeleme tek `search_places` MCP çağrısıdır; zorunlu rota yapılmaz. Saat, ücret, erişilebilirlik, Wi-Fi, priz ve laptop uygunluğu alanları kaynak yoksa bilinmiyor kalır. Zaman bütçesi olan gezide sonraki arama ilçe merkezi yerine seçilen son durağa odaklanır; aynı 12 rota tahmini sınırı korunur. `known` sağlayıcı/katalog bildirimi anlamındadır; yerinde denetim değildir. İlçe içindeki daha dar mahalle/sur içi sınırları ayrıca doğrulanmadıkça garanti edilmez.

## Yerel kontroller

Gizli `.env` ve `_env` dosyalarını paylaşmayın. Geliştirme PostgreSQL portu 5433'tür. Entegrasyon testi ayrı `mikro_gezi_stage04_test` veritabanında, `POSTGRES_DB` süreç değişkeniyle yürütülür; geliştirme verisi silinmez.

```sh
PYTHONPATH=backend .venv/bin/python -m unittest discover -s backend/tests -v
npm --prefix frontend run build
npm --prefix frontend test
bash dev.sh
```

Mock sağlayıcıyla gerçek MCP stdio testleri canlı sağlayıcı doğrulamasından ayrı değerlendirilir. Canlı testte HTTP 200 tek başına hedef başarısı değildir; plan durumu, durak konumu/sayısı, çağrı özeti ve karar izi birlikte değerlendirilir.

## Arayüz ve metindeki durak hedefi

Durak sayısı tercihinin başlangıç değeri “İsteğimden belirle”dir. Formdan açıkça bir sayı seçilmezse `target_stop_count` gönderilmez; doğal dildeki üç/beş durak isteği LLM üzerinden korunur. Kullanıcı formdan sayı seçerse belgelenmiş form önceliği uygulanır. Hiçbir yerde hedef belirtilmezse mevcut backend varsayılanı 5'tir.

## Aşama 04 doğrulama kaydı

2026-12-07, gerçek model: `gemini-3.1-flash-lite`. Canlı sonuçlar anlık servis erişimi ve kısa süreli gerçek POI önbelleğini içerir; sahte veri içermez.

- Backend: 90 test, 89 başarılı, yalnızca PostgreSQL testi varsayılan koşuda atlandı. Bu test ayrıca izole veritabanında başarıyla çalıştırıldı; migration `0004 (head)`, `alembic check` değişiklik gerektirmiyor.
- Frontend: Chromium ile 8 test; REST yanıtları testlerde mock. TypeScript `tsc --noEmit` ve Vite production build başarılı.
- Gerçek MCP stdio: altı araç keşfedildi. Geçersiz `get_route` koordinat listesi `isError=true`, boş REST isteği HTTP 422 döndürdü.
- Canlı Kadıköy sahil+kafe: 3/3 durak, yaklaşık 102 dakika; Caddebostan Plajı, Dalyan Parkı, Beltur Caddebostan Sahil Kafe. Bilinmeyen saatler nedeniyle `partial`.
- Canlı Kartal genel gezi: 5/5 durak, yaklaşık 218 dakika; açık süre kısıtı istenmedi. Bilinmeyen saatler nedeniyle `partial`.
- Canlı Fatih kafe aramaları: her biri tek MCP aracıyla 5 gerçek aday. Priz/çalışma olanakları doğrulanmadı; sur içi alt bölge sınırı ayrıca doğrulanmadı.
- Canlı Beşiktaş kültür gezisi: 3/3 durak, yaklaşık 135 dakika, `partial`. Model boş müze/tarihî yapı gözlemlerinden sonra galeri aramasına geçti.
- Canlı 10 dakikalık 3 durak isteği: iki kategori arandı, süre elemesi sonrası 0/3 ve `failed`; model bütçe reddi gerekçesiyle `done` seçti. Süreye sığmayan plan başarılı gösterilmedi.
- Canlı dinamik seçim: run `8ef47d42-b456-46a8-874d-b59320801926`; ilk arama boş, ikinci sorgu yeni park adayları, ardından kabul edilen `find_alternatives`. 3/3 gerçek park, yaklaşık 117 dakika, `partial`. Üç LLM kararı da kabul edildi. Araçlar: geocode 1, search 2, alternatives 1, details 3, route 2, validate 1.
- Selam araçsız yanıtlandı; Ankara talebi araçsız kapsam açıklaması istedi.

Hassas verilerden arındırılmış kalıcı kanıt [validation/stage04-results.json](validation/stage04-results.json), kabul matrisi [technical-delivery-audit.md](technical-delivery-audit.md) içindedir. Ham teknik kanıt dosyaları yerel `/tmp/istanbul-stage04/` dizinindedir: `live-release.json`, `backend-verified.log`, `postgres-final.log`, `frontend-final.log`, `build-verified.log`. Bunlar teslim raporu veya sunum değildir; yeniden başlatmada geçici dizin temizlenebilir.

Son kontrolde yerel PostgreSQL konteynerinin durması nedeniyle REST `storage_unavailable` verdi. Mevcut volume korunarak `docker compose up -d --wait db` ile yeniden başlatıldı ve `0004` doğrulandı. Health endpoint tek başına DB sağlığını kanıtlamaz; kayıt/okuma ayrıca doğrulanmalıdır.

Overpass kapasite ve kota sorunları harici sınırlılıktır. HeiGIT yedeği 2 km çevreyle ve 10 adayla sınırlıdır; bütün ilçe envanterini garanti etmez. Sağlayıcıların kota veya kapsam sorunu tamamen ortadan kaldırılmış değildir. Saat/ücret/priz/erişilebilirlik kaynakları eksikken tam `ready` plan iddiasında bulunulmaz.

Aşama 05: yalnızca test fixture ve yeni tam kaynaklı ready testi eklendi; seçilen beş test geçti. Üretim kodu, tasarım ve sağlayıcı yapılandırması değiştirilmedi.
