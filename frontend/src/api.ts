export interface Listing {
  id: number
  seller_id: number
  title: string
  description: string
  price_cents: number
  stock: number
  version: number
  photo_revision?: number | null
  status: string
  faq: string
}

async function get<T>(url: string, signal: AbortSignal): Promise<T> {
  return decode<T>(await fetch(url, { signal, credentials: 'same-origin', cache: 'no-store' }))
}

export const getListings = (signal: AbortSignal, query = '') => get<Listing[]>(`/api/v1/listings${query ? `?${query}` : ''}`, signal)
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

async function decode<T>(response: Response, protectedRequest = true): Promise<T> {
  if (!response.ok) {
    const failure = await response.json().catch(() => ({})) as { detail?: unknown }
    const message = response.status === 401 && protectedRequest ? 'Your session expired. Please sign in again.'
      : response.status === 429 ? 'Too many requests. Please wait before trying again.'
      : typeof failure.detail === 'string' ? failure.detail
      : response.status === 422 ? 'Please check the fields and try again.'
      : `The request could not be completed (${response.status}). Please refresh and try again.`
    throw new AuthRequestError(message, response.status)
  }
  return response.status === 204 ? undefined as T : response.json() as Promise<T>
}

function humanPath(path: string) {
  const route = decodeURIComponent(path.split('?')[0])
  if (route.includes('..') || route.includes('\\') ||
    (!/^\/(?:listings|seller|negotiations|offers|deals|finance|admin)(?:\/|$)/.test(route) && route !== '/dev/users')) {
    throw new Error('This action is unavailable in the human workspace.')
  }
  return `/api/v1${path}`
}

export const apiRead = <T>(path: string, signal: AbortSignal) => get<T>(humanPath(path), signal)

/** The caller retains the key after uncertain failures; retries never create a new command. */
export async function marketplaceCall<T>(path: string, method: 'POST' | 'PUT' | 'PATCH',
  body: object | undefined, csrf: string, key: string): Promise<T> {
  return decode<T>(await fetch(humanPath(path), {
    method, credentials: 'same-origin', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf, 'Idempotency-Key': key },
    body: body === undefined ? undefined : JSON.stringify(body),
  }))
}

/** Failed commands retain their keys even when another action is attempted in between. */
export function createMarketplaceClient(csrf: string) {
  const pending = new Map<string, string>()
  return async <T>(path: string, method: 'POST' | 'PUT' | 'PATCH', body: object | undefined): Promise<T> => {
    const input = JSON.stringify([path, method, body])
    const key = pending.get(input) || crypto.randomUUID()
    pending.set(input, key)
    const result = await marketplaceCall<T>(path, method, body, csrf, key)
    pending.delete(input)
    return result
  }
}

export interface Negotiation {
  id: number; buyer_id: number; seller_id: number; listing_id: number; state: string
  seller_taken_over: boolean; created_at: string
}
export interface ChatMessage { id: number; author: string; content: string; created_at: string }
/** Upload receipt only: the API never returns the image, its description or the agent's facts. */
export interface SellerImage { id: number; listing_id: number; listing_version: number; mime: string; size_bytes: number; sha256: string; status: 'ok' | 'quarantined'; created_at: string }
export interface Offer {
  id: number; negotiation_id: number; listing_ids: number[]; price_cents: number
  shipping: string; status: string; listing_versions: Record<string, number>; rule_versions: Record<string, number>
}
export interface Hold { id: number; offer_id: number; expires_at: string; status: string; expired: boolean }
export interface Rules { listing_id: number; reserve_cents: number; max_discount_percent: number; free_shipping: boolean; allow_bundles: boolean; version: number }
export interface Deal {
  id: number; offer_id: number; price_cents: number; status: string; payment_status: string
  finance_required: boolean; finance_approved_by: number | null
  terms: { buyer_id?: number; seller_id?: number; shipping?: string; listing_ids?: number[]
    items?: { id: number; title: string; list_price_cents: number }[]
    listing_versions?: Record<string, number>; rule_versions?: Record<string, number> }
  created_at: string
}
export interface Refund { id: number; deal_id: number; reason: string; status: string; approved_by: number | null; created_at: string }
export interface Proposal { id: number; listing_id: number; listing_version: number; changes: { description?: string; faq?: string }; status: string; created_at: string }
export interface PauseState { agent_paused: boolean; retrieval_paused: boolean; scopes: { scope: string; paused: boolean }[] }
export interface AuditEntry { id: number; kind: string; details: Record<string, unknown>; previous_hash: string; entry_hash: string; created_at: string }
export interface AuditReport { valid: boolean; entries: number; head: string }

export async function currentSession(signal: AbortSignal): Promise<HumanSession | null> {
  const response = await fetch('/api/v1/auth/me', { signal, credentials: 'same-origin', cache: 'no-store' })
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
  return decode<T>(response, false)
}
