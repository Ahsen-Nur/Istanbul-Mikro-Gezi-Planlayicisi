import { StrictMode, useRef, useState, type FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import { ArrowUpRight, CircleAlert, Compass, Heart, Map as MapIcon, MapPin, MessageCircle, Pencil, Route, Search } from 'lucide-react'
import '@fontsource-variable/manrope'
import '@fontsource-variable/playfair-display'
import './styles.css'
import { ApiError, createPlan, getPlan, revisePlan, type Candidate, type PlanResult, type Preferences, type Stop } from './api'
import FavoriteRoutes, { readFavorites, storeFavorites, type Favorite } from './FavoriteRoutes'
import PlanForm from './PlanForm'
import { PlanNotes, PlanTotals, StopList, ToolActivity } from './PlanDetails'
import RouteMap from './RouteMap'
import InspirationGrid from './InspirationGrid'

const NO_STOPS: Stop[] = []
const NO_CANDIDATES: Candidate[] = []

function App() {
  const [result, setResult] = useState<PlanResult | null>(null)
  const [clarification, setClarification] = useState<PlanResult | null>(null)
  const [pending, setPending] = useState<'plan' | 'revision' | 'favorite' | null>(null)
  const [favorites, setFavorites] = useState(readFavorites)
  const [error, setError] = useState<ApiError | null>(null)
  const [selected, setSelected] = useState<number | null>(null)
  const [feedback, setFeedback] = useState('')
  const [answer, setAnswer] = useState('')
  const request = useRef<{ message: string; preferences: Preferences } | null>(null)
  const followUpContext = useRef<'plan' | 'revision'>('plan')
  const resultSection = useRef<HTMLElement>(null)

  async function run(mode: 'plan' | 'revision' | 'favorite', operation: () => Promise<PlanResult>) {
    setPending(mode)
    setError(null)
    try {
      const response = await operation()
      if (response.kind === 'clarification') {
        followUpContext.current = mode === 'revision' ? 'revision' : 'plan'
        setClarification(response)
        setAnswer('')
        setSelected(null)
        if (mode === 'plan') setResult(null)
      } else {
        setResult(response)
        setClarification(null)
        setSelected(null)
        setFeedback('')
      }
    } catch (cause) {
      if (mode === 'plan') {
        setResult(null)
        setSelected(null)
        setFeedback('')
      }
      setError(cause instanceof ApiError ? cause : new ApiError('İstek tamamlanamadı. Tekrar dene.'))
    } finally {
      setPending(null)
      // Mobile users submit above the workspace. Desktop users can keep both panels visible.
      if (window.matchMedia('(max-width: 840px)').matches) {
        requestAnimationFrame(() => resultSection.current?.scrollIntoView({ block: 'start' }))
      }
    }
  }

  function updateFavorites(next: Favorite[]) {
    try {
      storeFavorites(next)
      setFavorites(next)
    } catch {
      setError(new ApiError('Tarayıcı favori listesini kaydedemedi.'))
    }
  }

  function removeFavorite(id: string) {
    updateFavorites(favorites.filter((item) => item.id !== id))
  }

  function toggleFavorite() {
    const id = result?.plan_id
    const first = result?.stops[0]
    if (!id || !first) return
    if (favorites.some((item) => item.id === id)) {
      removeFavorite(id)
      return
    }
    updateFavorites([{ id, title: first.details.place.name, count: result.stops.length }, ...favorites])
  }

  function submitPlan(message: string, preferences: Preferences) {
    request.current = { message, preferences }
    setClarification(null)
    void run('plan', () => createPlan(message, preferences))
  }

  function submitRevision(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const id = result?.plan_id
    if (id && feedback.trim()) void run('revision', () => revisePlan(id, feedback.trim()))
  }

  function clarify(supplement: string, location?: string) {
    if (!supplement.trim()) return
    const locationPreferences: Preferences = {}
    if (location) {
      const field = clarification?.clarification_field ?? 'start_location'
      locationPreferences[field] = location
    }
    if (followUpContext.current === 'revision' && result?.plan_id) {
      const id = result.plan_id
      void run('revision', () => revisePlan(
        id, `${feedback.trim().slice(0, 2000)}\nEk bilgi: ${supplement}`,
        Object.keys(locationPreferences).length ? locationPreferences : undefined,
      ))
    } else if (request.current) {
      const { message, preferences } = request.current
      submitPlan(`${message.slice(0, 2000)}\nEk bilgi: ${supplement}`, {
        ...preferences, ...locationPreferences,
      })
    }
  }

  const stops = result?.stops ?? NO_STOPS
  const candidates = result?.candidates ?? NO_CANDIDATES
  const mapCandidates = clarification?.candidates.length && !stops.length ? clarification.candidates : candidates
  const status = result?.status
  const statusLabel = status === 'ready' ? 'Plan hazır' : status === 'partial' ? 'Taslak plan' : 'Plan oluşturulamadı'
  const isFavorite = favorites.some((item) => item.id === result?.plan_id)

  return (
    <>
      <header className="site-header">
        <div className="shell header-inner">
          <a className="brand" href="#"><span className="brand-mark"><Compass size={25} strokeWidth={1.75} /></span>
            <span>İstanbul <strong>Mikro Gezi</strong></span>
          </a>
          <nav aria-label="Ana menü"><a href="#planla">Planla</a><a href="#rota">Gezi rotası</a><a href="#rotalarim">Rotalarım</a><a href="#favoriler">Favoriler</a></nav>
        </div>
      </header>
      <main className="shell">
        <section className="hero" aria-labelledby="page-title">
          <div className="hero-content">
            <span className="hero-location"><MapPin size={15} /> İSTANBUL</span>
            <h1 id="page-title">İstanbul Mikro<br />Gezi Planlayıcısı</h1>
            <p>Nereye gitmek istediğini yaz. Durakları ve rotayı birlikte keşfet.</p>
            <a className="hero-action" href="#planla">Rotanı oluştur <ArrowUpRight size={17} /></a>
          </div>
        </section>
        <section className="principles" aria-label="İstanbul Mikro özellikleri">
          <div><span className="principle-number">01</span><strong>Sokağın ritmine sadık</strong><p>Gerçek rota geometrisi ve yürüyüş süreleri.</p></div>
          <div><span className="principle-number">02</span><strong>Sadece ne istediğini yaz</strong><p>Doğal dilde anlat, agent senin için planlasın.</p></div>
          <div><span className="principle-number">03</span><strong>Doğrulanmış ve dürüst bilgi</strong><p>Tahmini ve bilinmeyen alanlar açıkça etiketlenir.</p></div>
        </section>
        <InspirationGrid />
        <div className="workspace">
          <div className="planner-column">
            <PlanForm disabled={pending !== null} onPlan={submitPlan} />
            <FavoriteRoutes favorites={favorites} activeId={result?.plan_id ?? null} disabled={pending !== null}
              onOpen={(id) => { void run('favorite', () => getPlan(id)) }} onRemove={removeFavorite} />
          </div>
          <section className="panel results-panel" id="rota" ref={resultSection} aria-labelledby="route-title" aria-busy={pending !== null}>
            <div className="section-heading">
              <span className="heading-icon"><MapIcon size={21} /></span>
              <div><h2 id="route-title">Gezi rotası</h2><p>Durakların ve haritan bir arada.</p></div>
              {status && <span className={`result-status ${status}`}>{statusLabel}</span>}
            </div>
            {pending && <div className="notice loading" role="status"><span className="spinner" />
              {pending === 'favorite' ? 'Favori rota açılıyor…' : pending === 'revision'
                ? 'Gezi planın güncelleniyor…' : 'İsteğin değerlendiriliyor ve uygun duraklar aranıyor…'}
            </div>}
            {error && <div className="notice error" role="alert"><CircleAlert size={21} />
              <div><strong>{error.unavailable ? 'Servis kullanılamıyor' : 'İstek tamamlanamadı'}</strong><p>{error.message}</p></div>
            </div>}
            {clarification && <div className="notice clarification">
              <MessageCircle size={22} />
              <div>
                <strong>Bir bilgiye daha ihtiyacımız var</strong>
                <p>{clarification.message}</p>
                {clarification.candidates.length > 0 && <ul className="candidate-options">
                  {clarification.candidates.map((candidate) => <li key={candidate.place_id}>
                    <button type="button" className="outline" disabled={pending !== null}
                      onClick={() => clarify(candidate.address_label ?? candidate.name, candidate.address_label ?? candidate.name)}>
                      {candidate.address_label ?? candidate.name}
                    </button>
                  </li>)}
                </ul>}
                <form onSubmit={(event) => { event.preventDefault(); clarify(answer) }}>
                  <label htmlFor="clarification-answer">Yanıtın</label>
                  <input id="clarification-answer" maxLength={500} required value={answer}
                    onChange={(event) => setAnswer(event.target.value)} disabled={pending !== null} />
                  <button type="submit" className="outline" disabled={pending !== null}>Yanıtla</button>
                </form>
              </div>
            </div>}
            {result && <div className={`result-message ${status === 'failed' ? 'failed' : ''}`} role="status">{result.message}</div>}
            {result && <PlanTotals result={result} />}
            {result?.kind === 'plan' && result.plan_id && stops.length > 0 && (
              <button type="button" className="outline favorite-action" disabled={pending !== null}
                aria-pressed={isFavorite} onClick={toggleFavorite}>
                <Heart size={16} fill={isFavorite ? 'currentColor' : 'none'} />
                {isFavorite ? 'Favoriden çıkar' : 'Favoriye ekle'}
              </button>
            )}
            <RouteMap
              stops={stops} candidates={mapCandidates}
              startPoint={result?.start_point} endPoint={result?.end_point}
              endingRoute={result?.ending_route}
              selected={selected} onSelect={setSelected}
            />
            {!result && !clarification && !pending && !error && (
              <div className="empty-state"><span className="empty-icon"><Route size={23} /></span>
                <div><strong>Rotan burada görünecek</strong><p>Gezini planladığında durakları harita üzerinde görebilirsin.</p></div>
              </div>
            )}
            {stops.length > 0 && <StopList stops={stops} selected={selected} onSelect={setSelected} />}
            {result?.kind === 'locations' && (candidates.length ? (
              <ol className="stop-list" aria-label="Mekân adayları">
                {candidates.map((candidate, index) => <li key={candidate.place_id}>
                  <button type="button" className="stop-card" aria-pressed={selected === index} onClick={() => setSelected(index)}>
                    <span className="stop-index">{index + 1}</span><span className="stop-body">
                      <strong>{candidate.name}</strong><span className="stop-address">{candidate.address_label}</span>
                    </span>
                  </button>
                </li>)}
              </ol>
            ) : <div className="empty-state"><Search size={22} /><span>Başka bir mekân adı veya semt deneyebilirsin.</span></div>)}
            {result && <PlanNotes result={result} />}
            {result?.run_id && <ToolActivity key={result.run_id} runId={result.run_id} />}
            {result?.kind === 'plan' && result.plan_id && (
              <form className="revision" onSubmit={submitRevision}>
                <label htmlFor="feedback"><Pencil size={16} /> Planı değiştir</label>
                <textarea id="feedback" rows={2} required maxLength={3000}
                  placeholder="Örn. Son durağı sahile yakın bir yerle değiştir."
                  value={feedback} onChange={(event) => setFeedback(event.target.value)} disabled={pending !== null} />
                <button type="submit" className="outline" disabled={pending !== null}>Planı güncelle</button>
              </form>
            )}
          </section>
        </div>
      </main>
    </>
  )
}

const root = document.getElementById('root')
if (!root) throw new Error('React kök öğesi bulunamadı.')
createRoot(root).render(<StrictMode><App /></StrictMode>)
