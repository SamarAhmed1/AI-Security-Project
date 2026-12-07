import { useCallback, useEffect, useRef, useState } from 'react'
import { toCanvas } from 'qrcode'
import { AuthRequestError, authCall, currentSession, getHealth, getListings, getNotices, type HumanSession, type Listing, type SecurityNotice } from './api'
import Workspace from './Workspace'

const money = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })

function ProductIllustration({ lens }: { lens: boolean }) {
  return (
    <svg viewBox="0 0 360 220" aria-hidden="true" className="product-art">
      <ellipse cx="180" cy="180" rx="105" ry="12" fill="#000" opacity=".08" />
      {lens ? <g>
        <path d="M135 62h90v112h-90z" fill="#263b36" />
        <path d="M128 79h104v56H128z" fill="#3c514b" />
        {[87, 96, 105, 114, 123].map(y => <path key={y} d={`M131 ${y}h98`} stroke="#81958a" strokeWidth="2" />)}
        <ellipse cx="180" cy="62" rx="45" ry="13" fill="#172e27" />
        <ellipse cx="180" cy="62" rx="32" ry="8" fill="#718e7e" />
        <path d="M132 145h96v21h-96z" fill="#1b302a" />
      </g> : <g>
        <rect x="77" y="78" width="206" height="94" rx="13" fill="#253a34" />
        <path d="M77 92a14 14 0 0 1 14-14h178a14 14 0 0 1 14 14v17H77z" fill="#a7b4a4" />
        <path d="M139 78l12-22h58l12 22" fill="#c4cbbd" />
        <rect x="95" y="69" width="29" height="9" rx="3" fill="#3a4d44" />
        <circle cx="182" cy="125" r="49" fill="#1b3029" stroke="#c2c8b7" strokeWidth="6" />
        <circle cx="182" cy="125" r="31" fill="#477367" stroke="#52645a" strokeWidth="7" />
        <circle cx="182" cy="125" r="19" fill="#183b36" />
        <circle cx="171" cy="114" r="7" fill="#a3c9b1" opacity=".65" />
        <rect x="244" y="89" width="21" height="12" rx="3" fill="#dfe6cf" />
      </g>}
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
    <summary>{session && !session.mfa_required ? `${session.user.name} · ${session.user.role}` : 'Sign in to your account'}</summary>
    {!ready ? <p>Checking your session...</p> : !session ?
      <form onSubmit={event => { event.preventDefault(); void act(async () => {
        setSession(await authCall<HumanSession>('login', { username, password }))
        setPassword(''); setEnrollment(null); setCode('')
      }) }}>
        <label>Username<input autoComplete="username" required value={username} onChange={event => setUsername(event.target.value)} /></label>
        <label>Password<input type="password" autoComplete="current-password" required value={password} onChange={event => setPassword(event.target.value)} /></label>
        <button disabled={busy}>Continue</button>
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

  return (
    <>
      <div className="demo-banner">LOCAL DEMO <span>Sample products. No real purchases.</span></div>
      <header className="site-header">
        <a href="/" className="brand" aria-label="Digital Bazaar home" onClick={event => { event.preventDefault(); setView('collection') }}><span className="brand-icon">db.</span>Digital Bazaar</a>
        <nav className="main-nav" aria-label="Main navigation"><button type="button" aria-current={view === 'collection' ? 'page' : undefined} onClick={() => setView('collection')}>Collection</button>{authenticated && <button type="button" aria-current={view === 'workspace' ? 'page' : undefined} onClick={() => setView('workspace')}>My workspace</button>}<a href="#account-settings" onClick={() => document.getElementById('account-settings')?.setAttribute('open', '')}>{authenticated ? 'Account' : 'Sign in'}</a></nav>
      </header>
      <main>
        {accountError && <p role="alert" className="error-note">{accountError}</p>}{sessionNotice && <p role="status" className="verification-note">{sessionNotice}</p>}
        <AccountPanel session={session} setSession={changeSession} ready={ready} revision={revision} />
        {view === 'workspace' && session && !session.mfa_required ? <Workspace key={`${session.user.id}:${session.csrf_token}`} session={session} listings={listings} starting={starting} clearStarting={clearStarting} onExpired={expired} onChange={changed} /> : <><section className="intro" aria-labelledby="page-title">
          <p className="eyebrow">THE MARKETPLACE</p>
          <h1 id="page-title">Find your next<br /><em>great discovery.</em></h1>
          <p className="intro-copy">Explore the collection. Good things deserve a second look.</p>
        </section>
        <section aria-labelledby="collection-heading" className="collection">
          <div className="collection-header">
            <div><p className="eyebrow">CURATED FINDS</p><h2 id="collection-heading">The collection <span>{loading || error ? '' : `(${listings.length})`}</span></h2></div>
            <button onClick={() => setAttempt(value => value + 1)} disabled={loading} className="refresh">{loading ? 'Loading...' : 'Refresh collection'} <span aria-hidden="true">↻</span></button>
          </div>
          <form className="collection-filters" onSubmit={event => { event.preventDefault(); setQuery(search.trim()); setPage(0) }}><label>Find an item<input value={search} maxLength={150} placeholder="Search the collection" onChange={event => setSearch(event.target.value)} /></label><label>Availability<select value={status} onChange={event => { setStatus(event.target.value); setPage(0) }}><option value="active">Available listings</option><option value="">All listings</option><option value="sold">Sold out</option><option value="archived">Archived</option></select></label><button>Search</button></form>
          <div aria-live="polite" aria-busy={loading}>
            {error ? <div className="notice" role="alert"><h3>The collection is taking a moment.</h3><p>{error}</p><button onClick={() => setAttempt(value => value + 1)}>Try again</button></div>
              : loading ? <p className="loading">Finding the latest listings...</p>
              : listings.length === 0 ? <div className="notice"><h3>A fresh collection is on its way.</h3><p>No products have been listed yet.</p></div>
              : <div className="product-grid">{listings.map(listing => (
                <article className="product-card" key={listing.id}>
                  <div className={`product-image ${listing.title.toLowerCase().includes('lens') ? 'sage' : ''}`}>
                    <span className="availability">{listing.stock > 0 && listing.status === 'active' ? 'Available' : 'Unavailable'}</span>
                    <ProductIllustration lens={listing.title.toLowerCase().includes('lens')} />
                    <small>ILLUSTRATION · DEMO ITEM</small>
                  </div>
                  <div className="product-info"><p className="product-label">BAZAAR FIND / {String(listing.id).padStart(2, '0')}</p><div className="product-title"><h3>{listing.title}</h3><span>{money.format(listing.price_cents / 100)}</span></div><p>{listing.description}</p><div className="product-meta"><span>Seller #{listing.seller_id}</span><span>{listing.stock} in stock</span></div></div>
                  {listing.faq && <details className="product-faq"><summary>Questions & details</summary><p className="plain-text">{listing.faq}</p></details>}
                  {listing.stock > 0 && listing.status === 'active' && <div className="product-action">{authenticated && session?.user.role === 'buyer' ? <button type="button" onClick={() => { setStarting(listing); setView('workspace') }}>Discuss this item</button> : !authenticated ? <a href="#account-settings">Sign in to start a conversation →</a> : <span className="hint">Buyer accounts can start conversations.</span>}</div>}
                </article>
              ))}</div>}
          </div>
          {!loading && !error && <nav className="pager" aria-label="Collection pages"><button type="button" className="secondary" disabled={page === 0} onClick={() => setPage(value => value - 1)}>Previous</button><span>Page {page + 1}</span><button type="button" className="secondary" disabled={listings.length < 20} onClick={() => setPage(value => value + 1)}>Next</button></nav>}
        </section>
        <aside className="coming-next"><span className="little-star" aria-hidden="true">✳</span><div><h2>A conversation starts something good.</h2><p>Sign in to ask a question, review an offer, or manage your marketplace activity.</p></div></aside></>}
      </main>
      <footer><span className="footer-brand">Digital Bazaar</span><span>Development preview · Synthetic data only</span></footer>
    </>
  )
}
