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
