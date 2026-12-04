import { Activity, ChevronDown, CircleAlert, Clock3, Info, MapPin, Ticket } from 'lucide-react'
import { useEffect, useState } from 'react'
import { getToolCalls, type PlanResult, type Stop, type ToolCall } from './api'

const names: Record<string, string> = {
  search_places: 'Mekân arama',
  geocode_location: 'Konum çözümleme',
  get_place_details: 'Mekân bilgisi',
  get_route: 'Rota hesaplama',
  validate_itinerary: 'Planı doğrulama',
  find_alternatives: 'Alternatif arama',
}

function price(amount: string, currency = 'TRY') {
  return new Intl.NumberFormat('tr-TR', { style: 'currency', currency }).format(Number(amount))
}

function arrivalTime(value: string) {
  return new Intl.DateTimeFormat('tr-TR', { timeZone: 'Europe/Istanbul', hour: '2-digit', minute: '2-digit' }).format(new Date(value))
}

export function StopList({ stops, selected, onSelect }: {
  stops: Stop[]
  selected: number | null
  onSelect: (index: number) => void
}) {
  return <ol className="stop-list" aria-label="Gezi durakları">
    {stops.map((stop, index) => {
      const { details } = stop
      const fee = details.admission_fee
      const feeValue = fee.status === 'unknown' ? null : fee.value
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
              {details.opening_hours.status === 'unknown' && <span className="unknown">Çalışma saatleri bilinmiyor</span>}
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

export function PlanNotes({ result }: { result: PlanResult }) {
  const findings = result.validation?.findings ?? []
  if (!findings.length && !result.assumptions.length) return null
  return <details className="disclosure note-panel" open={result.status === 'failed' || undefined}>
    <summary><Info size={17} /><span>Varsayımlar ve doğrulama</span><ChevronDown size={16} /></summary>
    <ul>
      {findings.map((finding, index) => <li key={index}>{finding.stop_index ? `Durak ${finding.stop_index} · ` : ''}{finding.message}</li>)}
      {result.assumptions.map((note, index) => <li key={`note-${index}`}>{note}</li>)}
    </ul>
  </details>
}

export function PlanTotals({ result }: { result: PlanResult }) {
  if (!result.stops.length) return null
  return <div className="plan-totals">
    <span><MapPin size={15} /> {result.stops.length} durak</span>
    <span><Clock3 size={15} /> {result.estimated_duration_minutes === null ? 'Toplam süre belirsiz' : `Yaklaşık ${result.estimated_duration_minutes} dk`}</span>
    <span><Ticket size={15} /> {result.estimated_admission_try === null ? 'Toplam ücret bilinmiyor' : `Tahmini giriş ${price(result.estimated_admission_try)}`}</span>
  </div>
}

export function ToolActivity({ runId }: { runId: string }) {
  const [calls, setCalls] = useState<ToolCall[] | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let current = true
    getToolCalls(runId).then(
      (result) => { if (current) setCalls(result.tool_calls) },
      () => { if (current) setFailed(true) },
    )
    return () => { current = false }
  }, [runId])

  return <details className="disclosure note-panel">
    <summary><Activity size={17} /><span>Planlama araçları</span>{calls && <small>{calls.length} çağrı</small>}<ChevronDown size={16} /></summary>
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
