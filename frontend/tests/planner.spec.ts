import { expect, test } from '@playwright/test'

const source = {
  provider: 'openrouteservice', attribution: '© openrouteservice.org by HeiGIT',
  url: 'https://playground.heigit.org/', dataset: 'openstreetmap',
}
const unknown = { value: null, status: 'unknown', source: null, verified_at: null, note: 'Bilinmiyor.' }

function place(place_id: string, name: string, longitude: number, latitude: number) {
  return { place_id, name, address_label: `${name}, İstanbul`, coordinate: { longitude, latitude }, categories: [], source }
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

test('kabul edilen agent kararları ve doğrulanamayan özellikler gösterilir', async ({ page }) => {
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
  await expect(page.getByText('Priz: Doğrulanmadı', { exact: true })).toHaveCount(2)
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
