import type { LineString } from 'geojson'

export type Profile = 'foot-walking' | 'cycling-regular' | 'driving-car' | 'wheelchair'

export interface Preferences {
  max_admission_try?: string
  max_total_minutes?: number
  earliest_start?: string
  latest_end?: string
  preferred_categories?: string[]
  start_location?: string
  transport_profile?: Profile
  wheelchair_required?: boolean
}

export interface Candidate {
  place_id: string
  name: string
  address_label: string | null
  coordinate: { latitude: number; longitude: number }
  categories: string[]
  source: { attribution: string; url: string; dataset: string | null }
}

export interface Observation<T> {
  status: 'known' | 'estimated' | 'unknown'
  value: T | null
  source: string | null
  verified_at: string | null
  note: string | null
}

export interface Stop {
  details: {
    place: Candidate
    category: Observation<string>
    visit_minutes: Observation<number>
    admission_fee: Observation<{ amount: string; currency: string }>
    opening_hours: Observation<{ weekday: number; opens: string; closes: string }[]>
  }
  arrival: string
  departure: string
  visit_minutes: number
  inbound_route: {
    distance_m: number
    duration_seconds: number
    geometry: LineString
    source: { attribution: string; url: string }
  } | null
}

export interface PlanResult {
  kind: 'plan' | 'locations' | 'clarification' | 'answer'
  message: string
  plan_id: string | null
  parent_plan_id: string | null
  run_id: string | null
  status: 'ready' | 'partial' | 'failed' | null
  stops: Stop[]
  candidates: Candidate[]
  assumptions: string[]
  estimated_duration_minutes: number | null
  estimated_admission_try: string | null
  validation: {
    findings: { code: string; message: string; stop_index: number | null }[]
  } | null
}

export interface ToolCall {
  tool_name: string
  status: 'succeeded' | 'failed'
  started_at: string
  duration_ms: number
  result_summary: string
}

export class ApiError extends Error {
  constructor(message: string, readonly unavailable = false) {
    super(message)
  }
}

async function request<T>(path: string, payload?: object): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api/v1${path}`, {
      method: payload ? 'POST' : 'GET',
      headers: payload ? { 'Content-Type': 'application/json' } : undefined,
      body: payload ? JSON.stringify(payload) : undefined,
      signal: AbortSignal.timeout(135_000),
    })
  } catch (error) {
    throw new ApiError(
      error instanceof DOMException && error.name === 'TimeoutError'
        ? 'İstek zamanında tamamlanamadı. Lütfen tekrar dene.'
        : 'Sunucuya bağlanılamadı. Geliştirme sunucusunun açık olduğunu kontrol et.',
      true,
    )
  }
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const unavailable = response.status >= 500
    const fallback = unavailable ? 'Sunucu şu anda yanıt veremiyor.' : 'İstek tamamlanamadı.'
    throw new ApiError(typeof data?.error?.message === 'string' ? data.error.message : fallback, unavailable)
  }
  if (data === null) throw new ApiError('Sunucudan geçerli bir yanıt alınamadı.', true)
  return data
}

export function createPlan(message: string, preferences: Preferences) {
  return request<PlanResult>('/plans', {
    message,
    ...(Object.keys(preferences).length ? { preferences } : {}),
  })
}

export function revisePlan(id: string, feedback: string, preferences?: Preferences) {
  return request<PlanResult>(`/plans/${encodeURIComponent(id)}/revisions`, {
    feedback, ...(preferences ? { preferences } : {}),
  })
}

export function getToolCalls(id: string) {
  return request<{ tool_calls: ToolCall[] }>(`/agent-runs/${encodeURIComponent(id)}/tool-calls`)
}

export function getPlan(id: string) {
  return request<PlanResult>(`/plans/${encodeURIComponent(id)}`)
}
