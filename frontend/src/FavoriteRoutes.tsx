import { Heart, X } from 'lucide-react'
import type { PlanResult } from './api'

export interface Favorite {
  id: string
  title: string
  count: number
  area?: string | null
  stops?: string[]
  durationMinutes?: number | null
  isRevision?: boolean
  workspaceRequested?: boolean
}

const STORAGE_KEY = 'istanbul-mikro-gezi:favorites'

export function dedupeFavorites(items: Favorite[]): Favorite[] {
  const byId = new Map<string, Favorite>()
  for (const item of items) {
    const existing = byId.get(item.id)
    if (!existing) {
      byId.set(item.id, item)
    } else {
      byId.set(item.id, {
        ...existing,
        ...item,
        stops: item.stops?.length ? item.stops : existing.stops,
        area: item.area ?? existing.area,
        durationMinutes: item.durationMinutes ?? existing.durationMinutes,
        isRevision: item.isRevision ?? existing.isRevision,
        workspaceRequested: Boolean(item.workspaceRequested || existing.workspaceRequested),
      })
    }
  }
  return Array.from(byId.values())
}

export function buildFavorite(result: PlanResult, workspaceRequested = false): Favorite | null {
  const first = result.stops[0]
  if (!result.plan_id || !first) return null
  const area = result.preferences?.search_area?.trim() || null
  return {
    id: result.plan_id,
    title: first.details.place.name,
    count: result.stops.length,
    area,
    stops: result.stops.map((stop) => stop.details.place.name),
    durationMinutes: result.estimated_duration_minutes,
    isRevision: Boolean(result.parent_plan_id),
    workspaceRequested,
  }
}

export function readFavorites(): Favorite[] {
  try {
    const data = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '[]') as unknown
    if (!Array.isArray(data)) return []
    const valid = data.filter((item): item is Favorite =>
      typeof item?.id === 'string' && typeof item?.title === 'string' && typeof item?.count === 'number')
    return dedupeFavorites(valid)
  } catch {
    return []
  }
}

export function storeFavorites(favorites: Favorite[]) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(dedupeFavorites(favorites)))
}

function normalizeTitle(value: string) {
  return value.toLocaleLowerCase('tr-TR').trim()
}

function distinguishingStop(item: Favorite, peers: Favorite[]): string | null {
  const stops = item.stops ?? []
  if (stops.length < 2) return null
  for (let i = 1; i < stops.length; i += 1) {
    const candidate = stops[i]
    if (peers.some((peer) => (peer.stops?.[i] ?? '') !== candidate)) {
      return `${i + 1}. ${candidate}`
    }
  }
  return `→ ${stops[stops.length - 1]}`
}

function shortFavoriteId(item: Favorite, peers: Favorite[]): string {
  let length = Math.min(4, item.id.length)
  while (length < item.id.length && peers.some(peer => peer.id.slice(0, length) === item.id.slice(0, length))) length += 1
  return item.id.slice(0, length)
}

function favoriteSubtitle(item: Favorite, peers: Favorite[]): { subtitle: string; distinguisher: string | null } {
  const parts: string[] = [`${item.count} durak`]
  const details: string[] = []
  const duplicateTitle = peers.length > 0

  if (item.area && normalizeTitle(item.area) !== normalizeTitle(item.title)) {
    details.push(item.area)
  }
  if (duplicateTitle && item.isRevision) {
    details.push('Revizyon')
  }
  if (duplicateTitle) {
    const diff = distinguishingStop(item, peers)
    if (diff) {
      details.push(diff)
    } else {
      details.push(`#${shortFavoriteId(item, peers)}`)
    }
  } else if (item.stops && item.stops.length > 1) {
    details.push(`→ ${item.stops[item.stops.length - 1]}`)
  }
  if (typeof item.durationMinutes === 'number') {
    details.push(`${item.durationMinutes} dk`)
  }
  if (duplicateTitle && peers.some((peer) =>
    peer.isRevision === item.isRevision &&
    (peer.stops ?? []).join('|') === (item.stops ?? []).join('|') &&
    peer.durationMinutes === item.durationMinutes,
  )) {
    details.push(`#${shortFavoriteId(item, peers)}`)
  }

  return {
    subtitle: [...parts, ...details].join(' · '),
    distinguisher: duplicateTitle ? details.join(', ') || `#${shortFavoriteId(item, peers)}` : null,
  }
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
          {favorites.map((item) => {
            const peers = favorites.filter(
              (other) => other.id !== item.id && normalizeTitle(other.title) === normalizeTitle(item.title),
            )
            const { subtitle, distinguisher } = favoriteSubtitle(item, peers)
            const removeLabel = distinguisher
              ? `${item.title} (${distinguisher}) favorisini kaldır`
              : `${item.title} favorisini kaldır`
            return (
              <li key={item.id}>
                <button type="button" className="favorite-open" disabled={disabled}
                  aria-current={activeId === item.id || undefined} onClick={() => onOpen(item.id)}>
                  <strong>{item.title}</strong><span>{subtitle}</span>
                </button>
                <button type="button" className="favorite-remove" disabled={disabled}
                  aria-label={removeLabel} onClick={() => onRemove(item.id)}><X size={16} /></button>
              </li>
            )
          })}
        </ul>}
    </section>
  )
}
