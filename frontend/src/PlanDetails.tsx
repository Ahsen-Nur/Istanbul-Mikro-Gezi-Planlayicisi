import { Activity, ChevronDown, CircleAlert, Clock3, Info, MapPin, Ticket } from 'lucide-react'
import { useEffect, useState } from 'react'
import { getToolCalls, getRunTrace, type Candidate, type DecisionTrace, type PlanResult, type Stop, type ToolCall } from './api'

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
              {contextualFacts.map(([label, fact]) =>
                <span className="unknown" key={label}>{label}: {fact?.status === 'known' && fact.source ? (fact.value ? 'Kaynakta var' : 'Kaynakta yok') : 'Doğrulanmadı'}</span>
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
          {(fee.source || details.opening_hours.source) && (
            <details className="stop-sources">
              <summary>Veri kaynakları</summary>
              {([
                ['Giriş ücreti', fee],
                ['Çalışma saatleri', details.opening_hours],
              ] as const).map(([label, observation]) => observation.source && (
                <p key={label}>
                  {label} · {observation.source}
                  {observation.verified_at && ` · Son doğrulama ${new Intl.DateTimeFormat('tr-TR', {
                    timeZone: 'Europe/Istanbul', dateStyle: 'medium',
                  }).format(new Date(observation.verified_at))}`}
                </p>
              ))}
            </details>
          )}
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
