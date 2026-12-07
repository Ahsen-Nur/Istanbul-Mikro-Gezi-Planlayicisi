# İstanbul Mikro Gezi · Arayüz

React, TypeScript, Vite ve Leaflet. Arayüz gerçek FastAPI uçlarını kullanır.

## Yerel çalıştırma

Docker Desktop açıkken depo kökünde `bash dev.sh` çalıştırın. Komut PostgreSQL, FastAPI ve Vite’ı birlikte başlatır. [Uygulamayı aç](http://127.0.0.1:5173/)

Backend ayrı çalışıyorsa frontend’i `frontend/` dizininden şöyle açabilirsiniz.

```sh
npm ci
npm run dev
```

Vite, tarayıcıdan gelen `/api` isteklerini varsayılan olarak `http://127.0.0.1:8000` adresine yönlendirir. Farklı hedef gerekiyorsa kökteki `.env` dosyasına `FRONTEND_API_PROXY_TARGET` ekleyin ve Vite’ı yeniden başlatın. Bu değer Vite sunucusuna aittir. Üretim derlemesi aynı origin altındaki `/api` yolunu bekler. Yayında bu yolun FastAPI’ye yönlendirilmesi gerekir.

Canlı planlama için kökteki backend `.env` dosyasında `LLM_API_KEY` ve `ORS_API_KEY` bulunmalıdır. OpenStreetMap döşemeleriyle harita açıldığında sadece görünüm için gerekli karolar yüklenir. Haritada OpenStreetMap ve rota varsa HeiGIT atfı gösterilir. [OSM döşeme kuralları](https://operations.osmfoundation.org/policies/tiles/)

## Kontroller

```sh
npm run build
npx playwright install chromium
npm test
```

Playwright, tarayıcı akışlarında sabit API yanıtları kullanır. Uygulamada demo veri kaynağı yoktur.

Favoriye eklenen rotalar (`istanbul-mikro-gezi:favorites`), tekil mekânlar (`istanbul-mikro-gezi:places`) ve kaydedilen öneri listeleri (`istanbul-mikro-gezi:lists`) bu tarayıcıda ayrı anahtarlarla saklanır. Bir rota favorisi açıldığında plan kimliğiyle FastAPI’den yeniden getirilir; kaydedilen tekil mekânlar ve öneri listeleri ise yerel anlık görüntüden harita üzerinde açılır.
