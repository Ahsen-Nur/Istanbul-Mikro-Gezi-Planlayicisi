import { Heart, List, X } from 'lucide-react'
import type { Candidate, PlanResult, Preferences } from './api'

export interface SavedPlace { id: string; place: Candidate; workspaceRequested: boolean }
export interface SavedList { id: string; signature: string; title: string; request: string; filters: Preferences | null; result: PlanResult }
export const PLACE_KEY = 'istanbul-mikro-gezi:places'
export const LIST_KEY = 'istanbul-mikro-gezi:lists'
function validPlace(p: Candidate | undefined): boolean {
  return Boolean(p && typeof p.place_id === 'string' && typeof p.name === 'string' && Array.isArray(p.categories)
    && p.source && p.coordinate && Number.isFinite(p.coordinate.latitude) && Number.isFinite(p.coordinate.longitude))
}
export function readSaved<T>(key: string, valid: (item: T) => boolean): T[] {
  try {
    const data: unknown = JSON.parse(localStorage.getItem(key) ?? '[]')
    return Array.isArray(data) ? data.filter(valid) : []
  } catch { return [] }
}
export const readPlaces = () => readSaved<SavedPlace>(PLACE_KEY, x => Boolean(x && typeof x.id === 'string' && validPlace(x.place)))
export const readLists = () => readSaved<SavedList>(LIST_KEY, x => Boolean(x && typeof x.id === 'string' && typeof x.title === 'string' && x.result?.kind === 'locations' && Array.isArray(x.result.candidates) && x.result.candidates.every(validPlace)))
export function listSignature(result: PlanResult, request: string): string {
  return JSON.stringify([request.toLocaleLowerCase('tr-TR').trim(), result.preferences ?? null, result.candidates.map(p => p.place_id).sort()])
}
export function placeResult(place: Candidate, workspaceRequested: boolean): PlanResult {
  return { kind: 'locations', message: `${place.name} · Kaydedilen mekân. Güncel hizmet ve saat bilgileri ayrıca doğrulanmalıdır.`,
    plan_id: null, parent_plan_id: null, run_id: null, status: null, stops: [], candidates: [place],
    requested_result_count: 1, effective_result_limit: 1, missing_result_count: 0,
    assumptions: workspaceRequested ? ['İstenen özellikler henüz doğrulanmadı: priz, Wi-Fi ve bilgisayarla çalışma.'] : [],
    estimated_duration_minutes: null, estimated_admission_try: null, validation: null }
}
function categoryLabel(place: Candidate): string {
  const labels: Record<string, string> = { library: 'Kütüphane', cafe: 'Kafe', park: 'Park', garden: 'Bahçe',
    museum: 'Müze', historic: 'Tarihî yapı', monument: 'Anıt', memorial: 'Anıt', gallery: 'Sanat galerisi', arts_centre: 'Kültür merkezi',
    coast: 'Sahil', beach: 'Sahil', viewpoint: 'Manzara noktası', place_of_worship: 'İbadet yeri' }
  return Array.from(new Set(place.categories.map(c => labels[c.split('=').at(-1) ?? c]).filter(Boolean))).join(', ') || 'Mekân'
}
export default function SavedPlaces({ places, lists, disabled, onPlace, onList, removePlace, removeList }: {
  places: SavedPlace[]; lists: SavedList[]; disabled: boolean;
  onPlace: (item: SavedPlace) => void; onList: (item: SavedList) => void;
  removePlace: (id: string) => void; removeList: (id: string) => void;
}) {
  return <>
    <section className="panel favorites-panel" aria-label="Favori mekânlar">
      <div className="section-heading"><Heart size={20} /><h2>Favori mekânlar</h2></div>
      {!places.length && <p className="favorites-empty">Mekân önerilerindeki kalp ile kaydet.</p>}
      <ul className="favorites-list">{places.map(item => <li key={item.id}>
        <button className="favorite-open" disabled={disabled} onClick={() => onPlace(item)}><strong>{item.place.name}</strong><span>{item.place.address_label} · {categoryLabel(item.place)}</span></button>
        <button className="favorite-remove" disabled={disabled} aria-label={`${item.place.name} mekân favorisini kaldır`} onClick={() => removePlace(item.id)}><X size={16} /></button>
      </li>)}</ul>
    </section>
    <section className="panel favorites-panel" aria-label="Kaydedilen öneri listeleri">
      <div className="section-heading"><List size={20} /><h2>Kaydedilen öneri listeleri</h2></div>
      {!lists.length && <p className="favorites-empty">Bir öneri listesinin tamamını rota oluşturmadan kaydet.</p>}
      <ul className="favorites-list">{lists.map(item => <li key={item.id}>
        <button className="favorite-open" disabled={disabled} onClick={() => onList(item)}><strong>{item.title}</strong><span>{item.result.candidates.length} mekân · Kayıtlı sonuç</span></button>
        <button className="favorite-remove" disabled={disabled} aria-label={`${item.title} listesini kaldır`} onClick={() => removeList(item.id)}><X size={16} /></button>
      </li>)}</ul>
    </section>
  </>
}
