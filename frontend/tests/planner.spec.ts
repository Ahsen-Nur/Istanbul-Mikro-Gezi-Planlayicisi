import { expect, test } from '@playwright/test'

const source = {
  provider: 'openrouteservice', attribution: '© openrouteservice.org by HeiGIT',
  url: 'https://playground.heigit.org/', dataset: 'openstreetmap',
}
const unknown = { value: null, status: 'unknown', source: null, verified_at: null, note: 'Bilinmiyor.' }

function place(place_id: string, name: string, longitude: number, latitude: number) {
  return { place_id, name, address_label: `${name}, İstanbul`, coordinate: { longitude, latitude }, categories: [] as string[], source }
}

const firstPlace = place('a', 'Moda Sahili', 29.027, 40.979)
const secondPlace = place('b', 'Yoğurtçu Parkı', 29.038, 40.985)
const endPlace = place('end', 'Taksim Meydanı', 28.985, 41.037)

function stop(candidate: typeof firstPlace, inbound_route: object | null) {
  return {
    details: {
      place: candidate, category: unknown, visit_minutes: unknown,
      opening_hours: unknown, admission_fee: unknown,
    },
    arrival: '2026-12-06T10:05:00+03:00',
    departure: '2026-12-06T10:35:00+03:00',
    visit_minutes: 30,
    inbound_route,
  }
}

const base = {
  message: 'Test yanıtı', plan_id: null, parent_plan_id: null, run_id: null,
  status: null, stops: [], candidates: [], assumptions: [],
  requested_stop_count: null, missing_stop_count: 0, shortfall_reasons: [],
  start_point: null, end_point: null, ending_route: null,
  estimated_duration_minutes: null, estimated_admission_try: null, validation: null,
}
const itinerary = {
  ...base, kind: 'plan', message: 'Test rotası hazır.', status: 'partial',
  requested_stop_count: 5, missing_stop_count: 3,
  shortfall_reasons: ['Yalnızca iki uygun durak bulundu.'],
  start_point: firstPlace, end_point: secondPlace,
  plan_id: 'plan-test', run_id: 'run-test', estimated_duration_minutes: 72,
  stops: [
    stop(firstPlace, null),
    stop(secondPlace, {
      distance_m: 750, duration_seconds: 720, source,
      geometry: { type: 'LineString', coordinates: [[29.027, 40.979], [29.03, 40.983], [29.038, 40.985]] },
    }),
  ],
  assumptions: ['Süreler tahminidir.'],
  validation: { findings: [{ code: 'hours_unknown', message: 'Saatler bilinmiyor.', stop_index: 1 }] },
}

test.beforeEach(async ({ page }) => {
  await page.route('**/api/v1/agent-runs/*/tool-calls', route => route.fulfill({ json: { tool_calls: [] } }))
  await page.route('**/api/v1/agent-runs/*/trace', route => route.fulfill({ json: { status: 'succeeded', trace: { goal_met: false, plan_status: 'partial', decisions: [] } } }))
  await page.route('https://tile.openstreetmap.org/**', (route) => route.fulfill({
    contentType: 'image/png',
    body: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jH1sAAAAASUVORK5CYII=', 'base64'),
  }))
})

test('masaüstü planı, harita, güvenli araç özeti ve revizyon', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()) })
  await page.route('**/api/v1/plans', async (route) => {
    expect(route.request().postDataJSON()).toEqual({
      message: 'İstanbul’da iki saatlik sakin bir yürüyüş planla.',
    })
    await page.waitForTimeout(200)
    await route.fulfill({ json: itinerary })
  })
  await page.route('**/api/v1/agent-runs/run-test/tool-calls', (route) => route.fulfill({ json: {
    tool_calls: [{ tool_name: 'get_route', status: 'succeeded', duration_ms: 24, started_at: '2026-12-04T09:00:00Z',
      result_summary: 'Tahmini rota alındı.', prompt: 'RAW_PRIVATE_TEST_PROMPT' }],
  } }))
  await page.route('**/api/v1/plans/plan-test/revisions', (route) => {
    expect(route.request().postDataJSON()).toEqual({ feedback: 'Son durağı çıkar.' })
    return route.fulfill({ json: {
      ...itinerary, plan_id: 'new-test', run_id: null, end_point: firstPlace,
      message: 'Test planı güncellendi.', stops: [itinerary.stops[0]],
    } })
  })
  await page.goto('/')
  await expect(page.getByText('Rotan burada görünecek')).toBeVisible()
  await page.getByRole('button', { name: 'Sakin yürüyüş' }).click()
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await expect(page.getByText('İsteğin değerlendiriliyor', { exact: false })).toBeVisible()
  await expect(page.getByText('Tahmini varış 10:05').first()).toBeVisible()
  await expect(page.getByText('Ücret bilinmiyor', { exact: true })).toHaveCount(2)
  await expect(page.locator('.leaflet-marker-icon')).toHaveCount(2)
  await expect(page.locator('.leaflet-overlay-pane path')).toHaveCount(1)
  await expect(page.getByRole('link', { name: 'OpenStreetMap contributors' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'openrouteservice.org' })).toBeVisible()
  await page.getByRole('button', { name: /Moda Sahili/ }).click()
  await expect(page.locator('.leaflet-popup')).toContainText('Moda Sahili')
  await page.getByText('Planlama araçları').click()
  await expect(page.getByText('Başarılı · 24 ms')).toBeVisible()
  await expect(page.getByText('RAW_PRIVATE_TEST_PROMPT')).not.toBeVisible()
  await page.getByLabel('Planı değiştir').fill('Son durağı çıkar.')
  await page.getByRole('button', { name: 'Planı güncelle' }).click()
  await expect(page.getByText('Test planı güncellendi.')).toBeVisible()
  await expect(page.locator('.leaflet-marker-icon')).toHaveCount(1)
  expect(errors).toEqual([])
})

test('favori rota sayfa yenilense de açılır ve listeden çıkarılabilir', async ({ page }) => {
  await page.route('**/api/v1/plans', (route) => route.fulfill({ json: itinerary }))
  await page.route('**/api/v1/plans/plan-test', (route) => {
    expect(route.request().method()).toBe('GET')
    return route.fulfill({ json: itinerary })
  })
  await page.route('**/api/v1/agent-runs/run-test/tool-calls', (route) => route.fulfill({ json: { tool_calls: [] } }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Sakin yürüyüş' }).click()
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await page.getByRole('button', { name: 'Favoriye ekle' }).click()
  const favorites = page.getByRole('region', { name: 'Favori gezi rotaları' })
  await expect(favorites.getByRole('button', { name: 'Moda Sahili 2 durak' })).toBeVisible()
  await page.reload()
  await favorites.getByRole('button', { name: 'Moda Sahili 2 durak' }).click()
  await expect(page.getByRole('button', { name: 'Favoriden çıkar' })).toBeVisible()
  await favorites.getByRole('button', { name: 'Moda Sahili favorisini kaldır' }).click()
  await expect(favorites.getByText('Beğendiğin rotaları kaydet', { exact: false })).toBeVisible()
})

test('mobil tercih alanları, İstanbul saati ve eksik bilgiyle devam', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  let calls = 0
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/v1/plans', async (route) => {
    calls += 1
    const body = route.request().postDataJSON()
    expect(body.preferences.max_admission_try).toBe('300')
    expect(body.preferences.max_total_minutes).toBe(120)
    expect(body.preferences.target_stop_count).toBeUndefined()
    expect(body.preferences.earliest_start).toBe('2026-12-06T10:00:00+03:00')
    expect(body.preferences.wheelchair_required).toBe(true)
    expect(body.preferences.transport_profile).toBe('wheelchair')
    expect(body.preferences.preferred_categories).toEqual(['park', 'müze'])
    if (calls === 1) {
      await route.fulfill({ json: { ...base, kind: 'clarification', message: 'Hangi iskele?', candidates: [firstPlace] } })
    } else {
      expect(body.preferences.start_location).toBe('Moda Sahili, İstanbul')
      await route.fulfill({ json: { ...base, kind: 'locations', message: 'Eşleşen konum bulunamadı.' } })
    }
  })
  await page.goto('/')
  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('İskeleden bir gezi planla.')
  await page.getByText('Gezi tercihleri').click()
  await page.getByLabel('Giriş bütçesi (₺)').fill('300')
  await page.getByLabel('Toplam süre (dk)').fill('120')
  await page.getByLabel('Başlangıç tarihi ve saati').fill('2026-12-06T10:00')
  await page.getByLabel('İlgi alanları').fill('park, müze')
  await page.getByLabel('Ulaşım', { exact: true }).selectOption('wheelchair')
  await page.getByLabel('Tekerlekli sandalye erişimi gerekli').check()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375)
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await expect(page.getByText('Hangi iskele?')).toBeVisible()
  await page.getByRole('button', { name: 'Moda Sahili, İstanbul' }).click()
  await expect(page.getByText('Eşleşen konum bulunamadı.')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375)
  expect(errors).toEqual([])
})

test('durak hedefi, bitiş noktası ve eksik durak sonucu gösterilir', async ({ page }) => {
  await page.route('**/api/v1/plans', (route) => {
    const body = route.request().postDataJSON()
    expect(body.preferences.target_stop_count).toBe(3)
    expect(body.preferences.search_area).toBe('Ümraniye')
    expect(body.preferences.end_location).toBe('Taksim Meydanı')
    return route.fulfill({ json: {
      ...itinerary, preferences: { search_area: 'Ümraniye' },
      requested_stop_count: 3, missing_stop_count: 1, end_point: endPlace,
    } })
  })
  await page.route('**/api/v1/agent-runs/run-test/tool-calls', (route) => route.fulfill({ json: { tool_calls: [] } }))
  await page.goto('/')
  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Tarihî bir gezi planla.')
  await page.getByText('Gezi tercihleri').click()
  await page.getByLabel('Durak sayısı').selectOption('3')
  await page.getByLabel('Gezi bölgesi').fill('Ümraniye')
  await page.getByLabel('İsteğe bağlı bitiş noktası').fill('Taksim Meydanı')
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await expect(page.getByText('2 / 3 durak')).toBeVisible()
  await expect(page.getByText('1 durak eksik')).toBeVisible()
  await expect(page.getByText('Gezi bölgesi: Ümraniye')).toBeVisible()
  await expect(page.getByText('Başlangıç: Moda Sahili')).toBeVisible()
  await expect(page.getByText('Bitiş: Taksim Meydanı')).toBeVisible()
  await expect(page.getByText('Yalnızca iki uygun durak bulundu.')).toBeVisible()
})

test('başlangıç noktasına dönüş için başlangıç konumu zorunludur', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Sahil gezisi planla.')
  await page.getByText('Gezi tercihleri').click()
  await page.getByLabel('Başlangıç noktasına geri dön').check()
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await expect(page.getByRole('alert')).toContainText('başlangıç konumunu belirt')
})

test('bitiş noktası ve başlangıca dönüş aynı anda seçilemez', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Sahil gezisi planla.')
  await page.getByText('Gezi tercihleri').click()
  await page.getByRole('textbox', { name: 'Başlangıç noktası' }).fill('Üsküdar')
  await page.getByLabel('İsteğe bağlı bitiş noktası').fill('Kadıköy')
  await page.getByLabel('Başlangıç noktasına geri dön').check()
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await expect(page.getByRole('alert')).toContainText('yalnızca birini seç')
})

test('servis hatası ve genel yanıt', async ({ page }) => {
  await page.route('**/api/v1/plans', (route) => {
    const body = route.request().postDataJSON()
    return body.message === 'Merhaba'
      ? route.fulfill({ json: { ...base, kind: 'answer', message: 'Merhaba! Nasıl yardımcı olabilirim?' } })
      : route.fulfill({ status: 503, json: { error: { code: 'llm_unavailable', message: 'Dil modeli yanıt vermedi.' } } })
  })
  await page.goto('/')
  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Plan yap.')
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await expect(page.getByRole('alert')).toContainText('Servis kullanılamıyor')
  await expect(page.getByRole('alert')).toContainText('Dil modeli yanıt vermedi.')
  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Merhaba')
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await expect(page.getByText('Merhaba! Nasıl yardımcı olabilirim?')).toBeVisible()
  await expect(page.getByRole('alert')).not.toBeVisible()
  await expect(page.getByText('Planlama araçları')).not.toBeVisible()
})

test('kabul edilen agent kararları ve bağlama duyarlı mekân bilgileri gösterilir', async ({ page }) => {
  await page.route('**/api/v1/plans', route => route.fulfill({ json: itinerary }))
  await page.route('**/api/v1/agent-runs/run-test/tool-calls', route => route.fulfill({ json: { tool_calls: [] } }))
  await page.route('**/api/v1/agent-runs/run-test/trace', route => route.fulfill({ json: {
    status: 'succeeded', trace: { goal_met: false, plan_status: 'partial', decisions: [
      { tool_name: 'search_places', reason: 'İlk kategori arandı.', done: false, status: 'accepted' },
      { tool_name: 'find_alternatives', reason: 'Önceki sonuç yetersiz; yeni aday ara.', done: false, status: 'accepted' },
    ] },
  } }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Sakin yürüyüş' }).click()
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await page.getByText('Planlama araçları').click()
  await expect(page.getByRole('list', { name: 'Agent kararları' })).toContainText('Kabul edildi · find_alternatives')
  await expect(page.getByText('Erişilebilirlik: Doğrulanmadı', { exact: true })).toHaveCount(2)
  await expect(page.getByText('Priz: Doğrulanmadı', { exact: true })).toHaveCount(0)
  await expect(page.getByText('Wi-Fi: Doğrulanmadı', { exact: true })).toHaveCount(0)
  await expect(page.getByText('Bilgisayarla çalışma: Doğrulanmadı', { exact: true })).toHaveCount(0)
})

test('çalışma alanı bilgileri yalnızca kafe/kütüphane veya açık kullanıcı isteğinde gösterilir', async ({ page }) => {
  const cafePlace = { ...place('cafe-1', 'Moda Çalışma Kafesi', 29.026, 40.98), categories: ['amenity=cafe', 'cafe'] }
  const mixedPlan = {
    ...itinerary,
    plan_id: 'mixed-plan',
    stops: [stop(firstPlace, null), stop(cafePlace, null)],
    assumptions: ['Priz, Wi-Fi ve bilgisayarla çalışma imkânı doğrulanmadı; saat, ücret ve erişilebilirlik ayrıntıları ayrıca kontrol edilmelidir.'],
  }
  let callCount = 0
  await page.route('**/api/v1/plans', async (route) => {
    callCount += 1
    await route.fulfill({ json: callCount === 1 ? mixedPlan : itinerary })
  })
  await page.route('**/api/v1/agent-runs/run-test/tool-calls', (route) => route.fulfill({ json: { tool_calls: [] } }))

  await page.goto('/')
  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Kadıköy sahil ve kafe gezisi.')
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await expect(page.getByText('Priz: Doğrulanmadı', { exact: true })).toHaveCount(1)
  await expect(page.getByText('Wi-Fi: Doğrulanmadı', { exact: true })).toHaveCount(1)
  await expect(page.getByText('Erişilebilirlik: Doğrulanmadı', { exact: true })).toHaveCount(2)

  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Priz ve Wi-Fi olan yürüyüş durakları planla.')
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await expect(page.getByText('Priz: Doğrulanmadı', { exact: true })).toHaveCount(2)
})

test('aynı plan favorilere yinelenmez ve aynı başlıklı farklı favoriler ayırt edilir', async ({ page }) => {
  const secondVariant = place('b2', 'Tekfur Sarayı Müzesi', 28.94, 41.03)
  const planA = {
    ...itinerary,
    plan_id: 'balat-orig',
    preferences: { search_area: 'Balat' },
    stops: [stop(place('e1', 'Eksarhhane', 28.948, 41.032), null), stop(place('f1', 'Fethiye Müzesi', 28.945, 41.03), null)],
  }
  const planB = {
    ...planA,
    plan_id: 'balat-rev',
    parent_plan_id: 'balat-orig',
    stops: [stop(place('e1', 'Eksarhhane', 28.948, 41.032), null), stop(secondVariant, null)],
  }

  await page.addInitScript(() => {
    localStorage.setItem('istanbul-mikro-gezi:favorites', JSON.stringify([
      { id: 'dup-id', title: 'Moda Sahili', count: 2 },
      { id: 'dup-id', title: 'Moda Sahili', count: 2 },
    ]))
  })
  let count = 0
  await page.route('**/api/v1/plans', async (route) => {
    count += 1
    await route.fulfill({ json: count === 1 ? planA : planB })
  })
  await page.route('**/api/v1/agent-runs/run-test/tool-calls', (route) => route.fulfill({ json: { tool_calls: [] } }))

  await page.goto('/')
  const favorites = page.getByRole('region', { name: 'Favori gezi rotaları' })
  await expect(favorites.locator('li')).toHaveCount(1)

  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Balat rotası 1')
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await page.getByRole('button', { name: 'Favoriye ekle' }).click()

  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Balat rotası 2')
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await page.getByRole('button', { name: 'Favoriye ekle' }).click()

  await expect(favorites.locator('li')).toHaveCount(3)
  await page.route('**/api/v1/plans/balat-orig', route => route.fulfill({ json: planA }))
  await page.route('**/api/v1/plans/balat-rev', route => route.fulfill({ json: planB }))
  await expect(favorites.locator('.favorite-open').filter({ hasText: /Eksarhhane.*2\. Fethiye Müzesi/ })).toBeVisible()
  await expect(favorites.locator('.favorite-open').filter({ hasText: /Eksarhhane.*Revizyon.*2\. Tekfur Sarayı Müzesi/ })).toBeVisible()
  await favorites.locator('.favorite-open').filter({ hasText: '2. Fethiye Müzesi' }).click()
  await expect(page.getByRole('list', { name: 'Gezi durakları' })).toContainText('Fethiye Müzesi')
  const saved = await page.evaluate(() => JSON.parse(localStorage.getItem('istanbul-mikro-gezi:favorites') ?? '[]'))
  expect(saved.filter((item: { id: string }) => item.id === 'balat-orig')).toHaveLength(1)
  await favorites.locator('li').filter({ has: page.locator('.favorite-open').filter({ hasText: '2. Fethiye Müzesi' }) }).locator('.favorite-remove').click()
  await expect(favorites.locator('li')).toHaveCount(2)
  await favorites.locator('.favorite-open').filter({ hasText: 'Tekfur Sarayı Müzesi' }).click()
  await expect(page.getByRole('list', { name: 'Gezi durakları' })).toContainText('Tekfur Sarayı Müzesi')
})

test('zorunlu kategori kullanıcıya anlaşılır gösterilir', async ({ page }) => {
  await page.route('**/api/v1/plans', route => route.fulfill({ json: {
    ...itinerary, preferences: { required_categories: ['historic'], target_stop_count: 3 },
  } }))
  await page.route('**/api/v1/agent-runs/run-test/tool-calls', route => route.fulfill({ json: { tool_calls: [] } }))
  await page.goto('/')
  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Tarihi yapılardan oluşan üç duraklı gezi.')
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await expect(page.getByText('Zorunlu tür: Tarihî yapı', { exact: true })).toBeVisible()
})

test('yeni başarısız istek önceki plan duraklarını ekranda bırakmaz', async ({ page }) => {
  let attempt = 0
  await page.route('**/api/v1/plans', async (route) => {
    attempt += 1
    if (attempt === 1 || attempt === 3) {
      await route.fulfill({ json: itinerary })
      return
    }
    if (attempt === 2) {
      await route.fulfill({
        json: {
          ...base,
          kind: 'plan',
          status: 'failed',
          plan_id: 'failed-plan',
          requested_stop_count: 3,
          missing_stop_count: 3,
          message: 'Uygun mekân adayı bulunamadı.',
          shortfall_reasons: ['Süre bütçesi nedeniyle uygun adaylar plana eklenmedi.'],
        },
      })
      return
    }
    await route.fulfill({
      status: 503,
      json: { error: { code: 'llm_unavailable', message: 'Dil modeli şu anda kullanılamıyor.' } },
    })
  })
  await page.route('**/api/v1/agent-runs/run-test/tool-calls', (route) => route.fulfill({ json: { tool_calls: [] } }))

  await page.goto('/')
  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Moda yürüyüşü planla.')
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await expect(page.getByText('Test rotası hazır.')).toBeVisible()
  await expect(page.locator('.leaflet-marker-icon')).toHaveCount(2)

  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Kadıköyde 10 dakikada 3 durak.')
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await expect(page.getByText('Plan oluşturulamadı')).toBeVisible()
  await expect(page.getByText('Uygun mekân adayı bulunamadı.')).toBeVisible()
  await expect(page.getByText('Test rotası hazır.')).not.toBeVisible()
  await expect(page.locator('.leaflet-marker-icon')).toHaveCount(0)

  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Tekrar Moda yürüyüşü planla.')
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await expect(page.getByText('Test rotası hazır.')).toBeVisible()

  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Servis hatası testi.')
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await expect(page.getByRole('alert')).toContainText('Dil modeli şu anda kullanılamıyor.')
  await expect(page.getByText('Test rotası hazır.')).not.toBeVisible()
  await expect(page.locator('.leaflet-marker-icon')).toHaveCount(0)
})

test('aynı kimlik önekine sahip özdeş rotalar ayırt edilir', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('istanbul-mikro-gezi:favorites', JSON.stringify([
    { id: 'same-prefix-A', title: 'Aynı Rota', count: 2, stops: ['A','B'], durationMinutes: 60 },
    { id: 'same-prefix-B', title: 'Aynı Rota', count: 2, stops: ['A','B'], durationMinutes: 60 },
  ])))
  await page.goto('/')
  const titles = await page.locator('.favorite-open').allTextContents()
  expect(titles).toHaveLength(2)
  expect(titles[0]).not.toBe(titles[1])
})

test('açık çalışma isteği favori yeniden açılınca korunur', async ({ page }) => {
  const historical = { ...itinerary, plan_id: 'work-history', assumptions: [
    'Priz, Wi-Fi ve bilgisayarla çalışma imkânı doğrulanmadı; saat, ücret ve erişilebilirlik ayrıntıları ayrıca kontrol edilmelidir.',
  ] }
  await page.route('**/api/v1/plans', route => route.fulfill({ json: historical }))
  await page.route('**/api/v1/plans/work-history', route => route.fulfill({ json: historical }))
  await page.goto('/')
  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Wi-Fi bulunan tarihi duraklar istiyorum.')
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await expect(page.getByText('Wi-Fi: Doğrulanmadı', { exact: true })).toHaveCount(2)
  await page.getByRole('button', { name: 'Favoriye ekle', exact: true }).click()
  await page.reload()
  await page.locator('.favorite-open').click()
  await expect(page.getByText('Wi-Fi: Doğrulanmadı', { exact: true })).toHaveCount(2)
})

test('ilgisiz özellik isteği çalışma uyarılarını etkinleştirmez', async ({ page }) => {
  await page.route('**/api/v1/plans', route => route.fulfill({ json: { ...itinerary, assumptions: [
    'İstenen özellikler henüz doğrulanmadı: ücretsiz giriş.',
    'Priz, Wi-Fi ve bilgisayarla çalışma imkânı doğrulanmadı; saat, ücret ve erişilebilirlik ayrıntıları ayrıca kontrol edilmelidir.',
  ] } }))
  await page.goto('/')
  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Ücretsiz girişli tarihi duraklar.')
  await page.getByRole('button', { name: 'Gezi planı oluştur' }).click()
  await expect(page.getByText('Priz: Doğrulanmadı', { exact: true })).toHaveCount(0)
  await expect(page.getByText('İstenen özellikler henüz doğrulanmadı: ücretsiz giriş.', { exact: true })).toBeVisible()
  await expect(page.getByText(/Priz, Wi-Fi ve bilgisayarla çalışma imkânı doğrulanmadı/)).toHaveCount(0)
})

test('öneri hedefi, mekân favorisi ve liste yenilemeden sonra korunur', async ({ page }) => {
  const library = { ...place('library-one', 'Kontrollü Kütüphane', 28.96, 41.01), categories: ['library'] }
  const listing = { ...base, kind: 'locations', plan_id: 'list-one', message: '1/7 mekân adayı bulundu.',
    requested_result_count: 7, effective_result_limit: 7, missing_result_count: 6,
    candidates: [library], preferences: { search_area: 'Fatih' },
    assumptions: ['Bölge genişletilmedi; uygun adaylar hedefe yetmedi.'] }
  await page.route('**/api/v1/plans', route => route.fulfill({ json: listing }))
  await page.goto('/')
  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill("Fatih'te yedi kütüphane öner.")
  await page.getByRole('button', { name: 'Gezi planı oluştur', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Mekân önerileri', exact: true })).toBeVisible()
  await expect(page.getByText('1/7 öneri · 6 eksik', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Kontrollü Kütüphane mekân favorisine ekle', exact: true }).click()
  await page.getByRole('button', { name: 'Listeyi kaydet', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Liste kaydedildi', exact: true })).toBeDisabled()
  await page.reload()
  const savedPlaces = page.getByRole('region', { name: 'Favori mekânlar', exact: true })
  const savedLists = page.getByRole('region', { name: 'Kaydedilen öneri listeleri', exact: true })
  await expect(savedPlaces.locator('.favorite-open')).toHaveCount(1)
  await savedPlaces.locator('.favorite-open').click()
  await expect(page.locator('.leaflet-marker-icon')).toHaveCount(1)
  await expect(page.getByRole('list', { name: 'Mekân adayları' })).toContainText(library.name)
  await savedLists.locator('.favorite-open').click()
  await expect(page.getByText('1/7 öneri · 6 eksik', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Liste kaydedildi', exact: true })).toBeDisabled()
  const stored = await page.evaluate(() => ({
    places: JSON.parse(localStorage.getItem('istanbul-mikro-gezi:places') ?? '[]'),
    lists: JSON.parse(localStorage.getItem('istanbul-mikro-gezi:lists') ?? '[]'),
  }))
  expect(stored.places[0].place.coordinate).toEqual(library.coordinate)
  expect(stored.places[0].place.source).toEqual(library.source)
  expect(stored.lists[0].filters.search_area).toBe('Fatih')
  await page.getByRole('button', { name: 'Kontrollü Kütüphane mekân favorisinden çıkar', exact: true }).click()
  await expect(savedPlaces.locator('.favorite-open')).toHaveCount(0)
  await savedLists.locator('.favorite-remove').click()
  await expect(savedLists.locator('.favorite-open')).toHaveCount(0)
})

test('aynı mekân ve tekrar üretilen aynı liste çoğaltılmaz; rota favorisi korunur', async ({ page }) => {
  const cafe = { ...firstPlace, categories: ['cafe'] }
  let serial = 0
  await page.route('**/api/v1/plans', route => route.fulfill({ json: {
    ...base, kind: 'locations', plan_id: `listing-${++serial}`, candidates: [cafe], requested_result_count: 1,
  } }))
  await page.goto('/')
  await page.evaluate(value => localStorage.setItem('istanbul-mikro-gezi:favorites', JSON.stringify(value)), [{ id: 'legacy-route', title: 'Eski rota', count: 3 }])
  await page.reload()
  for (let i = 0; i < 2; i += 1) {
    await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Bir kafe öner.')
    await page.getByRole('button', { name: 'Gezi planı oluştur', exact: true }).click()
    if (i === 0) {
      await page.getByRole('button', { name: 'Moda Sahili mekân favorisine ekle', exact: true }).click()
      await page.getByRole('button', { name: 'Listeyi kaydet', exact: true }).click()
    }
    await expect(page.getByRole('region', { name: 'Favori mekânlar', exact: true }).locator('.favorite-open')).toHaveCount(1)
    await expect(page.getByRole('region', { name: 'Kaydedilen öneri listeleri', exact: true }).locator('.favorite-open')).toHaveCount(1)
    await expect(page.getByRole('button', { name: 'Liste kaydedildi', exact: true })).toBeDisabled()
  }
  await expect(page.locator('#rotalarim .favorite-open')).toContainText('Eski rota')
})

test('tarayıcı kaydı başarısızsa yanlış kaydedildi bildirimi verilmez', async ({ page }) => {
  await page.route('**/api/v1/plans', route => route.fulfill({ json: { ...base, kind: 'locations', candidates: [firstPlace] } }))
  await page.goto('/')
  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Bir kafe öner.')
  await page.getByRole('button', { name: 'Gezi planı oluştur', exact: true }).click()
  await page.evaluate(() => { Storage.prototype.setItem = () => { throw new Error('Controlled quota error') } })
  await page.getByRole('button', { name: 'Listeyi kaydet', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('mevcut kayıtlar korundu')
  await expect(page.getByRole('button', { name: 'Listeyi kaydet', exact: true })).toBeEnabled()
})

test('kaynaklı çalışma saati, ücret, erişilebilirlik ve bağlama duyarlı çalışma bilgileri gösterilir', async ({ page }) => {
  const verifiedAt = '2026-12-07T18:00:00Z'
  const museumFacts = {
    opening_hours: {
      status: 'known' as const,
      source: 'https://www.openstreetmap.org/way/8802',
      verified_at: verifiedAt,
      note: null,
      value: [1, 2, 3, 4, 5, 6].map((weekday) => ({ weekday, opens: '09:00:00', closes: '17:00:00', full_day: false })),
    },
    admission_fee: {
      status: 'unknown' as const,
      value: null,
      source: 'https://www.openstreetmap.org/way/8802',
      verified_at: verifiedAt,
      note: 'Kaynakta girişin ücretli olduğu belirtiliyor; güncel tutar kayıtlı değil.',
    },
    wheelchair_accessible: {
      status: 'known' as const,
      value: true,
      source: 'https://www.openstreetmap.org/way/8802',
      verified_at: verifiedAt,
      note: 'OSM kaynağı bildirimi; yerinde doğrulama değildir.',
    },
    wifi: unknown,
    power_outlets: unknown,
    laptop_friendly: unknown,
  }
  const cafeFacts = {
    opening_hours: {
      status: 'known' as const,
      source: 'https://www.openstreetmap.org/node/8801',
      verified_at: verifiedAt,
      note: null,
      value: [0, 1, 2, 3, 4, 5, 6].map((weekday) => ({ weekday, opens: '08:00:00', closes: '22:00:00', full_day: false })),
    },
    admission_fee: unknown,
    wheelchair_accessible: {
      status: 'unknown' as const,
      value: null,
      source: 'https://www.openstreetmap.org/node/8801',
      verified_at: verifiedAt,
      note: 'Kısmi erişim (OSM: sınırlı)',
    },
    wifi: { status: 'known' as const, value: true, source: 'https://www.openstreetmap.org/node/8801', verified_at: verifiedAt, note: null },
    power_outlets: { status: 'known' as const, value: true, source: 'https://www.openstreetmap.org/node/8801', verified_at: verifiedAt, note: null },
    laptop_friendly: { status: 'known' as const, value: true, source: 'https://www.openstreetmap.org/node/8801', verified_at: verifiedAt, note: null },
  }
  const museumPlace = { ...place('m1', 'Zengin Müze', 28.98, 41.01), categories: ['museum'], facts: museumFacts }
  const cafePlace = { ...place('c1', 'Zengin Kafe', 28.99, 41.02), categories: ['cafe'], facts: cafeFacts }

  await page.route('**/api/v1/plans', route => route.fulfill({
    json: { ...base, kind: 'locations', candidates: [museumPlace, cafePlace], requested_result_count: 2 },
  }))
  await page.goto('/')
  await page.getByLabel('Nasıl bir gezi istiyorsun?').fill('Müze ve kafe öner.')
  await page.getByRole('button', { name: 'Gezi planı oluştur', exact: true }).click()

  await expect(page.getByText('Çalışma saatleri: Pzt Kapalı · Sal–Paz 09:00–17:00')).toBeVisible()
  await expect(page.getByText('Kaynakta girişin ücretli olduğu belirtiliyor; güncel tutar kayıtlı değil.')).toBeVisible()
  await expect(page.getByText('Erişilebilirlik: Kaynakta var', { exact: true })).toHaveCount(1)
  await expect(page.getByText('Çalışma saatleri: Her gün 08:00–22:00')).toBeVisible()
  await expect(page.getByText('Priz: Kaynakta var', { exact: true })).toHaveCount(1)
  await expect(page.getByText('Wi-Fi: Kaynakta var', { exact: true })).toHaveCount(1)
  await expect(page.getByText('Bilgisayarla çalışma: Kaynakta var', { exact: true })).toHaveCount(1)
  await expect(page.getByText('Erişilebilirlik: Kısmi erişim (OSM: sınırlı)', { exact: true })).toHaveCount(1)
  await expect(page.getByText('Veri kaynakları')).toHaveCount(2)
})
