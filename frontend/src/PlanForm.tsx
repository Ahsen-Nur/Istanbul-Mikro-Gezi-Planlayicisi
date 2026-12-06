import { useState, type FormEvent } from 'react'
import { ChevronDown, Landmark, Leaf, MapPin, SlidersHorizontal, Sparkles, Waves } from 'lucide-react'
import type { Preferences, Profile } from './api'

const examples = [
  { label: 'Sakin yürüyüş', text: 'İstanbul’da iki saatlik sakin bir yürüyüş planla.', icon: Leaf },
  { label: 'Tarih ve kültür', text: 'İstanbul’da bir müze ve bir tarihî yapı içeren kısa bir gezi planla.', icon: Landmark },
  { label: 'Sahil gezisi', text: 'İstanbul’da sahil boyunca yürüyerek gezebileceğim en az üç durak öner ve rota oluştur.', icon: Waves },
]

function readPreferences(form: FormData): Preferences {
  const text = (key: string) => String(form.get(key) ?? '').trim()
  const preferences: Preferences = {}
  const categories = text('categories').split(',').map((item) => item.trim()).filter(Boolean)
  if (text('budget')) preferences.max_admission_try = text('budget')
  if (text('duration')) preferences.max_total_minutes = Number(text('duration'))
  if (text('start-date')) preferences.earliest_start = `${text('start-date')}:00+03:00`
  if (text('end-date')) preferences.latest_end = `${text('end-date')}:00+03:00`
  if (categories.length) preferences.preferred_categories = categories
  if (text('search-area')) preferences.search_area = text('search-area')
  if (text('origin')) preferences.start_location = text('origin')
  if (text('destination')) preferences.end_location = text('destination')
  if (form.has('return-to-start')) preferences.return_to_start = true
  if (text('stop-count')) preferences.target_stop_count = Number(text('stop-count'))
  if (text('transport')) preferences.transport_profile = text('transport') as Profile
  if (form.has('accessible')) preferences.wheelchair_required = true
  return preferences
}

interface Props {
  disabled: boolean
  onPlan: (message: string, preferences: Preferences) => void
}

export default function PlanForm({ disabled, onPlan }: Props) {
  const [message, setMessage] = useState('')
  const [issue, setIssue] = useState('')

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!message.trim()) {
      setIssue('Gezi isteğini yaz.')
      return
    }
    const preferences = readPreferences(new FormData(event.currentTarget))
    if (preferences.return_to_start && !preferences.start_location) {
      setIssue('Başlangıç noktasına dönmek için başlangıç konumunu belirt.')
      return
    }
    if (preferences.return_to_start && preferences.end_location) {
      setIssue('Bitiş noktası veya başlangıca dönüş seçeneklerinden yalnızca birini seç.')
      return
    }
    if (preferences.earliest_start && preferences.latest_end && preferences.earliest_start >= preferences.latest_end) {
      setIssue('Bitiş zamanı başlangıçtan sonra olmalı.')
      return
    }
    if (preferences.preferred_categories?.some((category) => category.length > 200) ||
        (preferences.preferred_categories?.length ?? 0) > 20) {
      setIssue('En fazla 20 ilgi alanı gir. Her biri en fazla 200 karakter olabilir.')
      return
    }
    setIssue('')
    onPlan(message.trim(), preferences)
  }

  return (
    <section className="panel planner-panel" id="planla" aria-labelledby="form-title">
      <div className="section-heading">
        <span className="heading-icon"><Sparkles size={21} /></span>
        <div><h2 id="form-title">Gezini planla</h2><p>Aklındaki geziyi kendi cümlelerinle anlat.</p></div>
      </div>
      <form onSubmit={submit}>
        <fieldset disabled={disabled}>
          <label className="field-label" htmlFor="trip-request">Nasıl bir gezi istiyorsun?</label>
          <div className="prompt-box">
            <textarea
              id="trip-request" maxLength={3000} value={message} required
              placeholder="Örn. İki saatim var. Bulunduğum semtte yürüyerek gezebileceğim sakin yerler öner."
              onChange={(event) => { setMessage(event.target.value); setIssue('') }}
            />
            <span className="character-count">{message.length} / 3000</span>
          </div>
          <div className="suggestions" aria-label="Örnek gezi istekleri">
            {examples.map(({ label, text, icon: Icon }) => (
              <button key={label} type="button" className="suggestion" onClick={() => { setMessage(text); setIssue('') }}>
                <Icon size={15} /> {label}
              </button>
            ))}
          </div>
          <details className="disclosure preferences">
            <summary><SlidersHorizontal size={18} /><span>Gezi tercihleri</span><small>İsteğe bağlı</small><ChevronDown size={17} /></summary>
            <div className="fields">
              <label>Durak sayısı
                <select name="stop-count" defaultValue="">
                  <option value="">İsteğimden belirle (belirtilmezse 5)</option>
                  {[3, 4, 5, 6, 7, 8].map((count) => <option key={count} value={count}>{count} durak</option>)}
                </select>
              </label>
              <label>Giriş bütçesi (₺)<input type="number" name="budget" min="0" max="9999999999.99" step="0.01" placeholder="300" /></label>
              <label>Toplam süre (dk)<input type="number" name="duration" min="1" max="1440" step="1" placeholder="120" /></label>
              <label>Başlangıç tarihi ve saati<input type="datetime-local" name="start-date" /></label>
              <label>En geç bitiş<input type="datetime-local" name="end-date" /></label>
              <label className="wide">İlgi alanları<input name="categories" maxLength={400} placeholder="Müze, park, sahil" /></label>
              <label className="wide">Gezi bölgesi<input name="search-area" maxLength={200} placeholder="Ümraniye, Kadıköy, Karaköy" /></label>
              <label className="wide">Başlangıç noktası<input name="origin" maxLength={200} placeholder="Semt, iskele veya açık adres" /></label>
              <label className="wide">İsteğe bağlı bitiş noktası<input name="destination" maxLength={200} placeholder="Belirtmezsen son durakta biter" /></label>
              <label className="checkbox wide"><input type="checkbox" name="return-to-start" /> Başlangıç noktasına geri dön</label>
              <label className="wide"><span id="transport-label">Ulaşım</span><select
                name="transport" defaultValue="" aria-labelledby="transport-label">
                <option value="">Tercih belirtme</option>
                <option value="foot-walking">Yürüyüş</option>
                <option value="cycling-regular">Bisiklet</option>
                <option value="driving-car">Otomobil</option>
                <option value="wheelchair">Tekerlekli sandalye rotası</option>
              </select></label>
              <label className="checkbox wide"><input type="checkbox" name="accessible" /> Tekerlekli sandalye erişimi gerekli</label>
              <p className="field-hint wide">Tarih ve saatler İstanbul saatine göre değerlendirilir.</p>
            </div>
          </details>
          {issue && <p className="field-error" role="alert">{issue}</p>}
          <button className="primary plan-button" type="submit">
            {disabled ? <span className="spinner" /> : <MapPin size={18} />}
            {disabled ? 'Plan hazırlanıyor…' : 'Gezi planı oluştur'}
          </button>
        </fieldset>
      </form>
    </section>
  )
}
