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

## Aşama 05.1 işlevsel kalite düzeltmeleri

Referans `ca002ed5`. [Ölçümler ve test ayrımı](validation/stage051-results.json) bu aşamanın kalıcı teknik kanıtıdır; önceki Aşama 04 kayıtlarını değiştirmez.

Semt/mahalle araması artık ilçe gibi 8 km kabul edilmez. Kaynaklı sınır kutusu varsa bu kutu ve 1500 m üst sınırı, yoksa 750 m muhafazakâr çevre uygulanır; bunun kesin semt poligonu olmadığı belirtilir. İlçe/şehir ölçeği korunur. Arama, alternatif ve yeniden planlamada aynı coğrafi filtre uygulanır; semt için kullanılan cache ilçe havuzundan ayrılır.

`required_categories` açık zorunlu türleri, `preferred_categories` esnek tercihleri taşır. Zorunlu tür aday seçiminde ve MCP doğrulamasında denetlenir; modern ibadet yeri etiketi tek başına tarihî yapı kabul edilmez. Kaynaklı historic/building, tomb ve diğer tarihî etiketler desteklenir. Tekil tarihî kategori isteğinin reddedildiği gerçek serviste desteklenen historic grubu kullanılır; dönen kaynak türleri ayrıca filtrelenir. Dar semt/tarihî aramada yakınlık sıralaması, diğer ilçe aramalarında önceki sağlayıcı sırası korunur.

`Intent.search_context` mekân kategorisini, bölgeyi, hattı/istasyonu, aktiviteyi, kullanım süresini ve istenen özellikleri ayırır. Kafede çalışma süresi gezi bütçesi sayılmaz. Belirli ilçe/istasyon yoksa açıklama istenir; mevcut veriyle toplu taşıma yakınlığı ve priz/çalışma uygunluğu kanıtlanmış sayılmaz. Arayüz mevcut tasarım içinde zorunlu türü anlaşılır adla gösterir; teknik trace paneli korunur.

Otomatik: ilgili backend paketi 77/77; model adaptörü 10/10; son keşif sırası düzeltmesi sonrası hedefli 14/14; frontend 9/9; TypeScript/build başarılı. Yeni backend regresyonu 12'dir. Bu gruplarda örtüşen testler vardır; sayılar benzersiz test toplamı olarak toplanmamalıdır.

Canlı sınır: başlangıç Sultanahmet testi 2/3, 18 MCP çağrısı ve galeriyle yeniden üretildi. İlk Marmaray testi llm_timeout verdi. Sonraki dört ilk deneme de niyet çıkarımında llm_timeout verdi. İzin verilen tek ek Kadıköy denemesi 3/3, 110 dk partial döndürdü fakat sahil kategorisi eksikti; son sıralama düzeltmesi sonrası gerçek MCP aramasında Caddebostan Plajı yeniden bulundu. Ek Kartal denemesi llm_unavailable verdi. Sultanahmet'in son gerçek MCP keşfinde sınır kutusu içinde 8 kaynaklı tarihî aday bulundu. Bunlar tüm Gemini→Planner→rota akışının nihai başarı kanıtı değildir; dört senaryonun son kodla tam uçtan uca başarısı henüz doğrulanmış sayılmaz. Sınırlar artırılmadı, tam senaryolar ikiden fazla denenmedi.

## Aşama 05.3 ve nihai teknik doğrulama (`gemini-3.5-flash-lite`)

`gemini-3.1-flash-lite` sağlayıcı tarafında HTTP 503 / `UNAVAILABLE` kapasite hatası verdiği için ([tanı kaydı](validation/stage052-llm-diagnosis.json)), yerel yapılandırmada aynı sağlayıcı ucu ve aynı hesap üzerinde `LLM_MODEL=gemini-3.5-flash-lite` etkinleştirildi. Kalıcı ve hassas verilerden arındırılmış nihai kanıt [final-delivery-results.json](validation/final-delivery-results.json) dosyasındadır.

Tamamlanan iki hedefli düzeltme:

1. **LLM JSON-mode `Intent` normalizasyonu ve kısa bütçe yönlendirmesi (`backend/app/planning_llm.py`).** JSON-mode yanıtlarında modelin opsiyonel/varsayılan alanlar için üretebildiği `null` veya boş dizgiler (`reply`, `queries`, `preferences`, `search_context` alt alanları ve `walking` → `foot-walking` gibi profil takma adları) REST `PlanRequest` şemasını gevşetmeden yalnızca LLM `Intent` ayrıştırmasında güvenli biçimde normalize edildi; reddedilen `Intent` yanıtları için ham veri içermeyen alan-düzeyi tanı logu eklendi. Ayrıca kısa süre bütçesinin (`10 dakika` gibi) `clarify` yerine `action: plan` olarak çıkarılması netleştirildi; böylece süre uygunluğu Planner ve MCP doğrulama akışı tarafından gerçek adaylar üzerinde denetlenir.
2. **Başarısız yeni istekte eski planın temizlenmesi (`frontend/src/main.tsx`).** Yeni bir gezi planı isteği (`mode === 'plan'`) API hatası döndürdüğünde önceki planın duraklarının ve harita işaretçilerinin hata mesajı altında kalmaması sağlandı; Playwright regresyon testi eklendi.

Nihai test katmanları (benzersiz sayılar):

- **Backend birim + kontrollü gerçek MCP stdio:** tek koşuda `108` benzersiz test (`107` geçti, `1` PostgreSQL testi varsayılan koşuda atlandı).
- **İzole gerçek PostgreSQL entegrasyon testi:** `mikro_gezi_stage04_test` (port `5433`, migration `0004 (head)`, `alembic check` temiz) üzerinde `1/1` geçti. Toplam benzersiz backend testi: **`108/108`**.
- **Frontend Playwright (Chromium):** `10/10` geçti.
- **TypeScript ve production build:** `tsc --noEmit` ve `vite build` sıfır hatayla tamamlandı.
- **Gerçek MCP protokol keşfi ve hata testi:** `6` araç keşfedildi; geçerli `validate_itinerary` başarılı, boş koordinatlı `get_route` çağrısı `isError=true` döndürdü.
- **Canlı uygulama (`gemini-3.5-flash-lite` + gerçek MCP + HeiGIT/ORS/POI + PostgreSQL + tarayıcı):** 8 fonksiyonel senaryonun tamamı (Selam, Fatih 5 kafe, Sultanahmet 3/3 tarihî yapı 99 dk, Kadıköy 3/3 sahil+kafe 115 dk ve 6 MCP aracının tamamı + 3 kabul edilmiş karar, Kartal 5/5 durak 195 dk, Marmaray Anadolu Yakası çalışma kafesi açıklama sorusu, Kadıköy 10 dk 0/3 `failed`, Ankara kapsam açıklaması) ve 6 adımlı canlı tarayıcı UX akışı doğrulandı.


## Aşama 08: devralma ve son regresyonlar

Antigravity'nin 10 dosyadaki kütüphane, kategori, kart ve favori değişiklikleri korundu. Kütüphane etiketleri Türkçe normalizasyon, Overpass ve HeiGIT POI keşfi boyunca tutarlıdır; ilçe bazlı sabit mekân listesi eklenmedi. Listeleme yalnızca `search_places` çağırır.

Geniş tarih/kültür teması tercih edilen kültürel kategorilerle değerlendirilir; hedefi tamamlamak için ilgisiz park/kafe eklenmez. Açıkça istenen kafe gibi ek tercihler korunur. “Yalnızca tarihî” katı kategori filtresi olarak kalır. Kullanıcıdan gelen mevcut sert form/revizyon kısıtları korunur.

Priz/Wi-Fi/laptop alanları ilgili mekân türünde veya açık kullanıcı isteğinde görünür; genel tarihî duraklarda ilgisiz uyarılar gösterilmez. Erişilebilirlik, saat, ücret ve süre sözleşmeleri değişmedi. Favoride açık çalışma isteği yeniden açılışta korunur; ilgisiz “ücretsiz giriş” isteği çalışma uyarısı açmaz. Aynı plan kimliği tekilleştirilir, farklı planlar metadata ve gerektiğinde benzersiz kimlik ekiyle ayrılır; kullanıcı kayıtları silinmez.

[Güncel kanıt](validation/stage08-results.json): backend 113 benzersiz test (112 varsayılan + ayrıca geçen 1 PostgreSQL), frontend 15/15, TypeScript ve production build başarılı. Backend testleri kontrollü LLM/HTTP sağlayıcılarıyla gerçek MCP stdio kullanır; PostgreSQL testi gerçek izole test veritabanını kullanır. Playwright REST/map yanıtları kontrollüdür.

Altı ayrı canlı istekte Gemini, MCP, gerçek keşif/rota servisleri ve PostgreSQL kullanıldı. Üsküdar/Kadıköy kütüphaneleri üçer aday ve birer MCP çağrısıyla döndü. Tarih/kültür 5/5; katı tarihî gezi 3/3; sahil/kafe 3/3 ve 115 dakika üretti. Üç plan da yalnızca bilinmeyen saatler nedeniyle `partial` kaldı. Tarih/kültür izinde üç kabul edilen Gemini kararı farklı kültürel aramalara yöneldi; Sultanahmet'te iki karar kabul edildi. Sahil/kafe izinde ilk karar kabul edildi, sonraki LLM erişim hatasında sınırlı fallback kullanıldı. Bu durum tam LLM başarısı olarak sunulmaz.

Ek gerçek tarayıcı kontrolünde Sultanahmet planının üç kartında çalışma alanları gizli, erişilebilirlik/saat/ücret bilgileri görünürdü. Favoriye kaydetme → sayfa yenileme → DB'den planı tekrar açma başarılıydı. Favori kaldırma, revizyon ve açık çalışma isteğinin korunması 15 testlik kontrollü Playwright paketinde ayrıca doğrulandı. Ham loglar, build çıktıları ve ortam dosyaları kaynak paketine eklenmedi.


## Aşama 09 doğrulaması

[Güncel kanıt](validation/stage09-results.json): 121 benzersiz backend testi (120 varsayılan + ayrıca geçen 1 gerçek PostgreSQL), 18 Playwright, TypeScript ve production build başarılı. Önceki 113/15 sonuçları tarihseldir; güncel toplama eklenmez. PostgreSQL testi plan/revizyon yanında liste hedefi ve aday snapshot'ının kaydedilip aynı biçimde okunmasını doğrular; şema 0004 değişmedi.

Yeni kontrollü testler gerçek MCP stdio ile 5/7 öneri, sağlayıcı çağrı limiti üstünde 20 aday birleştirme, 5/7 yetersizliğinde alternatif arama, tekrar eden havuzda sonlanma, yüksek sayı sınırı, LLM erişim/argüman hatasında güvenli fallback ve kütüphane rotası kategori filtresini kapsar. Kapsam dışı talepler ve süre/durak/öneri sayısı ayrımı ayrıca sınanır. Playwright mekân/listenin kaydı, aynı kaydın çoğalmaması, yeniden açılması, harita, kaldırma, eski rota kayıtları ve depolama hatasını kapsar. Bunlar kontrollü sağlayıcı/REST testleridir; canlı Gemini kanıtı değildir.


Aşama 09 canlı turu (`gemini-3.5-flash-lite`; mock değildir):

| İstek | Sonuç | MCP çağrısı | Süre |
| --- | --- | --- | --- |
| Fatih beş kütüphane | 5/5 aday, rota yok | 1 | 3,69 sn |
| Fatih yedi kütüphane | 7/7 aday, rota yok | 1 | 1,71 sn |
| Kadıköy kütüphane rotası | İlk deneme HTTP503 `llm_timeout`; tek tekrar 3/5 kütüphane, 164 dk, partial | İlk 0; tekrar 12 | İlk 20,09 sn; tekrar 23,90 sn |
| Bahçelievler sosyal tesis | Desteklenmeyen kategori açıklaması, park yok | 0 | 0,01 sn |
| Üsküdar tarih/kültür | 5/5 kültürel durak, 275 dk, partial | 17 | 19,25 sn |
| Kadıköy 2 saat, 3 durak sahil/kafe | 3/3, 115 dk, partial | 12 | 27,19 sn |
| İstanbul hastane | Kapsam açıklaması; yeni hastane desteği yok | 0 | 0,00 sn (yuvarlandı) |
| Fatih çalışma amaçlı kafe | 5/5 aday; çalışma olanakları doğrulanmadı | 1 | 8,40 sn |

Üç planın saatleri bilinmiyor; kütüphane rotasında ayrıca iki uygun benzersiz durak eksik. Kadıköy kütüphane izinde üç kabul edilen Gemini araması, ardından aynı bölge/kategori alternatif araması var; yeni aday gelmeyince park eklenmeden duruldu. Sahil/kafe izinde Gemini sahil araması → kafe araması → üçüncü durak için `find_alternatives` kararlarını kabul ettirdi. Tüm altı MCP araç türü bu senaryoda çalıştı. Fatih 5/7 listelemesi yeterli gerçek veriyle tek çağrıda tamamlandı; 5/7 eksik liste ve 20 sonuç birleştirme senaryoları kontrollü gerçek MCP testleridir.

Ek canlı tarayıcı kontrolünde 7/7 kütüphane listesi kaydedildi, tekil mekân favorilendi; ikisi de yenileme sonrası haritada açıldı, kaldırıldı ve yeniden kaydedildi. Tekrar kaydet düğmesi devre dışıydı. Önceki rota kaydı korundu. Gerçek geri bildirimle oluşturulan ayrı revizyon 3/3 tarihî durak, 99 dakika ve 120 dakika üst sınırını korudu; sunucu işlemi 7,70 saniyeydi. Yeni revizyon ayrı favori olarak kaydedilip yenileme sonrası PostgreSQL'den açıldı. Kaynak kimliği/kategori/koordinatlar saklanır; ham teknik etiketler yerine kullanıcıya Türkçe kategori adı gösterilir.


## Aşama 11: mekân bilgilerinin zenginleştirilmesi

[Güncel kanıt](validation/stage11-results.json): **123/123 benzersiz backend testi** (122 varsayılan + 1 izole gerçek PostgreSQL), **19/19 Playwright**, TypeScript ve production build başarılı (toplam **142** benzersiz otomatik test).

HeiGIT POI yedeğinin kısmi `osm_tags` kayıtları artık `tags_for` toplu OSM/Nominatim `extratags=1` zenginleştirmesini engellemez; Pelias `properties.addendum.osm` etiketleri ek çağrı olmadan korunur. `parse_opening_hours` kapalı günleri (`Mo off`/`closed`), sonradan gelen gün kuralı ezmelerini, virgüllü gün bloklarını, tek haneli saatleri ve tırnak içi yorumları ayrıştırır; `PH`/`SH` ve mevsimsel ifadeler sıkı doğrulama güvenliği için ham kaynak notuyla gösterilir. `fee=yes` (tutarsız ücretli giriş bildirimi), önek/sonek `charge`, `internet_access`/`wifi`/`wlan`, `socket:*`/`power_supply`, `laptop_friendly`/`laptop`/`coworking` ve `wheelchair=limited` / `toilets:wheelchair` etiketleri çıkarılır; arayüzde hem rota duraklarında hem liste kartlarında kaynak ve son doğrulama tarihiyle gösterilir (çalışma alanı bilgileri yalnızca ilgili mekânlarda veya açık kullanıcı isteğinde görünür). Canlı kafe ve müze sorgularında Overpass HTTP 502 kesintisi sırasında dahi Nominatim yedeği üzerinden gerçek çalışma saatleri (`Türkistan Kültür Evi`, `Ayasofya Tarih ve Deneyim Müzesi`, `Türk ve İslam Eserleri Müzesi`), giriş ücretleri (`25 EUR`, `0 TRY`), kapalı müze bildirimi (`Büyük Saray Mozaikleri Müzesi`) ve tam/kısmi erişilebilirlik verileri doğrulandı.
