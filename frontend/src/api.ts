export interface Listing {
  id: number
  seller_id: number
  title: string
  description: string
  price_cents: number
  stock: number
  version: number
  status: string
}

async function get<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal })
  if (!response.ok) throw new Error(`Request failed (${response.status}).`)
  return response.json() as Promise<T>
}

export const getListings = (signal: AbortSignal) => get<Listing[]>('/api/v1/listings', signal)
export const getHealth = (signal: AbortSignal) => get<{ status: string }>('/health', signal)

export interface HumanSession {
  user: { id: number; name: string; username: string; role: string }
  csrf_token: string
  mfa_required: boolean
  enrollment_required: boolean
  expires_at: string
  idle_expires_at: string
  step_up_expires_at: string | null
}

export interface SecurityNotice {
  id: number
  message: string
  listing_id: number | null
  created_at: string
}

export const getNotices = (signal: AbortSignal) => get<SecurityNotice[]>('/api/v1/auth/notices', signal)

export class AuthRequestError extends Error {
  constructor(message: string, public status: number) { super(message) }
}

export async function currentSession(signal: AbortSignal): Promise<HumanSession | null> {
  const response = await fetch('/api/v1/auth/me', { signal, credentials: 'same-origin' })
  if (response.status === 401) return null
  if (!response.ok) throw new Error('Account service unavailable. Please try again.')
  return response.json() as Promise<HumanSession>
}

export async function authCall<T>(path: string, body?: object, csrf?: string): Promise<T> {
  const response = await fetch(`/api/v1/auth/${path}`, {
    method: 'POST', credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...(csrf ? { 'X-CSRF-Token': csrf } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!response.ok) {
    const failure = await response.json().catch(() => ({})) as { detail?: unknown }
    throw new AuthRequestError(typeof failure.detail === 'string' ? failure.detail : 'Please check your input and try again.', response.status)
  }
  return response.status === 204 ? undefined as T : response.json() as Promise<T>
}
