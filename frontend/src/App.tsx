import { useEffect, useState } from 'react'
import { AuthRequestError, authCall, currentSession, getHealth, getListings, getNotices, type HumanSession, type Listing, type SecurityNotice } from './api'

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

function AccountPanel() {
  const [session, setSession] = useState<HumanSession | null>(null)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [secret, setSecret] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [ready, setReady] = useState(false)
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
      }).catch(() => { if (!controller.signal.aborted) setNoticeError(true) })
    }
    return () => controller.abort()
  }, [accountId, mfaRequired, noticeRefresh])
  useEffect(() => {
    const controller = new AbortController()
    currentSession(controller.signal).then(value => {
      if (!controller.signal.aborted) setSession(value)
    }).catch(() => {
      if (!controller.signal.aborted) setError('Account service unavailable. Refresh to try again.')
    }).finally(() => { if (!controller.signal.aborted) setReady(true) })
    return () => controller.abort()
  }, [])

  async function act(action: () => Promise<void>) {
    setError(''); setBusy(true)
    try { await action() } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Please try again.')
      if (cause instanceof AuthRequestError && cause.status === 401) {
        const current = await currentSession(new AbortController().signal).catch(() => null)
        setSession(current)
        if (!current) { setSecret(''); setCode('') }
      }
    } finally { setBusy(false) }
  }

  return <details className="account-panel">
    <summary>{session && !session.mfa_required ? `${session.user.name} · ${session.user.role}` : 'Sign in to your account'}</summary>
    {!ready ? <p>Checking your session...</p> : !session ?
      <form onSubmit={event => { event.preventDefault(); void act(async () => {
        setSession(await authCall<HumanSession>('login', { username, password }))
        setPassword(''); setSecret(''); setCode('')
      }) }}>
        <label>Username<input autoComplete="username" required value={username} onChange={event => setUsername(event.target.value)} /></label>
        <label>Password<input type="password" autoComplete="current-password" required value={password} onChange={event => setPassword(event.target.value)} /></label>
        <button disabled={busy}>Continue</button>
      </form> : session.mfa_required ? <div>
        <p>Signed in as <strong>{session.user.username}</strong>. Verify your authenticator to continue.</p>
        {session.enrollment_required && <>
          <button disabled={busy} onClick={() => void act(async () => {
            const enrollment = await authCall<{ secret: string }>('mfa/enroll', undefined, session.csrf_token)
            setSecret(enrollment.secret)
          })}>Set up authenticator</button>
          {secret && <p>Add this setup key in your authenticator app, then enter its six-digit code: <code className="setup-key">{secret}</code></p>}
        </>}
        <form onSubmit={event => { event.preventDefault(); void act(async () => {
          setSession(await authCall<HumanSession>('mfa/verify', { code }, session.csrf_token))
          setCode(''); setSecret('')
        }) }}>
          <label>Authenticator code<input inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} required value={code} onChange={event => setCode(event.target.value)} /></label>
          <button disabled={busy}>Verify</button>
        </form>
      </div> : <>
        <p>You are signed in as <strong>{session.user.username}</strong> with the <strong>{session.user.role}</strong> role. Role dashboards come in a later phase.</p>
        {session.user.role === 'seller' && <div>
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
      </>}
    {session && <button disabled={busy} onClick={() => void act(async () => {
      await authCall<void>('logout', undefined, session.csrf_token)
      setSession(null); setSecret(''); setCode('')
    })}>Sign out</button>}
    {error && <p role="alert">{error}</p>}
  </details>
}

export default function App() {
  const [listings, setListings] = useState<Listing[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError('')
    Promise.all([getHealth(controller.signal), getListings(controller.signal)])
      .then(([health, products]) => {
        if (health.status !== 'ok') throw new Error('API unavailable')
        setListings(products)
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) setError('We could not load the listings. Please try again shortly.')
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [attempt])

  return (
    <>
      <div className="demo-banner">LOCAL DEMO <span>Sample products. No real purchases.</span></div>
      <header className="site-header">
        <a href="/" className="brand" aria-label="Digital Bazaar home"><span className="brand-icon">db.</span>Digital Bazaar</a>
        <span className="header-note">A little discovery goes a long way.</span>
      </header>
      <main>
        <AccountPanel />
        <section className="intro" aria-labelledby="page-title">
          <p className="eyebrow">THE MARKETPLACE</p>
          <h1 id="page-title">Find your next<br /><em>great discovery.</em></h1>
          <p className="intro-copy">Explore the collection. Good things deserve a second look.</p>
        </section>
        <section aria-labelledby="collection-heading" className="collection">
          <div className="collection-header">
            <div><p className="eyebrow">CURATED FINDS</p><h2 id="collection-heading">The collection <span>{loading || error ? '' : `(${listings.length})`}</span></h2></div>
            <button onClick={() => setAttempt(value => value + 1)} disabled={loading} className="refresh">{loading ? 'Loading...' : 'Refresh collection'} <span aria-hidden="true">↻</span></button>
          </div>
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
                </article>
              ))}</div>}
          </div>
        </section>
        <aside className="coming-next"><span className="little-star" aria-hidden="true">✳</span><div><h2>A conversation starts something good.</h2><p>Negotiations and buyer accounts are coming in the next development phases.</p></div></aside>
      </main>
      <footer><span className="footer-brand">Digital Bazaar</span><span>Development preview · Synthetic data only</span></footer>
    </>
  )
}
