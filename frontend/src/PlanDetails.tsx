import { Activity, ChevronDown, CircleAlert, Clock3, Info, MapPin, Ticket } from 'lucide-react'
import { useEffect, useState } from 'react'
import { getToolCalls, getRunTrace, type Candidate, type DecisionTrace, type Observation, type OpeningWindowItem, type PlanResult, type Stop, type ToolCall, type VenueFacts } from './api'

const names: Record<string, string> = {
  search_places: 'Mekân arama',
  geocode_location: 'Konum çözümleme',
  get_place_details: 'Mekân bilgisi',
  get_route: 'Rota hesaplama',
  validate_itinerary: 'Planı doğrulama',
  find_alternatives: 'Alternatif arama',
}

const WORKSPACE_PROMPT_PATTERN = /(?:priz|wi-?fi|internet|bilgisayar|laptop|cowork|ders\s*çalış|çalışabileceğ|çalışmalık|çalışma\s*alan|calisabileceg|calismalik|calisma\s*alan)/i
const WORKSPACE_CATEGORY_TOKENS = [
  'amenity=cafe', 'cafe', 'kafe', 'coffee',
  'amenity=library', 'library', 'kütüphane', 'kutuphane', 'kitaplık', 'kitaplik',
  'amenity=coworking_space', 'office=coworking', 'coworking',
]
const WORKSPACE_NAME_PATTERN = /\b(?:cafe|kafe|coffee|kahve|kütüphane\w*|kutuphane\w*|library|kitaplık|kitaplik|cowork\w*|çalışma\s+alan\w*)\b/i

export function hasWorkspacePrompt(text?: string | null): boolean {
  return Boolean(text && WORKSPACE_PROMPT_PATTERN.test(text))
}

export function isWorkspaceCandidate(place: Candidate, categoryValue?: string | null): boolean {
  const categoryValues = [categoryValue ?? '', ...place.categories].map((item) => item.toLocaleLowerCase('tr-TR').trim())
  if (categoryValues.some((value) => WORKSPACE_CATEGORY_TOKENS.some((token) => value === token || value.endsWith(`=${token}`)))) {
    return true
  }
  return WORKSPACE_NAME_PATTERN.test(place.name)
}

export function resultRequestsWorkspace(result: PlanResult, promptText?: string | null): boolean {
  if (hasWorkspacePrompt(promptText)) return true
  const prefCategories = [
    ...(result.preferences?.preferred_categories ?? []),
    ...(result.preferences?.required_categories ?? []),
  ]
  if (prefCategories.some((cat) => hasWorkspacePrompt(cat))) return true
  return result.assumptions.some((note) =>
    note.startsWith('İstenen özellikler henüz doğrulanmadı:') && hasWorkspacePrompt(note.slice('İstenen özellikler henüz doğrulanmadı:'.length)),
  )
}

function price(amount: string, currency = 'TRY') {
  return new Intl.NumberFormat('tr-TR', { style: 'currency', currency }).format(Number(amount))
}

function arrivalTime(value: string) {
  return new Intl.DateTimeFormat('tr-TR', { timeZone: 'Europe/Istanbul', hour: '2-digit', minute: '2-digit' }).format(new Date(value))
}

const WEEKDAY_NAMES = ['Pzt', 'Sal', 'Çar', 'Per', 'Cum', 'Cmt', 'Paz']

function hhmm(value: string) {
  return value.slice(0, 5)
}

export function formatOpeningHours(windows?: OpeningWindowItem[] | null): string | null {
  if (!windows?.length) return null
  if (windows.length === 7 && windows.every((w) => w.full_day)) return '7/24 açık'
  const byDay = new Map<number, string[]>()
  for (const w of windows) {
    const slot = w.full_day ? '24 saat' : `${hhmm(w.opens)}–${hhmm(w.closes)}`
    const list = byDay.get(w.weekday) ?? []
    if (!list.includes(slot)) list.push(slot)
    byDay.set(w.weekday, list)
  }
  const dayStrings = Array.from({ length: 7 }, (_, d) => (byDay.get(d) ?? []).join(', '))
  if (dayStrings.every((s) => s && s === dayStrings[0])) {
    return `Her gün ${dayStrings[0]}`
  }
  const groups: { start: number; end: number; spec: string }[] = []
  for (let d = 0; d < 7; d += 1) {
    const spec = dayStrings[d] || 'Kapalı'
    const prev = groups.at(-1)
    if (prev && prev.spec === spec && prev.end === d - 1) prev.end = d
    else groups.push({ start: d, end: d, spec })
  }
  return groups
    .map((g) => `${g.start === g.end ? WEEKDAY_NAMES[g.start] : `${WEEKDAY_NAMES[g.start]}–${WEEKDAY_NAMES[g.end]}`} ${g.spec}`)
    .join(' · ')
}

function factValueLabel(fact?: Observation<boolean> | null): string {
  if (fact?.status === 'known' && fact.source) return fact.value ? 'Kaynakta var' : 'Kaynakta yok'
  if (fact?.source && fact.note && fact.note !== 'Bilinmiyor.') return fact.note
  return 'Doğrulanmadı'
}

export function VenueSources({ facts, showWorkspaceFacts }: { facts: VenueFacts; showWorkspaceFacts: boolean }) {
  const entries: readonly (readonly [string, Observation<unknown> | undefined])[] = [
    ['Giriş ücreti', facts.admission_fee],
    ['Çalışma saatleri', facts.opening_hours],
    ['Erişilebilirlik', facts.wheelchair_accessible],
    ...(showWorkspaceFacts
      ? ([
          ['Priz', facts.power_outlets],
          ['Wi-Fi', facts.wifi],
          ['Bilgisayarla çalışma', facts.laptop_friendly],
        ] as const)
      : []),
  ]
  const verified = entries.filter(([, obs]) => Boolean(obs?.source))
  if (!verified.length) return null
  return (
    <details className="stop-sources">
      <summary>Veri kaynakları</summary>
      {verified.map(([label, observation]) => observation?.source && (
        <p key={label}>
          {label} · {observation.source}
          {observation.verified_at && ` · Son doğrulama ${new Intl.DateTimeFormat('tr-TR', {
            timeZone: 'Europe/Istanbul', dateStyle: 'medium',
          }).format(new Date(observation.verified_at))}`}
        </p>
      ))}
    </details>
  )
}

export function CandidateFactsView({ candidate, workspaceRequested = false }: { candidate: Candidate; workspaceRequested?: boolean }) {
  const facts = candidate.facts
  if (!facts) return null
  const fee = facts.admission_fee
  const feeValue = fee.status === 'unknown' ? null : fee.value
  const hoursSummary = facts.opening_hours.status !== 'unknown' ? formatOpeningHours(facts.opening_hours.value) : null
  const showWorkspaceFacts = workspaceRequested || isWorkspaceCandidate(candidate)
  const contextualFacts = showWorkspaceFacts
    ? ([
        ['Priz', facts.power_outlets],
        ['Wi-Fi', facts.wifi],
        ['Bilgisayarla çalışma', facts.laptop_friendly],
        ['Erişilebilirlik', facts.wheelchair_accessible],
      ] as const)
    : ([['Erişilebilirlik', facts.wheelchair_accessible]] as const)
  const isAttractionFeeRelevant = !showWorkspaceFacts || Boolean(feeValue) || Boolean(fee.source && fee.note && fee.note !== 'Bilinmiyor.')
  return (
    <>
      {(hoursSummary || isAttractionFeeRelevant) && (
        <span className="stop-metadata">
          {hoursSummary && <span><Clock3 size={14} /> Çalışma saatleri: {hoursSummary}</span>}
          {isAttractionFeeRelevant && (
            <span>
              <Ticket size={14} />{' '}
              {feeValue
                ? `${fee.status === 'estimated' ? 'Tahmini ücret' : 'Giriş ücreti'} ${price(feeValue.amount, feeValue.currency)}`
                : 'Ücret bilinmiyor'}
            </span>
          )}
        </span>
      )}
      {!feeValue && fee.source && fee.note && fee.note !== 'Bilinmiyor.' && (
        <span className="unknown">{fee.note}</span>
      )}
      {contextualFacts.map(([label, fact]) => (
        <span className={fact?.status === 'known' && fact.source ? 'known-fact' : 'unknown'} key={label}>
          {label}: {factValueLabel(fact)}
        </span>
      ))}
      {facts.opening_hours.status === 'unknown' && (
        <span className="unknown">
          {facts.opening_hours.note && facts.opening_hours.note !== 'Bilinmiyor.'
            ? facts.opening_hours.note
            : 'Çalışma saatleri bilinmiyor'}
        </span>
      )}
      {facts.opening_hours.status === 'stale' && (
        <span className="unknown">Çalışma saatleri eski; yeniden doğrulanmalı</span>
      )}
    </>
  )
}

export function StopList({ stops, selected, onSelect, workspaceRequested = false }: {
  stops: Stop[]
  selected: number | null
  onSelect: (index: number) => void
  workspaceRequested?: boolean
}) {
  return <ol className="stop-list" aria-label="Gezi durakları">
    {stops.map((stop, index) => {
      const { details } = stop
      const fee = details.admission_fee
      const feeValue = fee.status === 'unknown' ? null : fee.value
      const hoursSummary = details.opening_hours.status !== 'unknown' ? formatOpeningHours(details.opening_hours.value) : null
      const showWorkspaceFacts = workspaceRequested || isWorkspaceCandidate(details.place, details.category.value)
      const contextualFacts = showWorkspaceFacts
        ? ([
            ['Priz', details.power_outlets],
            ['Wi-Fi', details.wifi],
            ['Bilgisayarla çalışma', details.laptop_friendly],
            ['Erişilebilirlik', details.wheelchair_accessible],
          ] as const)
        : ([['Erişilebilirlik', details.wheelchair_accessible]] as const)
      return (
        <li key={details.place.place_id}>
          <button className={selected === index ? 'stop-card selected' : 'stop-card'} type="button"
            aria-pressed={selected === index} onClick={() => onSelect(index)}>
            <span className="stop-index">{index + 1}</span>
            <span className="stop-body">
              <strong>{details.place.name}</strong>
              {details.place.address_label && <span className="stop-address">{details.place.address_label}</span>}
              <span className="stop-metadata">
                <span><Clock3 size={14} /> Tahmini varış {arrivalTime(stop.arrival)}</span>
                <span><MapPin size={14} /> {stop.visit_minutes} dk {details.visit_minutes.status === 'known' ? 'ziyaret' : 'tahmini ziyaret'}</span>
                <span><Ticket size={14} /> {feeValue ? `${fee.status === 'estimated' ? 'Tahmini ücret' : 'Giriş ücreti'} ${price(feeValue.amount, feeValue.currency)}` : 'Ücret bilinmiyor'}</span>
              </span>
              {hoursSummary && (
                <span className="known-fact">Çalışma saatleri: {hoursSummary}{details.opening_hours.note ? ` (${details.opening_hours.note})` : ''}</span>
              )}
              {!feeValue && fee.source && fee.note && fee.note !== 'Bilinmiyor.' && (
                <span className="unknown">{fee.note}</span>
              )}
              {contextualFacts.map(([label, fact]) =>
                <span className={fact?.status === 'known' && fact.source ? 'known-fact' : 'unknown'} key={label}>{label}: {factValueLabel(fact)}</span>
              )}
              {details.category.status === 'unknown' && <span className="unknown">Mekân türü doğrulanamadı</span>}
              {details.opening_hours.status === 'unknown' && (
                <span className="unknown">
                  {details.opening_hours.note && details.opening_hours.note !== 'Bilinmiyor.'
                    ? details.opening_hours.note : 'Çalışma saatleri bilinmiyor'}
                </span>
              )}
              {details.opening_hours.status === 'stale' && (
                <span className="unknown">Çalışma saatleri eski; yeniden doğrulanmalı</span>
              )}
            </span>
          </button>
          <VenueSources
            facts={{
              opening_hours: details.opening_hours,
              admission_fee: fee,
              wheelchair_accessible: details.wheelchair_accessible ?? { status: 'unknown', value: null, source: null, verified_at: null, note: null },
              wifi: details.wifi,
              power_outlets: details.power_outlets,
              laptop_friendly: details.laptop_friendly,
            }}
            showWorkspaceFacts={showWorkspaceFacts}
          />
        </li>
      )
    })}
  </ol>
}

const GENERIC_WORKSPACE_PREFIX = 'Priz, Wi-Fi ve bilgisayarla çalışma imkânı doğrulanmadı; '

export function PlanNotes({ result, promptText, workspaceRequested = false }: { result: PlanResult; promptText?: string | null; workspaceRequested?: boolean }) {
  const findings = result.validation?.findings ?? []
  const hasWorkspaceVenue =
    result.stops.some((stop) => isWorkspaceCandidate(stop.details.place, stop.details.category.value)) ||
    result.candidates.some((candidate) => isWorkspaceCandidate(candidate))
  const showWorkspaceNotes = workspaceRequested || resultRequestsWorkspace(result, promptText) || hasWorkspaceVenue

  const filteredAssumptions = result.assumptions
    .map((note) => {
      if (!showWorkspaceNotes && note.startsWith(GENERIC_WORKSPACE_PREFIX)) {
        const rest = note.slice(GENERIC_WORKSPACE_PREFIX.length).trim()
        return rest ? rest[0].toLocaleUpperCase('tr-TR') + rest.slice(1) : ''
      }
      return note
    })
    .filter(Boolean)

  if (!findings.length && !filteredAssumptions.length && !(result.shortfall_reasons?.length)) return null
  return <details className="disclosure note-panel" open={result.status !== 'ready' || undefined}>
    <summary><Info size={17} /><span>Varsayımlar ve doğrulama</span><ChevronDown size={16} /></summary>
    <ul>
      {findings.map((finding, index) => <li key={index}>{finding.stop_index ? `Durak ${finding.stop_index} · ` : ''}{finding.message}</li>)}
      {filteredAssumptions.map((note, index) => <li key={`note-${index}`}>{note}</li>)}
      {(result.shortfall_reasons ?? []).map((reason, index) => <li key={`shortfall-${index}`}>{reason}</li>)}
    </ul>
  </details>
}

export function PlanTotals({ result }: { result: PlanResult }) {
  if (result.kind !== 'plan') return null
  const requested = result.requested_stop_count ?? result.preferences?.target_stop_count ?? 5
  const found = result.stops.length
  const startName = result.start_point?.name ?? result.preferences?.start_location ??
    result.stops[0]?.details.place.name ?? 'Belirlenmedi'
  const endName = result.end_point?.name ?? result.preferences?.end_location ??
    (result.preferences?.return_to_start ? result.preferences.start_location : result.stops.at(-1)?.details.place.name) ??
    'Belirlenmedi'
  return <div className="plan-totals">
    <span><MapPin size={15} /> {found} / {requested} durak</span>
    {!!result.preferences?.required_categories?.length && <span>Zorunlu tür: {result.preferences.required_categories.map(category => ({ historic: 'Tarihî yapı', museum: 'Müze', park: 'Park', cafe: 'Kafe', library: 'Kütüphane', coast: 'Sahil', worship: 'İbadet yeri', gallery: 'Galeri' }[category] ?? category)).join(', ')}</span>}
    <span><Clock3 size={15} /> {result.estimated_duration_minutes === null ? 'Toplam süre belirsiz' : `Yaklaşık ${result.estimated_duration_minutes} dk`}</span>
    <span><Ticket size={15} /> {result.estimated_admission_try === null ? 'Toplam ücret bilinmiyor' : `Tahmini giriş ${price(result.estimated_admission_try)}`}</span>
    {result.preferences?.search_area && <span className="route-endpoint">Gezi bölgesi: {result.preferences.search_area}</span>}
    <span className="route-endpoint">Başlangıç: {startName}</span>
    <span className="route-endpoint">Bitiş: {endName}</span>
    {result.missing_stop_count ? (
      <span className="stop-shortfall" role="status">{result.missing_stop_count} durak eksik</span>
    ) : null}
  </div>
}

export function ToolActivity({ runId }: { runId: string }) {
  const [calls, setCalls] = useState<ToolCall[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [decisions, setDecisions] = useState<DecisionTrace[]>([])

  useEffect(() => {
    let current = true
    getRunTrace(runId).then(r => { if (current) setDecisions(r.trace.decisions) }).catch(() => {})
    getToolCalls(runId).then(
      (result) => { if (current) setCalls(result.tool_calls) },
      () => { if (current) setFailed(true) },
    )
    return () => { current = false }
  }, [runId])

  return <details className="disclosure note-panel">
    <summary><Activity size={17} /><span>Planlama araçları</span>{calls && <small>{calls.length} çağrı</small>}<ChevronDown size={16} /></summary>
    {decisions.length > 0 && <ul aria-label="Agent kararları">{decisions.map((decision, index) =>
      <li key={index}>{decision.status === 'rejected' ? 'Reddedildi' : 'Kabul edildi'} · {decision.tool_name ?? 'Aramayı bitir'} · {decision.reason}{decision.rejection_code && ` (${decision.rejection_code})`}</li>
    )}</ul>}
    {failed ? <p className="activity-message"><CircleAlert size={16} /> Araç özeti alınamadı.</p> :
      !calls ? <p className="activity-message" role="status">Araç özeti yükleniyor…</p> :
      calls.length === 0 ? <p className="activity-message">Bu çalışmada araç çağrısı kaydedilmedi.</p> :
      <ul className="tool-list">{calls.map((call, index) => (
        <li key={`${call.started_at}-${index}`}>
          <div><strong>{names[call.tool_name] ?? 'Planlama aracı'}</strong><p>{call.result_summary}</p></div>
          <span className={call.status === 'succeeded' ? 'tool-ok' : 'tool-error'}>
            {call.status === 'succeeded' ? 'Başarılı' : 'Başarısız'} · {call.duration_ms} ms
          </span>
        </li>
      ))}</ul>}
  </details>
}
