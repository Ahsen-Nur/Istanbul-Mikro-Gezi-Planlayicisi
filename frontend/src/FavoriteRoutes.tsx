import { Heart, X } from 'lucide-react'

export interface Favorite {
  id: string
  title: string
  count: number
}

const STORAGE_KEY = 'istanbul-mikro-gezi:favorites'

export function readFavorites(): Favorite[] {
  try {
    const data = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '[]') as unknown
    return Array.isArray(data) ? data.filter((item): item is Favorite =>
      typeof item?.id === 'string' && typeof item?.title === 'string' && typeof item?.count === 'number') : []
  } catch {
    return []
  }
}

export function storeFavorites(favorites: Favorite[]) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(favorites))
}

interface Props {
  favorites: Favorite[]
  activeId: string | null
  disabled: boolean
  onOpen: (id: string) => void
  onRemove: (id: string) => void
}

export default function FavoriteRoutes({ favorites, activeId, disabled, onOpen, onRemove }: Props) {
  return (
    <section className="panel favorites-panel" id="rotalarim" aria-labelledby="favorites-title">
      <span id="favoriler" className="anchor-target" aria-hidden="true" />
      <div className="section-heading">
        <span className="heading-icon"><Heart size={20} /></span>
        <h2 id="favorites-title">Favori gezi rotaları</h2>
      </div>
      {favorites.length === 0 ? <p className="favorites-empty">Beğendiğin rotaları kaydet, daha sonra buradan aç.</p> :
        <ul className="favorites-list">
          {favorites.map((item) => <li key={item.id}>
            <button type="button" className="favorite-open" disabled={disabled}
              aria-current={activeId === item.id || undefined} onClick={() => onOpen(item.id)}>
              <strong>{item.title}</strong><span>{item.count} durak</span>
            </button>
            <button type="button" className="favorite-remove" disabled={disabled}
              aria-label={`${item.title} favorisini kaldır`} onClick={() => onRemove(item.id)}><X size={16} /></button>
          </li>)}
        </ul>}
    </section>
  )
}
