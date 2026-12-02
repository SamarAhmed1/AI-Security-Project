import { afterEach, mock, test } from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import ts from 'typescript'

// Compile the real client in memory, using the project's existing compiler.
const source = await readFile(new URL('../src/api.ts', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } })
const api = await import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`)
const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
afterEach(() => mock.restoreAll())

test('marketplace writes send cookies, CSRF and idempotency without service credentials', async () => {
  const calls = []
  mock.method(globalThis, 'fetch', async (...args) => { calls.push(args); return json({ id: 1 }) })
  const result = await api.marketplaceCall('/offers/1/confirm', 'POST', undefined, 'csrf-test', 'same-command-key')
  assert.equal(result.id, 1)
  const [url, options] = calls[0]
  assert.equal(url, '/api/v1/offers/1/confirm')
  assert.equal(options.credentials, 'same-origin')
  assert.equal(options.cache, 'no-store')
  assert.equal(options.headers['X-CSRF-Token'], 'csrf-test')
  assert.equal(options.headers['Idempotency-Key'], 'same-command-key')
  assert.equal(options.headers.Authorization, undefined)
  assert.equal(options.headers['X-MCP-Key'], undefined)
  assert.equal(options.body, undefined)
})

test('uncertain commands keep the same key across other actions and get a fresh key after success', async () => {
  const calls = []; let fail = true
  mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push([url, options])
    if (fail) { fail = false; return json({ detail: 'Temporary service failure' }, 503) }
    return json({ id: calls.length })
  })
  const command = api.createMarketplaceClient('csrf-test')
  await assert.rejects(command('/negotiations', 'POST', { listing_id: 1 }), error => error.status === 503)
  await command('/admin/kill-switch', 'PUT', { paused: false })
  await command('/negotiations', 'POST', { listing_id: 1 })
  assert.equal(calls[0][1].headers['Idempotency-Key'], calls[2][1].headers['Idempotency-Key'])
  await command('/negotiations', 'POST', { listing_id: 1 })
  assert.notEqual(calls[2][1].headers['Idempotency-Key'], calls[3][1].headers['Idempotency-Key'])
})

test('connection failures keep the key and changed inputs receive different keys', async () => {
  const keys = []; let fail = true
  mock.method(globalThis, 'fetch', async (_url, options) => {
    keys.push(options.headers['Idempotency-Key'])
    if (fail) { fail = false; throw new TypeError('Connection lost') }
    return json({ id: 1 })
  })
  const command = api.createMarketplaceClient('csrf-test')
  await assert.rejects(command('/seller/listings/1', 'PATCH', { stock: 2 }), TypeError)
  await command('/seller/listings/1', 'PATCH', { stock: 3 })
  await command('/seller/listings/1', 'PATCH', { stock: 2 })
  assert.equal(keys[0], keys[2]); assert.notEqual(keys[0], keys[1])
})

test('workspace client refuses service routes and path traversal', async () => {
  const fetch = mock.method(globalThis, 'fetch', async () => json({}))
  for (const path of ['/internal/agent-runs/claim', '/internal', '/auth/login', '//external.example', '/listings/../internal/run', '/listings/%2e%2e/internal/run']) {
    await assert.rejects(api.marketplaceCall(path, 'POST', {}, 'csrf-test', 'example-key'))
  }
  assert.equal(fetch.mock.callCount(), 0)
})

test('protected session expiry is distinct from incorrect login credentials', async () => {
  mock.method(globalThis, 'fetch', async () => json({ detail: 'Invalid username or password' }, 401))
  await assert.rejects(api.apiRead('/negotiations', new AbortController().signal), error => error.status === 401 && error.message.includes('session expired'))
  await assert.rejects(api.authCall('login', { username: 'buyer', password: 'wrong' }), error => error.status === 401 && error.message === 'Invalid username or password')
  assert.equal(await api.currentSession(new AbortController().signal), null)
})

test('validation responses never display echoed password or OTP input', async () => {
  mock.method(globalThis, 'fetch', async () => json({ detail: [{ input: 'secret-password-and-code', loc: ['body', 'password'] }] }, 422))
  await assert.rejects(api.authCall('password', {}), error => error.status === 422 && !error.message.includes('secret-password-and-code') && error.message.includes('check the fields'))
})

test('reads are abortable and never reuse cached protected data', async () => {
  const controller = new AbortController()
  mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/v1/deals?limit=20&offset=20')
    assert.equal(options.signal, controller.signal)
    assert.equal(options.cache, 'no-store')
    assert.equal(options.credentials, 'same-origin')
    return json([])
  })
  assert.deepEqual(await api.apiRead('/deals?limit=20&offset=20', controller.signal), [])
})

test('successful empty responses and throttling are handled cleanly', async () => {
  let attempt = 0
  mock.method(globalThis, 'fetch', async () => ++attempt === 1 ? new Response(null, { status: 204 }) : json({}, 429))
  assert.equal(await api.authCall('logout', undefined, 'csrf-test'), undefined)
  await assert.rejects(api.marketplaceCall('/negotiations/1/messages', 'POST', { content: 'Hello' }, 'csrf-test', 'test-key'), error => error.status === 429 && error.message.includes('Please wait'))
})
