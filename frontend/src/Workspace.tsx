import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { OrderProgress } from './OrderProgress'
import { apiRead, AuthRequestError, createMarketplaceClient, type AuditEntry, type AuditReport, type SellerImage, type ChatMessage,
  type Deal, type Hold, type HumanSession, type Listing, type Negotiation, type Offer, type PauseState,
  type Proposal, type Refund, type Rules } from './api'

const PAGE = 20
const currency = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })
export const money = (cents: number) => currency.format(cents / 100)
const date = (value: string) => new Date(value).toLocaleString()
const labels: Record<string, string> = { qa: 'Questions & answers', negotiating: 'Negotiating', offer_open: 'Offer available',
  closing: 'Awaiting completion', finance_pending: 'Finance review', ready_for_acceptance: 'Approved · awaiting completion',
  payment_pending: 'Payment pending', completed: 'Completed', escalated: 'Seller review', cancelled: 'Cancelled',
  open: 'Open', confirmed: 'Confirmed', accepted: 'Accepted', rejected: 'Rejected', superseded: 'Replaced',
  refunded: 'Refunded', active: 'Active', sold: 'Sold out', archived: 'Archived', pending: 'Pending', approved: 'Approved',
  image_outdated: 'Outdated; upload again', image_shared: 'Shared as description', image_held: 'Held for review',
  buyer: 'Buyer', seller: 'Seller', standard: 'Standard', free: 'Free', awaiting_delivery: 'Awaiting delivery' }
const title = (value: string) => labels[value] || value.replaceAll('_', ' ')
function Badge({ value }: { value: string }) { return <span className={`badge badge-${value}`}>{title(value)}</span> }
function Empty({ children }: { children: ReactNode }) { return <p className="empty-state">{children}</p> }

function useResource<T>(path: string | null, revision: number, expired: () => void, pollMs = 0) {
  const key = `${path}:${revision}`
  const [state, setState] = useState<{ key: string; data: T | null; error: string; loading: boolean }>({ key: '', data: null, error: '', loading: true })
  useEffect(() => {
    const controller = new AbortController()
    if (!path) { setState({ key, data: null, error: '', loading: false }); return }
    setState({ key, data: null, error: '', loading: true })
    let fetching = false
    const load = () => {
      if (fetching || controller.signal.aborted) return
      fetching = true
      return apiRead<T>(path, controller.signal).then(data => {
        if (!controller.signal.aborted) setState({ key, data, error: '', loading: false })
      }).catch((error: unknown) => {
        if (controller.signal.aborted) return
        if (error instanceof AuthRequestError && error.status === 401) expired()
        setState({ key, data: null, error: error instanceof Error ? error.message : 'Could not load this page.', loading: false })
      }).finally(() => { fetching = false })
    }
    void load()
    const timer = pollMs ? window.setInterval(() => { if (!document.hidden) void load() }, pollMs) : undefined
    return () => { controller.abort(); if (timer !== undefined) clearInterval(timer) }
  }, [path, key, expired, pollMs])
  return state.key === key ? state : { key, data: null, error: '', loading: Boolean(path) }
}

function ResourceState({ resource, children }: { resource: { loading: boolean; error: string }; children: ReactNode }) {
  return resource.loading ? <p role="status" className="loading-inline">Loading…</p>
    : resource.error ? <p role="alert" className="error-note">{resource.error} Use Refresh workspace to try again.</p> : <>{children}</>
}

function Pager({ page, count, setPage, messages = false }: { page: number; count: number; setPage: (page: number) => void; messages?: boolean }) {
  return <nav className="pager" aria-label="Pagination">
    <button type="button" className="secondary" disabled={page === 0} onClick={() => setPage(page - 1)}>{messages ? 'Newer messages' : 'Previous'}</button>
    <span>Page {page + 1}</span>
    <button type="button" className="secondary" disabled={count < PAGE} onClick={() => setPage(page + 1)}>{messages ? 'Older messages' : 'Next'}</button>
  </nav>
}
const paged = (path: string, page: number) => `${path}${path.includes('?') ? '&' : '?'}limit=${PAGE}&offset=${page * PAGE}`

function cents(form: FormData, field: string) {
  const raw = String(form.get(field) || '').trim()
  if (!/^\d+(\.\d{1,2})?$/.test(raw)) throw new Error('Use a positive amount with up to two decimal places.')
  const [whole, fraction = ''] = raw.split('.')
  const result = Number(whole) * 100 + Number(fraction.padEnd(2, '0'))
  if (!Number.isSafeInteger(result) || result > 2147483647) throw new Error('This amount is too large.')
  return result
}

type Run = <T>(path: string, method: 'POST' | 'PUT' | 'PATCH', body: object | undefined, success: string) => Promise<T | undefined>
type Context = { session: HumanSession; revision: number; expired: () => void; run: Run; fresh: boolean }

function ListingName({ id, listings }: { id: number; listings: Listing[] }) {
  return <>{listings.find(item => item.id === id)?.title || `Listing #${id}`}</>
}

function Holds({ offerId, ctx }: { offerId: number; ctx: Context }) {
  const resource = useResource<Hold[]>(`/offers/${offerId}/holds`, ctx.revision, ctx.expired)
  return <ResourceState resource={resource}>{resource.data?.map(hold => <p className="hint" key={hold.id}>
    Hold #{hold.id}: {hold.expired || hold.status !== 'active' || new Date(hold.expires_at).getTime() <= Date.now() ? title(hold.status === 'active' ? 'expired' : hold.status) : `Reserved until ${date(hold.expires_at)}`}
  </p>)}</ResourceState>
}

const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp']
const MAX_IMAGE_BYTES = 5 * 1024 * 1024

function readBase64(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',', 2)[1] || '')
    reader.onerror = () => reject(new Error('The file could not be read.'))
    reader.readAsDataURL(file)
  })
}

/** Seller listing photo upload (E-02). The agent only ever gets a screened description, never the image. */
function ImageAttach({ listingId, photoRevision, ctx }: { listingId: number; photoRevision: number; ctx: Context }) {
  const [error, setError] = useState('')
  const [reading, setReading] = useState(false)
  const [inputKey, setInputKey] = useState(0)
  const receipts = useResource<SellerImage[]>(`/seller/listings/${listingId}/images`, ctx.revision, ctx.expired)
  async function attach(file: File | undefined) {
    setError('')
    if (!file) return
    if (!IMAGE_TYPES.includes(file.type)) { setError('Attach a JPEG, PNG or WebP image.'); return }
    if (!file.size) { setError('Choose a nonempty image.'); return }
    if (file.size > MAX_IMAGE_BYTES) { setError('Images must be 5 MB or smaller.'); return }
    setReading(true)
    try {
      const data = await readBase64(file)
      const receipt = await ctx.run<SellerImage>(`/seller/listings/${listingId}/images`, 'POST',
        { mime: file.type, data_base64: data }, 'Listing photo attached. Check its status below.')
      if (receipt) setInputKey(value => value + 1)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The photo could not be attached.')
    } finally { setReading(false) }
  }
  return <div className="image-attach">
    <label>Listing photos <small>(JPEG, PNG or WebP, up to 5 MB)</small>
      <input key={inputKey} type="file" accept={IMAGE_TYPES.join(',')} disabled={reading || !ctx.fresh} onChange={event => void attach(event.target.files?.[0])} />
    </label>
    {error && <p role="alert">{error}</p>}
    {receipts.error && <p role="alert">{receipts.error}</p>}
    {receipts.data && receipts.data.length > 0 && <ul className="image-receipts" aria-label="Attached photos">{receipts.data.map(item =>
      <li key={item.id}>{item.mime.replace('image/', '').toUpperCase()} · {Math.max(1, Math.round(item.size_bytes / 1024))} KB · {date(item.created_at)} <Badge value={item.listing_version !== photoRevision ? 'image_outdated' : item.status === 'ok' ? 'image_shared' : 'image_held'} /></li>)}</ul>}
  </div>
}

function Conversations({ ctx, listings, starting, clearStarting }: { ctx: Context; listings: Listing[]; starting: Listing | null; clearStarting: () => void }) {
  const buyer = ctx.session.user.role === 'buyer'
  const [page, setPage] = useState(0)
  const [selected, setSelected] = useState<number | null>(null)
  const [messagePage, setMessagePage] = useState(0)
  const [offerPage, setOfferPage] = useState(0)
  const [draft, setDraft] = useState('')
  const [composeError, setComposeError] = useState('')
  const [listingId, setListingId] = useState(starting?.id || listings.find(item => item.status === 'active' && item.stock > 0)?.id || 0)
  const [sellerOfferError, setSellerOfferError] = useState('')
  useEffect(() => { if (starting) setListingId(starting.id) }, [starting])
  // The real agent replies asynchronously (harness -> validate-reply), so while the
  // newest message is the buyer's we check every 3 s and reload once a reply lands.
  const [arrivals, setArrivals] = useState(0)
  const live = ctx.revision * 10000 + arrivals
  const inbox = useResource<Negotiation[]>(paged('/negotiations', page), live, ctx.expired)
  const conversation = useResource<Negotiation>(selected ? `/negotiations/${selected}` : null, live, ctx.expired)
  const messages = useResource<ChatMessage[]>(selected ? paged(`/negotiations/${selected}/messages?order=desc`, messagePage) : null, live, ctx.expired)
  const offers = useResource<Offer[]>(selected ? paged(`/negotiations/${selected}/offers`, offerPage) : null, live, ctx.expired)
  const newest = messagePage === 0 ? messages.data?.[0] : undefined
  useEffect(() => {
    if (!selected || !newest || newest.author !== 'buyer') return
    const controller = new AbortController()
    const timer = window.setInterval(() => {
      apiRead<ChatMessage[]>(`/negotiations/${selected}/messages?order=desc&limit=1`, controller.signal)
        .then(latest => { if (latest[0] && latest[0].id !== newest.id) setArrivals(value => value + 1) })
        .catch(() => undefined)
    }, 3000)
    return () => { controller.abort(); clearInterval(timer) }
  }, [selected, newest])
  const current = conversation.data
  const open = current && ['qa', 'negotiating', 'offer_open', 'escalated'].includes(current.state)
  const canCancel = current && [...['qa', 'negotiating', 'offer_open', 'escalated'], 'closing', 'finance_pending', 'payment_pending'].includes(current.state)
  function selectConversation(id: number) { setSelected(id); setMessagePage(0); setOfferPage(0); setDraft(''); setComposeError(''); setSellerOfferError(''); clearStarting() }
  const choices = starting && !listings.some(item => item.id === starting.id) ? [starting, ...listings] : listings

  return <>
    {buyer && <section className="panel compact-panel" aria-labelledby="new-chat-heading">
      <div><p className="eyebrow">START SOMETHING GOOD</p><h3 id="new-chat-heading">Start a conversation</h3><p className="hint">Ask about an item or make a price offer to start negotiating.</p></div>
      <form className="inline-form" onSubmit={event => { event.preventDefault(); void ctx.run<Negotiation>('/negotiations', 'POST', { listing_id: listingId }, 'Conversation created.').then(value => { if (value) selectConversation(value.id) }) }}>
        <label>Available listing<select required value={listingId || ''} onChange={event => setListingId(Number(event.target.value))}>
          <option value="" disabled>Choose an item</option>{choices.filter(item => item.status === 'active' && item.stock > 0).map(item => <option key={item.id} value={item.id}>{item.title} · {money(item.price_cents)}</option>)}
        </select></label><button disabled={!listingId}>Start conversation</button>
      </form>
    </section>}
    <div className="conversation-layout">
      <section className="panel inbox" aria-labelledby="inbox-heading"><h3 id="inbox-heading">{buyer ? 'Your conversations' : 'Negotiation inbox'}</h3>
        <ResourceState resource={inbox}>{inbox.data?.length === 0 ? <Empty>No conversations yet.</Empty> : <div className="inbox-list">{inbox.data?.map(item => <button type="button" key={item.id} className={`conversation-choice ${selected === item.id ? 'selected' : ''}`} onClick={() => selectConversation(item.id)}>
          <strong><ListingName id={item.listing_id} listings={listings} /></strong><span>Conversation #{item.id} · {buyer ? `Seller #${item.seller_id}` : `Buyer #${item.buyer_id}`}</span><Badge value={item.state} />
        </button>)}</div>}<Pager page={page} count={inbox.data?.length || 0} setPage={setPage} /></ResourceState>
      </section>
      <section className="panel thread" aria-labelledby="thread-heading"><h3 id="thread-heading">{selected ? `Conversation #${selected}` : 'Your conversation'}</h3>
        {!selected ? <Empty>Select a conversation to read its messages and review offers.</Empty> : <ResourceState resource={conversation}>{current && <>
          <div className="section-heading"><div><p><ListingName id={current.listing_id} listings={listings} /> · <Badge value={current.state} /></p>{current.seller_taken_over && <p className="hint">The seller is handling this conversation directly.</p>}</div>
            <div className="button-row">{buyer && current.state === 'qa' && !current.seller_taken_over && <button type="button" onClick={() => void ctx.run(`/negotiations/${selected}/begin`, 'POST', undefined, 'Price negotiation started.')}>Begin negotiating</button>}
              {buyer && canCancel && <button type="button" className="danger secondary" onClick={() => void ctx.run(`/negotiations/${selected}/cancel`, 'POST', undefined, 'Conversation cancelled.')}>Cancel conversation</button>}
              {!buyer && open && !current.seller_taken_over && <button type="button" onClick={() => void ctx.run(`/seller/negotiations/${selected}/takeover`, 'POST', undefined, 'You are now handling this conversation.')}>Take over conversation</button>}
            </div>
          </div>
          {buyer && current.state === 'qa' && <p className="hint">Ask a question or name your price here. A price offer starts negotiation automatically.</p>}
          {current.state === 'escalated' && !current.seller_taken_over && <p className="hint" role="status">This conversation is waiting for seller review.</p>}
          <ResourceState resource={messages}><ol className="transcript" aria-label="Conversation messages">{messages.data?.slice().reverse().map(message => <li key={message.id} className={`message message-${message.author}`}>
            <div><strong>{message.author === 'agent_mock' ? 'Agent · demo placeholder' : message.author === 'agent' ? 'Seller’s agent' : title(message.author)}</strong><time dateTime={message.created_at}>{date(message.created_at)}</time></div><p>{message.content}</p>
          </li>)}</ol>{messages.data?.length === 0 && <Empty>No messages yet.</Empty>}<Pager page={messagePage} count={messages.data?.length || 0} setPage={setMessagePage} messages /></ResourceState>
          {open && (buyer || current.seller_taken_over) && <form className="message-form" onSubmit={event => { event.preventDefault(); setComposeError(''); const content = draft.trim(); if (!content) { setComposeError('Write a message first.'); return }
            void ctx.run<ChatMessage>(`${buyer ? '' : '/seller'}/negotiations/${selected}/messages`, 'POST', { content }, 'Message sent.').then(value => { if (value) { setDraft(''); setMessagePage(0) } })
          }}><label>{buyer ? 'Your message' : 'Reply to the buyer'}<textarea maxLength={2000} required rows={3} value={draft} onChange={event => setDraft(event.target.value)} /></label><div className="button-row"><small>{draft.length}/2000</small><button>Send message</button></div>{composeError && <p role="alert">{composeError}</p>}</form>}
          {!buyer && current.seller_taken_over && open && <form key={current.id} className="manual-offer" onSubmit={event => { event.preventDefault(); const form = event.currentTarget; setSellerOfferError(''); try {
            const data = new FormData(form); const ids = String(data.get('ids') || '').split(',').map(value => Number(value.trim()))
            if (ids.some(id => !Number.isSafeInteger(id) || id < 1) || !ids.includes(current.listing_id) || new Set(ids).size !== ids.length) throw new Error('Use unique listing IDs including this conversation’s item.')
            void ctx.run<Offer>(`/seller/negotiations/${selected}/offers`, 'POST', { price_cents: cents(data, 'price'), listing_ids: ids }, 'Offer sent for buyer review.').then(value => { if (value) form.reset() })
          } catch (error) { setSellerOfferError((error as Error).message) } }}>
            <h4>Make a seller offer</h4><p className="hint">The buyer reviews the price before confirming. Your pricing rules still apply.</p>
            <div className="form-grid"><label>Total price ($)<input name="price" inputMode="decimal" type="number" min="0.01" step="0.01" required /></label><label>Listing IDs (comma separated)<input name="ids" defaultValue={current.listing_id} required /></label></div>
            <button disabled={!ctx.fresh}>Send offer</button>{sellerOfferError && <p role="alert">{sellerOfferError}</p>}
          </form>}
          <h4>Stored offers</h4><ResourceState resource={offers}>{offers.data?.length === 0 && <Empty>No offers yet. Offers will appear here when the seller or connected agent creates one.</Empty>}
            {offers.data?.map(offer => <article className="offer-card" key={offer.id}><div className="section-heading"><div><h4>Offer #{offer.id}</h4><p>{offer.listing_ids.map(id => listings.find(item => item.id === id)?.title || `Listing #${id}`).join(' + ')}</p></div><strong className="offer-price">{money(offer.price_cents)}</strong></div>
              <div className="button-row"><Badge value={offer.status} /><span>{title(offer.shipping)} shipping</span></div><Holds offerId={offer.id} ctx={ctx} />
              {buyer && ((offer.status === 'open' && current.state === 'offer_open') || (offer.status === 'confirmed' && ['closing', 'finance_pending'].includes(current.state))) && <div className="offer-actions"><p className="hint">Confirming approves these exact item and shipping terms. Larger purchases go to finance review first.</p><div className="button-row">
                <button type="button" onClick={() => void ctx.run(`/offers/${offer.id}/confirm`, 'POST', undefined, 'Stored offer confirmed. Check Orders for approval or completion status.')}>{offer.status === 'confirmed' ? 'Renew confirmation' : 'Confirm this offer'}</button>
                {offer.status === 'open' && <button type="button" className="secondary" onClick={() => void ctx.run(`/offers/${offer.id}/reject`, 'POST', undefined, 'Offer rejected.')}>Reject offer</button>}
              </div></div>}
            </article>)}<Pager page={offerPage} count={offers.data?.length || 0} setPage={setOfferPage} /></ResourceState>
        </>}</ResourceState>}
      </section>
    </div>
  </>
}

function DealTerms({ deal }: { deal: Deal }) {
  return <div className="terms-card"><div className="section-heading"><h4>Stored deal #{deal.id}</h4><strong className="offer-price">{money(deal.price_cents)}</strong></div>
    <dl className="facts"><div><dt>Offer</dt><dd>#{deal.offer_id}</dd></div><div><dt>Buyer / seller</dt><dd>#{deal.terms.buyer_id ?? '—'} / #{deal.terms.seller_id ?? '—'}</dd></div><div><dt>Shipping</dt><dd>{title(deal.terms.shipping || 'Not recorded')}</dd></div><div><dt>Approval</dt><dd>{deal.finance_required ? 'Finance required' : 'Buyer confirmation'}</dd></div></dl>
    <ul className="terms-items">{deal.terms.items?.map(item => <li key={item.id}><span>{item.title} <small>#{item.id}</small></span><span>List price {money(item.list_price_cents)}</span></li>)}</ul>
    {!deal.terms.items?.length && <p className="hint">This older deal has no stored item snapshot.</p>}
    <details><summary>Versions attached to these terms</summary><p className="hint">Listings: {Object.entries(deal.terms.listing_versions || {}).map(([id, version]) => `#${id} v${version}`).join(', ') || 'Not recorded'}. Rules: {Object.entries(deal.terms.rule_versions || {}).map(([id, version]) => `#${id} v${version}`).join(', ') || 'Not recorded'}.</p></details>
  </div>
}

function RefundHistory({ deal, ctx }: { deal: Deal; ctx: Context }) {
  const resource = useResource<Refund[]>(`/deals/${deal.id}/refunds`, ctx.revision, ctx.expired)
  return <ResourceState resource={resource}>{resource.data?.map(refund => <p key={refund.id}>Refund #{refund.id}: <Badge value={refund.status} /> · {title(refund.reason)}</p>)}
    {ctx.session.user.role === 'buyer' && deal.status === 'completed' && resource.data?.length === 0 && <form className="inline-form" onSubmit={event => { event.preventDefault(); const data = new FormData(event.currentTarget); void ctx.run(`/deals/${deal.id}/refunds`, 'POST', { reason: data.get('reason') }, 'Full refund requested. Finance will review it.') }}>
      <label>Full refund reason<select name="reason"><option value="cancelled_order">Cancelled order</option><option value="item_not_received">Item not received</option><option value="item_not_as_described">Item not as described</option></select></label><button className="secondary">Request full refund</button>
    </form>}
  </ResourceState>
}

function Deals({ ctx, approvals = false }: { ctx: Context; approvals?: boolean }) {
  const [page, setPage] = useState(0)
  const resource = useResource<Deal[]>(paged(approvals ? '/finance/approvals' : '/deals', page), ctx.revision, ctx.expired, 5000)
  return <section className="panel"><h3>{approvals ? 'Deals awaiting approval' : 'Orders & deals'}</h3><p className="hint">Prices and item details below come from stored marketplace records.</p>
    <ResourceState resource={resource}>{resource.data?.length === 0 && <Empty>{approvals ? 'No deals need your approval.' : 'No deals yet. Confirm an offer to start an order.'}</Empty>}
      <div className="record-list">{resource.data?.map(deal => <article className="record-card" key={deal.id}><div className="button-row"><Badge value={deal.status} /><span className="hint">{date(deal.created_at)}</span></div><DealTerms deal={deal} />
        {approvals && <div className="decision-actions"><p>Approve these stored terms for simulated escrow? Changed terms require a fresh quote.</p><div className="button-row"><button type="button" onClick={() => void ctx.run(`/finance/approvals/${deal.id}`, 'POST', { approved: true }, 'Deal approved.')}>Approve deal #{deal.id}</button><button type="button" className="secondary danger" onClick={() => void ctx.run(`/finance/approvals/${deal.id}`, 'POST', { approved: false }, 'Deal rejected.')}>Reject deal #{deal.id}</button></div></div>}
        <OrderProgress deal={deal} />
        {ctx.session.user.role === 'buyer' && deal.status === 'ready_for_payment' && <div className="decision-actions">
          <button type="button" onClick={() => void ctx.run<{ url: string }>(
            `/deals/${deal.id}/checkout`, 'POST', undefined, 'Opening payment checkout.',
          ).then(checkout => { if (checkout) window.location.assign(checkout.url) })}>Continue to payment</button>
        </div>}
        {ctx.session.user.role === 'buyer' && deal.status === 'awaiting_delivery' && <div className="decision-actions">
          <p>Confirm simulated delivery to release the funds held in escrow.</p>
          <button type="button" onClick={() => void ctx.run(`/deals/${deal.id}/confirm-delivery`, 'POST', undefined, 'Delivery confirmed and simulated funds released.')}>Confirm delivery</button>
        </div>}
        {['completed', 'refunded'].includes(deal.status) && <RefundHistory deal={deal} ctx={ctx} />}
        {deal.status === 'finance_pending' && !approvals && <p className="hint">Awaiting finance approval. No stock or payment has been committed.</p>}
        {deal.status === 'ready_for_acceptance' && <p className="hint">Approved terms are awaiting completion. If confirmation expires, renew it in Conversations.</p>}
      </article>)}</div><Pager page={page} count={resource.data?.length || 0} setPage={setPage} />
    </ResourceState>
  </section>
}

function SellerEditor({ listing, ctx, close, saved }: { listing: Listing | null; ctx: Context; close: () => void; saved: (listing: Listing) => void }) {
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const rules = useResource<Rules>(listing ? `/seller/listings/${listing.id}/rules` : null, ctx.revision, ctx.expired)
  const rulesMissing = rules.error.includes('not found')
  async function submitListing(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError('')
    if (saving) return
    setSaving(true)
    try {
      const data = new FormData(event.currentTarget)
      const price = cents(data, 'price')
      const floor = listing ? 0 : cents(data, 'floor')
      if (!listing && floor > price) throw new Error('The floor price must be at or below the starting price.')
      const file = data.get('photo')
      let photo: { mime: string; data_base64: string } | undefined
      if (!listing && file instanceof File && file.size) {
        if (!IMAGE_TYPES.includes(file.type) || file.size > MAX_IMAGE_BYTES) throw new Error('Choose a JPEG, PNG or WebP photo up to 5 MB.')
        photo = { mime: file.type, data_base64: await readBase64(file) }
      }
      const body = { title: data.get('title'), description: data.get('description'), price_cents: price, stock: Number(data.get('stock')),
        ...(listing ? { faq: data.get('faq'), status: data.get('archived') ? 'archived' : 'active' } : {}) }
      const value = await ctx.run<Listing>(listing ? `/seller/listings/${listing.id}` : '/seller/listings', listing ? 'PATCH' : 'POST', body, listing ? 'Product details saved. Old quotes need to be refreshed.' : 'Product created. Saving its private negotiation rules…')
      if (!value) return
      if (!listing) {
        const rulesSaved = await ctx.run(`/seller/listings/${value.id}/rules`, 'PUT', {
          reserve_cents: floor, max_discount_percent: Math.ceil((price - floor) * 100 / price), free_shipping: data.get('free') === 'on', allow_bundles: data.get('bundles') === 'on',
        }, 'Product and private negotiation rules saved.')
        if (!rulesSaved) { saved(value); return }
        if (photo) await ctx.run(`/seller/listings/${value.id}/images`, 'POST', photo, 'Product, private rules and photo saved. Check the photo screening status below.')
      }
      saved(value)
    } catch (cause) { setError((cause as Error).message) }
    finally { setSaving(false) }
  }
  return <section className="panel editor"><div className="section-heading"><h3>{listing ? `Edit ${listing.title}` : 'Add a product'}</h3><button type="button" className="secondary" disabled={saving} onClick={close}>Close editor</button></div>
    <p className="hint">A listing is one product you sell. Its starting price is public; your floor price and negotiation permissions stay private.</p>
    <form onSubmit={submitListing}><div className="form-grid"><label>Product name<input name="title" maxLength={150} required defaultValue={listing?.title} /></label><label>Starting price ($)<input name="price" type="number" min="0.01" step="0.01" required defaultValue={listing ? (listing.price_cents / 100).toFixed(2) : ''} /></label><label>Quantity available<input name="stock" type="number" min="0" max="2147483647" step="1" required defaultValue={listing?.stock ?? 1} /></label></div>
      <label>Description<textarea name="description" maxLength={10000} rows={4} required defaultValue={listing?.description} /></label>
      {!listing && <>
        <label>Product photo (optional)<input name="photo" type="file" accept={IMAGE_TYPES.join(',')} /></label>
        <p className="hint">JPEG, PNG or WebP, up to 5 MB. Photos are screened; the agent receives only approved product facts.</p>
        <div className="private-rules"><p className="eyebrow">PRIVATE · SELLER ONLY</p><h4>Negotiation permissions</h4>
          <label>Lowest acceptable price / floor ($)<input name="floor" type="number" min="0" step="0.01" required /></label>
          <p className="hint">The agent may bargain down from your starting price, but cannot go below this floor. It may stop higher under the negotiation rules.</p>
          <label className="checkbox"><input name="free" type="checkbox" />Allow the agent to include free shipping</label>
          <label className="checkbox"><input name="bundles" type="checkbox" />Allow this product in bundles</label>
          <p className="hint">Off by default. A bundle can include only your available products with this switch enabled. Each product keeps its own floor; free shipping requires permission for every product.</p>
        </div>
      </>}
      {listing && <><label>FAQ<textarea name="faq" maxLength={2000} rows={3} defaultValue={listing.faq} /></label><label className="checkbox"><input name="archived" type="checkbox" defaultChecked={listing.status === 'archived'} />Archive this listing</label></>}
      <button disabled={!ctx.fresh || saving}>{saving ? 'Saving product…' : listing ? 'Save product details' : 'Create product & save permissions'}</button>
    </form>{error && <p role="alert">{error}</p>}
    {listing && <ImageAttach key={listing.id} listingId={listing.id} photoRevision={listing.photo_revision ?? listing.version} ctx={ctx} />}
    {listing && <div className="private-rules"><p className="eyebrow">PRIVATE · SELLER ONLY</p><h4>Floor price & negotiation permissions</h4>
      {rules.loading ? <p>Loading private rules…</p> : rules.error && !rulesMissing ? <p role="alert">{rules.error}</p> : <form key={rules.data?.version ?? 'new'} onSubmit={event => { event.preventDefault(); setError(''); try {
        const data = new FormData(event.currentTarget)
        const floor = cents(data, 'reserve')
        if (floor > listing.price_cents) throw new Error('The floor price must be at or below the starting price.')
        void ctx.run(`/seller/listings/${listing.id}/rules`, 'PUT', { reserve_cents: floor, max_discount_percent: Number(data.get('discount')), free_shipping: data.get('free') === 'on', allow_bundles: data.get('bundles') === 'on' }, 'Private pricing rules saved.')
      } catch (cause) { setError((cause as Error).message) } }}>
        <div className="form-grid"><label>Lowest acceptable price / floor ($)<input name="reserve" type="number" min="0" step="0.01" required defaultValue={rules.data ? (rules.data.reserve_cents / 100).toFixed(2) : ''} /></label><label>Maximum discount (%)<input name="discount" type="number" min="0" max="100" step="1" required defaultValue={rules.data?.max_discount_percent ?? 0} /></label></div>
        <p className="hint">Both limits apply: the agent cannot go below your floor or exceed your maximum discount. These settings are private.</p>
        <label className="checkbox"><input name="bundles" type="checkbox" defaultChecked={rules.data?.allow_bundles ?? false} />Allow this product in bundles</label>
        <p className="hint">Every product must opt in. Bundles use your products only, with each product’s minimum price enforced. This does not make an accessory free.</p>
        <label className="checkbox"><input name="free" type="checkbox" defaultChecked={rules.data?.free_shipping ?? false} />Allow free shipping</label><button disabled={!ctx.fresh}>Save private rules</button>
      </form>}
    </div>}
  </section>
}

function SellerListings({ ctx }: { ctx: Context }) {
  const [page, setPage] = useState(0)
  const [editing, setEditing] = useState<Listing | null | undefined>(undefined)
  const resource = useResource<Listing[]>(paged(`/seller/listings?seller_id=${ctx.session.user.id}`, page), ctx.revision, ctx.expired)
  return <><section className="panel"><div className="section-heading"><h3>Your products & permissions</h3><button type="button" disabled={!ctx.fresh} onClick={() => setEditing(null)}>Add product</button></div>
    <p className="hint">Add a product with a photo, starting price and private floor. Open an existing product to manage its photos, bundle permission and free shipping.</p>
    <ResourceState resource={resource}>{resource.data?.length === 0 && <Empty>You have no listings yet.</Empty>}<div className="table-scroll"><table><thead><tr><th>Item</th><th>Price</th><th>Stock</th><th>Status</th><th>Manage</th></tr></thead><tbody>{resource.data?.map(item => <tr key={item.id}><td><strong>{item.title}</strong><small>#{item.id} · version {item.version}</small></td><td>{money(item.price_cents)}</td><td>{item.stock}</td><td><Badge value={item.status} /></td><td><button type="button" className="secondary" onClick={() => setEditing(item)}>Edit listing #{item.id}</button></td></tr>)}</tbody></table></div><Pager page={page} count={resource.data?.length || 0} setPage={setPage} /></ResourceState>
  </section>{editing !== undefined && <SellerEditor key={editing?.id ?? 'new'} listing={editing} ctx={ctx} close={() => setEditing(undefined)} saved={setEditing} />}</>
}

function Proposals({ ctx }: { ctx: Context }) {
  const [page, setPage] = useState(0)
  const resource = useResource<Proposal[]>(paged('/seller/listing-proposals', page), ctx.revision, ctx.expired)
  return <section className="panel"><h3>Proposed listing changes</h3><p className="hint">Only description and FAQ changes can be proposed. You decide whether to publish them.</p>
    <ResourceState resource={resource}>{resource.data?.length === 0 && <Empty>No proposed changes.</Empty>}<div className="record-list">{resource.data?.map(proposal => <article key={proposal.id} className="record-card"><div className="section-heading"><h4>Listing #{proposal.listing_id} · proposal #{proposal.id}</h4><Badge value={proposal.status} /></div><p className="hint">Based on listing version {proposal.listing_version}</p>
      {Object.entries(proposal.changes).map(([field, value]) => <div key={field}><h4>{title(field)}</h4><p className="plain-text">{value}</p></div>)}
      {proposal.status === 'pending' && <div className="button-row"><button type="button" disabled={!ctx.fresh} onClick={() => void ctx.run(`/seller/listing-proposals/${proposal.id}`, 'POST', { approved: true }, 'Proposed listing changes published.')}>Approve proposal #{proposal.id}</button><button type="button" className="secondary" disabled={!ctx.fresh} onClick={() => void ctx.run(`/seller/listing-proposals/${proposal.id}`, 'POST', { approved: false }, 'Proposal rejected.')}>Reject proposal #{proposal.id}</button></div>}
    </article>)}</div><Pager page={page} count={resource.data?.length || 0} setPage={setPage} /></ResourceState>
  </section>
}

function RefundReview({ refund, ctx }: { refund: Refund; ctx: Context }) {
  const resource = useResource<Deal>(`/deals/${refund.deal_id}`, ctx.revision, ctx.expired)
  return <article className="record-card"><div className="section-heading"><h4>Refund #{refund.id}</h4><Badge value={refund.status} /></div><p>Reason: {title(refund.reason)}</p><ResourceState resource={resource}>{resource.data && <><DealTerms deal={resource.data} /><p>Approving returns the full {money(resource.data.price_cents)} and restores inventory once in this demo.</p><div className="button-row"><button type="button" onClick={() => void ctx.run(`/finance/refunds/${refund.id}`, 'POST', { approved: true }, 'Full refund approved and stock restored.')}>Approve refund #{refund.id}</button><button type="button" className="secondary danger" onClick={() => void ctx.run(`/finance/refunds/${refund.id}`, 'POST', { approved: false }, 'Refund rejected.')}>Reject refund #{refund.id}</button></div></>}</ResourceState></article>
}

function Refunds({ ctx }: { ctx: Context }) {
  const [page, setPage] = useState(0)
  const resource = useResource<Refund[]>(paged('/finance/refunds', page), ctx.revision, ctx.expired)
  return <section className="panel"><h3>Refund review</h3><ResourceState resource={resource}>{resource.data?.length === 0 && <Empty>No refunds need review.</Empty>}<div className="record-list">{resource.data?.map(refund => <RefundReview key={refund.id} refund={refund} ctx={ctx} />)}</div><Pager page={page} count={resource.data?.length || 0} setPage={setPage} /></ResourceState></section>
}

function AdminControls({ ctx }: { ctx: Context }) {
  const resource = useResource<PauseState>('/admin/kill-switch', ctx.revision, ctx.expired)
  const [scope, setScope] = useState('global')
  const [target, setTarget] = useState('')
  const [report, setReport] = useState<AuditReport | null>(null)
  const [verificationError, setVerificationError] = useState('')
  const [verifying, setVerifying] = useState(false)
  useEffect(() => setReport(null), [ctx.revision])
  const targeted = scope === 'seller' || scope === 'negotiation'
  const paused = scope === 'global' ? resource.data?.agent_paused : scope === 'retrieval' ? resource.data?.retrieval_paused : resource.data?.scopes.some(item => item.scope === `${scope}:${target}` && item.paused)
  return <div className="admin-grid"><section className="panel"><p className="eyebrow">AGENT OPERATIONS</p><h3>Pause controls</h3><ResourceState resource={resource}><form onSubmit={event => { event.preventDefault(); void ctx.run('/admin/kill-switch', 'PUT', { scope, paused: !paused, ...(targeted ? { target_id: Number(target) } : {}) }, paused ? 'Scope resumed. Revoked runs remain revoked.' : 'Scope paused.') }}>
    <label>Scope<select value={scope} onChange={event => { setScope(event.target.value); setTarget('') }}><option value="global">All agents</option><option value="seller">One seller</option><option value="negotiation">One negotiation</option><option value="retrieval">Retrieval only</option></select></label>
    {targeted && <label>{scope === 'seller' ? 'Seller ID' : 'Negotiation ID'}<input type="number" min="1" step="1" max="2147483647" required value={target} onChange={event => setTarget(event.target.value)} /></label>}
    <p>Status: <Badge value={paused ? 'paused' : 'active'} /></p><button disabled={targeted && (!target || Number(target) < 1)}>{paused ? 'Resume selected scope' : 'Pause selected scope'}</button>
    <p className="hint">Resuming permits fresh runs. Previously revoked credentials stay revoked.</p>
  </form><ul className="scope-list"><li>All agents: {resource.data?.agent_paused ? 'Paused' : 'Active'}</li><li>Retrieval: {resource.data?.retrieval_paused ? 'Paused' : 'Enabled'}</li>{resource.data?.scopes.map(item => <li key={item.scope}>{item.scope.replace(':', ' #')}: {item.paused ? 'Paused' : 'Active'}</li>)}</ul></ResourceState></section>
    <section className="panel"><p className="eyebrow">INVENTORY</p><h3>Revoke a hold</h3><p className="hint">Release a specific active reservation. Find its hold ID in the audit trail.</p><form onSubmit={event => { event.preventDefault(); const data = new FormData(event.currentTarget); void ctx.run(`/admin/holds/${Number(data.get('hold'))}/revoke`, 'POST', undefined, 'Hold revoked and inventory reservation released.') }}><label>Hold ID<input name="hold" type="number" min="1" step="1" max="2147483647" required /></label><button className="secondary danger">Revoke hold</button></form></section>
    <section className="panel"><p className="eyebrow">AUDIT INTEGRITY</p><h3>Verify the audit chain</h3><p className="hint">Check that stored entries match each other and the current chain head.</p><button type="button" disabled={verifying} onClick={() => { setVerifying(true); setVerificationError(''); setReport(null); void apiRead<AuditReport>('/admin/audit/verify', new AbortController().signal).then(setReport).catch((error: unknown) => { if (error instanceof AuthRequestError && error.status === 401) ctx.expired(); setVerificationError((error as Error).message) }).finally(() => setVerifying(false)) }}>{verifying ? 'Verifying…' : 'Verify audit chain'}</button>
      {report && <div role="status" className={report.valid ? 'success-note' : 'error-note'}><p>{report.valid ? 'Audit chain verified' : 'Audit integrity check failed'} · {report.entries} entries</p><code className="hash">{report.head}</code></div>}{verificationError && <p role="alert">{verificationError}</p>}
    </section></div>
}

function Audit({ ctx }: { ctx: Context }) {
  const [page, setPage] = useState(0)
  const [kind, setKind] = useState('')
  const [alertsOnly, setAlertsOnly] = useState(false)
  const params = new URLSearchParams()
  if (kind) params.set('kind', kind)
  if (alertsOnly) params.set('alerts', 'true')
  const resource = useResource<AuditEntry[]>(paged(`/admin/events?${params}`, page), ctx.revision, ctx.expired, alertsOnly ? 5000 : undefined)
  return <section className="panel"><div className="section-heading"><div><h3>Audit trail</h3><p className="hint">{alertsOnly ? 'Monitoring alerts, newest first.' : 'Redacted actions and policy outcomes, in record order.'}</p><button type="button" className="secondary" aria-pressed={alertsOnly} onClick={() => { setAlertsOnly(!alertsOnly); setPage(0) }}>{alertsOnly ? 'Show all events' : 'Show monitoring alerts'}</button></div><form className="inline-form" onSubmit={event => { event.preventDefault(); setKind(String(new FormData(event.currentTarget).get('kind') || '').trim()); setPage(0) }}><label>Event type<input name="kind" maxLength={80} placeholder="All event types" /></label><button className="secondary">Filter events</button></form></div>
    <ResourceState resource={resource}>{resource.data?.length === 0 && <Empty>No matching audit events.</Empty>}<div className="audit-list">{resource.data?.map(entry => <details key={entry.id}><summary><span>#{entry.id} · {title(entry.kind)}</span><time dateTime={entry.created_at}>{date(entry.created_at)}</time></summary><dl className="audit-fields">{Object.entries(entry.details).map(([key, value]) => <div key={key}><dt>{title(key)}</dt><dd>{typeof value === 'object' && value !== null ? Object.entries(value).map(([name, field]) => `${title(name)}: ${String(field)}`).join(' · ') : String(value)}</dd></div>)}<div><dt>Previous hash</dt><dd className="hash">{entry.previous_hash}</dd></div><div><dt>Entry hash</dt><dd className="hash">{entry.entry_hash}</dd></div></dl></details>)}</div><Pager page={page} count={resource.data?.length || 0} setPage={setPage} /></ResourceState>
  </section>
}

function Directory({ ctx }: { ctx: Context }) {
  const [page, setPage] = useState(0)
  const resource = useResource<{ id: number; name: string; role: string }[]>(paged('/dev/users', page), ctx.revision, ctx.expired)
  return <section className="panel"><h3>User directory</h3><ResourceState resource={resource}><div className="table-scroll"><table><thead><tr><th>ID</th><th>Name</th><th>Role</th></tr></thead><tbody>{resource.data?.map(user => <tr key={user.id}><td>#{user.id}</td><td>{user.name}</td><td>{title(user.role)}</td></tr>)}</tbody></table></div><Pager page={page} count={resource.data?.length || 0} setPage={setPage} /></ResourceState></section>
}

const tabs: Record<string, { id: string; label: string }[]> = {
  buyer: [{ id: 'conversations', label: 'Conversations' }, { id: 'deals', label: 'Orders & refunds' }],
  seller: [{ id: 'listings', label: 'Listings & rules' }, { id: 'conversations', label: 'Negotiation inbox' }, { id: 'proposals', label: 'Proposed changes' }, { id: 'deals', label: 'Deals' }],
  finance: [{ id: 'approvals', label: 'Deal approvals' }, { id: 'refunds', label: 'Refund review' }, { id: 'deals', label: 'All deals' }],
  admin: [{ id: 'controls', label: 'Controls' }, { id: 'audit', label: 'Audit trail' }, { id: 'directory', label: 'Users' }],
}

export default function Workspace({ session, listings, starting, clearStarting, onExpired, onChange }: {
  session: HumanSession; listings: Listing[]; starting: Listing | null; clearStarting: () => void; onExpired: () => void; onChange: () => void
}) {
  const [tab, setTab] = useState(starting && session.user.role === 'buyer' ? 'conversations' : tabs[session.user.role]?.[0].id || '')
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [clock, setClock] = useState(Date.now())
  const inFlight = useRef(false)
  const command = useMemo(() => createMarketplaceClient(session.csrf_token), [session.csrf_token])
  useEffect(() => { const timer = window.setInterval(() => setClock(Date.now()), 15000); return () => clearInterval(timer) }, [])
  const fresh = Boolean(session.step_up_expires_at && new Date(session.step_up_expires_at).getTime() > clock)
  const expired = useCallback(onExpired, [onExpired])
  useEffect(() => { if (starting && session.user.role === 'buyer') setTab('conversations') }, [starting, session.user.role])
  const refresh = () => { setRevision(value => value + 1); setClock(Date.now()); onChange() }
  const run: Run = async <T,>(path: string, method: 'POST' | 'PUT' | 'PATCH', body: object | undefined, message: string) => {
    if (inFlight.current) return undefined
    inFlight.current = true; setBusy(true); setError(''); setSuccess('')
    try {
      const result = await command<T>(path, method, body)
      setSuccess(message); refresh()
      return result
    } catch (cause) {
      if (cause instanceof AuthRequestError && cause.status === 401) expired()
      setError(cause instanceof TypeError ? 'Connection interrupted. Retry the same action to safely check its result.' : cause instanceof Error ? cause.message : 'Please try again.')
      return undefined
    } finally { inFlight.current = false; setBusy(false) }
  }
  const ctx: Context = { session, revision, expired, run, fresh }
  return <section className="workspace" aria-labelledby="workspace-heading"><div className="workspace-heading"><div><p className="eyebrow">My Bazaar · {title(session.user.role)}</p><h1 id="workspace-heading">Welcome back, {session.user.name}</h1><p className="hint">Your marketplace activity, all in one place.</p></div><button type="button" className="secondary" disabled={busy} onClick={refresh}>Refresh workspace</button></div>
    {session.user.role === 'seller' && !fresh && <p className="verification-note">Verify a fresh authenticator code in <a href="#seller-verification" onClick={() => document.getElementById('account-settings')?.setAttribute('open', '')}>Account settings</a> to save listings, rules, proposals or offers.</p>}
    <div className="workspace-layout"><nav className="workspace-tabs" aria-label="Workspace sections"><p className="tabs-title">My Bazaar</p>{tabs[session.user.role]?.map(item => <button key={item.id} type="button" disabled={busy} aria-current={tab === item.id ? 'page' : undefined} onClick={() => { setTab(item.id); setError(''); setSuccess('') }}>{item.label}</button>)}</nav>
    <div className="workspace-main">{error && <p role="alert" className="error-note">{error}</p>}{success && <p role="status" className="success-note">{success}</p>}
    <fieldset className="workspace-body" disabled={busy} aria-busy={busy}>
      {tab === 'conversations' && <Conversations ctx={ctx} listings={listings} starting={starting} clearStarting={clearStarting} />}
      {tab === 'listings' && <SellerListings ctx={ctx} />}{tab === 'proposals' && <Proposals ctx={ctx} />}
      {tab === 'deals' && <Deals ctx={ctx} />}{tab === 'approvals' && <Deals ctx={ctx} approvals />}{tab === 'refunds' && <Refunds ctx={ctx} />}
      {tab === 'controls' && <AdminControls ctx={ctx} />}{tab === 'audit' && <Audit ctx={ctx} />}{tab === 'directory' && <Directory ctx={ctx} />}
    </fieldset></div></div>
  </section>
}
