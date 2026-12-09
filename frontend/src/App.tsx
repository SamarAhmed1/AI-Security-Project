import { useCallback, useEffect, useRef, useState } from 'react'
import { toCanvas } from 'qrcode'
import { AuthRequestError, authCall, currentSession, getHealth, getListings, getNotices, type HumanSession, type Listing, type SecurityNotice } from './api'
import Workspace from './Workspace'

const money = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })

const categories = [
  { value: 'active', label: 'Available now', color: 'green' },
  { value: '', label: 'All listings', color: 'blue' },
  { value: 'sold', label: 'Sold', color: 'red' },
  { value: 'archived', label: 'Archived', color: 'yellow' },
]

function BrandMark() {
  return <svg className="brand-mark" viewBox="0 0 40 40" aria-hidden="true">
    <rect x="1" y="1" width="18" height="18" rx="5" fill="#e53238" />
    <rect x="21" y="1" width="18" height="18" rx="5" fill="#3665f3" />
    <rect x="1" y="21" width="18" height="18" rx="5" fill="#f5af02" />
    <rect x="21" y="21" width="18" height="18" rx="5" fill="#86b817" />
  </svg>
}

function openAccount() {
  const panel = document.getElementById('account-settings')
  panel?.setAttribute('open', '')
  panel?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function ProductIllustration({ lens }: { lens: boolean }) {
  return (
    <svg viewBox="0 0 360 260" aria-hidden="true" className="product-art">
      <ellipse cx="180" cy="214" rx="110" ry="12" fill="#000" opacity=".07" />
      {lens ? <g>
        <path d="M135 82h90v118h-90z" fill="#2b2d33" />
        <path d="M128 101h104v58H128z" fill="#3d4048" />
        {[109, 118, 127, 136, 145].map(y => <path key={y} d={`M131 ${y}h98`} stroke="#8a8f99" strokeWidth="2" />)}
        <ellipse cx="180" cy="82" rx="45" ry="13" fill="#1d1f24" />
        <ellipse cx="180" cy="82" rx="32" ry="8" fill="#5b7fd6" opacity=".8" />
        <path d="M132 170h96v22h-96z" fill="#202227" />
        <path d="M128 162h104v6H128z" fill="#e53238" />
      </g> : <g>
        <rect x="77" y="98" width="206" height="98" rx="14" fill="#2b2d33" />
        <path d="M77 112a14 14 0 0 1 14-14h178a14 14 0 0 1 14 14v17H77z" fill="#c7cad1" />
        <path d="M139 98l12-22h58l12 22" fill="#dcdee3" />
        <rect x="95" y="89" width="29" height="9" rx="3" fill="#41444c" />
        <circle cx="182" cy="147" r="50" fill="#1d1f24" stroke="#d3d6dc" strokeWidth="6" />
        <circle cx="182" cy="147" r="32" fill="#3665f3" stroke="#4a4e57" strokeWidth="7" />
        <circle cx="182" cy="147" r="19" fill="#1b2a52" />
        <circle cx="171" cy="136" r="7" fill="#ffffff" opacity=".55" />
        <rect x="244" y="109" width="21" height="12" rx="3" fill="#f5af02" />
      </g>}
    </svg>
  )
}

function HeroArt() {
  return (
    <svg viewBox="0 0 320 220" aria-hidden="true" className="hero-art">
      <circle cx="232" cy="96" r="78" fill="#ffffff" opacity=".12" />
      <circle cx="96" cy="150" r="46" fill="#ffffff" opacity=".1" />
      <g transform="rotate(-12 170 110)">
        <path d="M118 62h104l34 48-34 48H118a12 12 0 0 1-12-12V74a12 12 0 0 1 12-12z" fill="#ffffff" />
        <circle cx="226" cy="110" r="9" fill="#3665f3" />
        <text x="126" y="104" fontSize="20" fontWeight="700" fill="#191919" fontFamily="Helvetica, Arial, sans-serif">$300</text>
        <path d="M126 112h66" stroke="#e53238" strokeWidth="4" />
        <text x="126" y="140" fontSize="22" fontWeight="800" fill="#3665f3" fontFamily="Helvetica, Arial, sans-serif">$270?</text>
      </g>
      <g transform="translate(212 150)">
        <rect width="86" height="42" rx="21" fill="#f5af02" />
        <text x="43" y="27" textAnchor="middle" fontSize="15" fontWeight="700" fill="#191919" fontFamily="Helvetica, Arial, sans-serif">Offer</text>
      </g>
      <circle cx="58" cy="58" r="10" fill="#86b817" />
      <circle cx="286" cy="34" r="7" fill="#e53238" />
    </svg>
  )
}

function AuthenticatorSetup({ secret, provisioning_uri }: { secret: string; provisioning_uri: string }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [renderFailed, setRenderFailed] = useState(false)
  useEffect(() => {
    if (canvas.current) {
      void toCanvas(canvas.current, provisioning_uri, { scale: 5, margin: 4 })
        .catch(() => setRenderFailed(true))
    }
  }, [provisioning_uri])

  return <div className="authenticator-setup">
    {renderFailed ? <p role="alert">The QR code could not be displayed. Use the setup key below.</p> : <>
      <p>In your phone's authenticator app, choose <strong>Scan a QR code</strong> and point the camera here.</p>
      <canvas ref={canvas} role="img" aria-label="QR code for setting up your authenticator" />
    </>}
    <details open={renderFailed || undefined}><summary>Enter a setup key manually</summary>
      <code className="setup-key">{secret}</code>
    </details>
    <p>Enter the six-digit code shown in your authenticator app, then click Verify.</p>
  </div>
}

function AccountPanel({ session, setSession, ready, revision }: { session: HumanSession | null; setSession: (session: HumanSession | null) => void; ready: boolean; revision: number }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [enrollment, setEnrollment] = useState<{ secret: string; provisioning_uri: string } | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [notices, setNotices] = useState<SecurityNotice[]>([])
  const [noticeRefresh, setNoticeRefresh] = useState(0)
  const [noticeError, setNoticeError] = useState(false)
  const accountId = session?.user.id
  const mfaRequired = session?.mfa_required
  useEffect(() => {
    const controller = new AbortController()
    setNotices([])
    setNoticeError(false)
    if (accountId && !mfaRequired) {
      getNotices(controller.signal).then(value => {
        if (!controller.signal.aborted) setNotices(value)
      }).catch((cause: unknown) => {
        if (controller.signal.aborted) return
        if (cause instanceof AuthRequestError && cause.status === 401) setSession(null)
        else setNoticeError(true)
      })
    }
    return () => controller.abort()
  }, [accountId, mfaRequired, noticeRefresh, revision, setSession])

  async function act(action: () => Promise<void>) {
    setError(''); setNotice(''); setBusy(true)
    try { await action() } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Please try again.')
      if (cause instanceof AuthRequestError && cause.status === 401) {
        const current = await currentSession(new AbortController().signal).catch(() => null)
        setSession(current)
        if (!current) { setEnrollment(null); setCode('') }
      }
    } finally { setBusy(false) }
  }

  return <details className="account-panel" id="account-settings" open={!session || session.mfa_required ? true : undefined}>
    <summary>{session && !session.mfa_required ? <><span className="avatar" aria-hidden="true">{session.user.name.slice(0, 1).toUpperCase()}</span><span>Account settings · <strong>{session.user.name}</strong> <span className="role-pill">{session.user.role}</span></span></> : <span>Sign in to Digital Bazaar</span>}</summary>
    {!ready ? <p>Checking your session...</p> : !session ?
      <form onSubmit={event => { event.preventDefault(); void act(async () => {
        setSession(await authCall<HumanSession>('login', { username, password }))
        setPassword(''); setEnrollment(null); setCode('')
      }) }}>
        <label>Username<input autoComplete="username" required value={username} onChange={event => setUsername(event.target.value)} /></label>
        <label>Password<input type="password" autoComplete="current-password" required value={password} onChange={event => setPassword(event.target.value)} /></label>
        <button disabled={busy}>Sign in</button>
      </form> : session.mfa_required ? <div>
        <p>Signed in as <strong>{session.user.username}</strong>. Verify your authenticator to continue.</p>
        {session.enrollment_required && <>
          <button disabled={busy} onClick={() => void act(async () => {
            setEnrollment(await authCall<{ secret: string; provisioning_uri: string }>('mfa/enroll', undefined, session.csrf_token))
          })}>Set up authenticator</button>
          {enrollment && <AuthenticatorSetup {...enrollment} />}
        </>}
        <form onSubmit={event => { event.preventDefault(); void act(async () => {
          setSession(await authCall<HumanSession>('mfa/verify', { code }, session.csrf_token))
          setCode(''); setEnrollment(null)
        }) }}>
          <label>Authenticator code<input inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} required value={code} onChange={event => setCode(event.target.value)} /></label>
          <button disabled={busy}>Verify</button>
        </form>
      </div> : <>
        <p>You are signed in as <strong>{session.user.username}</strong> with the <strong>{session.user.role}</strong> role.</p>
        {session.user.role === 'seller' && <div id="seller-verification">
          <p>Before changing listings, reserves or rules, your authenticator verification must be less than five minutes old.</p>
          <form onSubmit={event => { event.preventDefault(); void act(async () => {
            setSession(await authCall<HumanSession>('mfa/step-up', { code }, session.csrf_token))
            setCode('')
          }) }}>
            <label>Fresh authenticator code<input inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} required value={code} onChange={event => setCode(event.target.value)} /></label>
            <button disabled={busy}>Verify sensitive changes</button>
          </form>
          {session.step_up_expires_at && <p>Verification valid until {new Date(session.step_up_expires_at).toLocaleTimeString()}.</p>}
        </div>}
        <h3>Security notices</h3>
        <button onClick={() => setNoticeRefresh(value => value + 1)}>Refresh notices</button>
        {noticeError ? <p role="alert">Could not load notices. Refresh or sign in again if your session expired.</p> : notices.length === 0 ? <p>No recent account changes.</p> :
          <ul>{notices.map(notice => <li key={notice.id}>{notice.message} {notice.listing_id ? `(Listing ${notice.listing_id})` : ''} <small>{new Date(notice.created_at).toLocaleString()}</small></li>)}</ul>}
        <details className="password-settings"><summary>Change password</summary><form onSubmit={event => { event.preventDefault(); const form = event.currentTarget; const data = new FormData(form); void act(async () => {
          await authCall<void>('password', { current_password: data.get('current_password'), new_password: data.get('new_password') }, session.csrf_token)
          form.reset(); setSession(null); setNotice('Password changed. Sign in again with your new password.')
        }) }}><label>Current password<input name="current_password" type="password" autoComplete="current-password" maxLength={256} required /></label><label>New password<input name="new_password" type="password" autoComplete="new-password" minLength={12} maxLength={256} required /></label><button disabled={busy}>Change password & sign out</button></form></details>
      </>}
    {session && <button disabled={busy} onClick={() => void act(async () => {
      await authCall<void>('logout', undefined, session.csrf_token)
      setSession(null); setEnrollment(null); setCode('')
    })}>Sign out</button>}
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
  </details>
}

export default function App() {
  const [session, setSession] = useState<HumanSession | null>(null)
  const sessionRef = useRef(session)
  sessionRef.current = session
  const [ready, setReady] = useState(false)
  const [accountError, setAccountError] = useState('')
  const [sessionNotice, setSessionNotice] = useState('')
  const [view, setView] = useState<'collection' | 'workspace'>('collection')
  const [starting, setStarting] = useState<Listing | null>(null)
  const [revision, setRevision] = useState(0)
  const [listings, setListings] = useState<Listing[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('active')
  const [page, setPage] = useState(0)
  const authenticated = Boolean(session && !session.mfa_required)
  const changeSession = useCallback((value: HumanSession | null) => {
    setSession(value); setStarting(null); setSessionNotice(''); setRevision(count => count + 1)
    if (!value) setView('collection')
    else if (!value.mfa_required) setView('workspace')
  }, [])
  const currentCsrf = session?.csrf_token
  const expired = useCallback(() => {
    if (sessionRef.current?.csrf_token !== currentCsrf) return
    setSession(null)
    setSessionNotice('Your session expired. Sign in again to continue.'); setStarting(null); setView('collection')
  }, [currentCsrf])
  const changed = useCallback(() => { setAttempt(value => value + 1); setRevision(value => value + 1) }, [])
  const clearStarting = useCallback(() => setStarting(null), [])

  useEffect(() => {
    const controller = new AbortController()
    currentSession(controller.signal).then(value => {
      if (!controller.signal.aborted) { setSession(value); if (value && !value.mfa_required) setView('workspace') }
    }).catch(() => { if (!controller.signal.aborted) setAccountError('Account service unavailable. Refresh the page to try again.') })
      .finally(() => { if (!controller.signal.aborted) setReady(true) })
    return () => controller.abort()
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError('')
    const params = new URLSearchParams({ limit: '20', offset: String(page * 20), ...(query ? { q: query } : {}), ...(status ? { status } : {}) })
    Promise.all([getHealth(controller.signal), getListings(controller.signal, params.toString())])
      .then(([health, products]) => {
        if (health.status !== 'ok') throw new Error('API unavailable')
        setListings(products)
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) setError('We could not load the listings. Please try again shortly.')
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [attempt, page, query, status])

  const role = session?.user.role
  const showCollection = () => setView('collection')
  return (
    <>
      <a className="skip-link" href="#main-content">Skip to main content</a>
      <div className="color-bar" aria-hidden="true" />
      <div className="utility-bar"><div className="shell utility-inner">
        <span>{authenticated && session ? <>Hi, <strong>{session.user.name}</strong>!</> : <>Hi! <a href="#account-settings" onClick={openAccount}>Sign in</a> to ask questions and make offers.</>}</span>
        <span className="demo-pill"><span className="dot" aria-hidden="true" />Local demo · synthetic data · no real purchases</span>
      </div></div>
      <header className="site-header">
        <div className="shell header-inner">
          <a href="/" className="brand" aria-label="Digital Bazaar home" onClick={event => { event.preventDefault(); showCollection() }}>
            <BrandMark /><span className="brand-word">digital<b>bazaar</b></span>
          </a>
          <form className="search-bar" role="search" onSubmit={event => { event.preventDefault(); setQuery(search.trim()); setPage(0); showCollection() }}>
            <label className="visually-hidden" htmlFor="site-search">Search for anything</label>
            <span className="search-icon" aria-hidden="true">⌕</span>
            <input id="site-search" type="search" value={search} maxLength={150} placeholder="Search for anything" onChange={event => setSearch(event.target.value)} />
            <button>Search</button>
          </form>
          <nav className="main-nav" aria-label="Main navigation">
            <button type="button" aria-current={view === 'collection' ? 'page' : undefined} onClick={showCollection}>Shop</button>
            {authenticated && <button type="button" aria-current={view === 'workspace' ? 'page' : undefined} onClick={() => setView('workspace')}>My Bazaar</button>}
            <a href="#account-settings" onClick={openAccount}>{authenticated ? 'Account' : 'Sign in'}</a>
          </nav>
        </div>
        <nav className="category-bar" aria-label="Browse by availability"><div className="shell category-inner">
          {categories.map(item => <button key={item.label} type="button" data-color={item.color} aria-pressed={view === 'collection' && status === item.value} onClick={() => { setStatus(item.value); setPage(0); showCollection() }}>{item.label}</button>)}
          {query && <span className="active-query">Results for “{query}” <button type="button" className="link-button" onClick={() => { setQuery(''); setSearch(''); setPage(0) }}>Clear</button></span>}
        </div></nav>
      </header>
      <main id="main-content" className="shell">
        {accountError && <p role="alert" className="error-note">{accountError}</p>}{sessionNotice && <p role="status" className="verification-note">{sessionNotice}</p>}
        <AccountPanel session={session} setSession={changeSession} ready={ready} revision={revision} />
        {view === 'workspace' && session && !session.mfa_required ? <Workspace key={`${session.user.id}:${session.csrf_token}`} session={session} listings={listings} starting={starting} clearStarting={clearStarting} onExpired={expired} onChange={changed} /> : <>
          <section className="hero" aria-labelledby="page-title">
            <div className="hero-copy">
              <p className="hero-kicker">Negotiate, don’t just buy</p>
              <h1 id="page-title">Name your price. The seller’s agent answers.</h1>
              <p className="intro-copy">Every listing has a negotiation agent working within the seller’s own limits. Ask a question or make an offer, and confirm only the deal you want.</p>
              {!authenticated ? <a className="hero-cta" href="#account-settings" onClick={openAccount}>Sign in to make an offer</a>
                : role === 'buyer' ? <button type="button" className="hero-cta" onClick={() => setView('workspace')}>Go to my conversations</button>
                : <button type="button" className="hero-cta" onClick={() => setView('workspace')}>Open My Bazaar</button>}
            </div>
            <HeroArt />
          </section>
          <ul className="trust-strip" aria-label="How Digital Bazaar protects each deal">
            <li><span className="trust-icon trust-blue" aria-hidden="true">✓</span><div><strong>Seller-set limits</strong><span>The agent can’t go below the seller’s private floor.</span></div></li>
            <li><span className="trust-icon trust-green" aria-hidden="true">✓</span><div><strong>You confirm every deal</strong><span>Nothing is bought until you approve the exact terms.</span></div></li>
            <li><span className="trust-icon trust-yellow" aria-hidden="true">✓</span><div><strong>Simulated checkout</strong><span>Demo payments and shipping only. No real money moves.</span></div></li>
            <li><span className="trust-icon trust-red" aria-hidden="true">✓</span><div><strong>Instant pause</strong><span>Admins can stop the agent for one chat, one seller or everyone.</span></div></li>
          </ul>
          <section aria-labelledby="collection-heading" className="collection">
            <div className="collection-header">
              <h2 id="collection-heading">{query ? `Results for “${query}”` : categories.find(item => item.value === status)?.label ?? 'Listings'} <span>{loading || error ? '' : `${listings.length} result${listings.length === 1 ? '' : 's'}`}</span></h2>
              <button onClick={() => setAttempt(value => value + 1)} disabled={loading} className="refresh secondary">{loading ? 'Loading…' : 'Refresh'} <span aria-hidden="true">↻</span></button>
            </div>
            <div aria-live="polite" aria-busy={loading}>
              {error ? <div className="notice" role="alert"><h3>Listings are taking a moment.</h3><p>{error}</p><button onClick={() => setAttempt(value => value + 1)}>Try again</button></div>
                : loading ? <div className="product-grid" aria-hidden="true">{[0, 1, 2, 3].map(item => <div key={item} className="product-card skeleton"><div className="product-image" /><div className="product-info"><span /><span /><span /></div></div>)}</div>
                : listings.length === 0 ? <div className="notice"><h3>No listings match.</h3><p>{query ? 'Try a different search or clear it.' : 'No products have been listed yet.'}</p></div>
                : <div className="product-grid">{listings.map(listing => {
                  const lens = listing.title.toLowerCase().includes('lens')
                  const available = listing.stock > 0 && listing.status === 'active'
                  return <article className="product-card" key={listing.id}>
                    <div className={`product-image ${lens ? 'alt' : ''}`}>
                      <span className="availability" data-available={available}>{available ? 'Available' : listing.status === 'sold' ? 'Sold' : 'Unavailable'}</span>
                      <ProductIllustration lens={lens} />
                      <small>Illustration · demo item</small>
                    </div>
                    <div className="product-info">
                      <h3 className="product-title">{listing.title}</h3>
                      <p className="product-condition">Secondhand · Seller #{listing.seller_id}</p>
                      <p className="product-price">{money.format(listing.price_cents / 100)}</p>
                      {available && <p className="product-offer">or make an offer</p>}
                      <p className="product-stock">{listing.stock} available</p>
                      <p className="product-desc">{listing.description}</p>
                    </div>
                    {listing.faq && <details className="product-faq"><summary>Questions & details</summary><p className="plain-text">{listing.faq}</p></details>}
                    {available && <div className="product-action">{authenticated && role === 'buyer' ? <button type="button" onClick={() => { setStarting(listing); setView('workspace') }}>Make an offer</button> : !authenticated ? <a href="#account-settings" onClick={openAccount}>Sign in to make an offer</a> : <span className="hint">Buyer accounts can make offers.</span>}</div>}
                  </article>
                })}</div>}
            </div>
            {!loading && !error && <nav className="pager" aria-label="Listing pages"><button type="button" className="secondary" disabled={page === 0} onClick={() => setPage(value => value - 1)}>Previous</button><span>Page {page + 1}</span><button type="button" className="secondary" disabled={listings.length < 20} onClick={() => setPage(value => value + 1)}>Next</button></nav>}
          </section></>}
      </main>
      <footer className="site-footer"><div className="color-bar" aria-hidden="true" /><div className="shell footer-inner">
        <div><span className="brand-word footer-brand">digital<b>bazaar</b></span><p>A development marketplace with an AI negotiation agent. Synthetic data only.</p></div>
        <div><h2>Buy</h2><p>Ask questions, make offers and confirm only the terms you approve.</p></div>
        <div><h2>Sell</h2><p>Set a public price, a private floor and what the agent may offer.</p></div>
        <div><h2>Safety</h2><p>Payments, shipping and email are simulated in this demo.</p></div>
      </div><p className="shell footer-note">Development preview · No real purchases, payments or shipments.</p></footer>
    </>
  )
}
