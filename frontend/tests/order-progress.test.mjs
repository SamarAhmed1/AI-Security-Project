import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import ts from 'typescript'

const source = await readFile(new URL('../src/OrderProgress.tsx', import.meta.url), 'utf8')
const { outputText } = ts.transpileModule(source, { compilerOptions: {
  target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext, jsx: ts.JsxEmit.ReactJSX,
} })
const compiled = outputText.replaceAll('"react/jsx-runtime"', JSON.stringify(import.meta.resolve('react/jsx-runtime')))
const { OrderProgress } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`)
const deal = { id: 42, price_cents: 65000, status: 'completed', payment_status: 'mock_escrowed',
  finance_required: true, finance_approved_by: 7,
  terms: { shipping: 'free', listing_ids: [1, 2], items: [{ id: 1, title: 'Camera' }, { id: 2, title: 'Lens' }] } }
const render = changes => renderToStaticMarkup(createElement(OrderProgress, { deal: { ...deal, ...changes } }))

test('completed stored payment shows receipt, shipment terms and an explicitly unsent email preview', () => {
  const html = render({})
  for (const text of ['Finance approved', 'Simulated payment secured', '$650.00', 'DEMO-42',
    'Simulated shipment created', 'Free shipping', 'Camera', 'Lens', 'No email was sent.', 'No money was transferred']) assert.ok(html.includes(text), text)
})

test('finance approval alone does not claim payment, shipment or confirmation email', () => {
  for (const status of ['finance_pending', 'ready_for_acceptance', 'rejected']) {
    const html = render({ status, payment_status: 'not_started', finance_approved_by: status === 'ready_for_acceptance' ? 7 : null })
    assert.ok(!html.includes('Simulated payment secured'))
    assert.ok(!html.includes('Simulated shipment created'))
    assert.ok(!html.includes('View confirmation email preview'))
  }
})

test('a completed status without a successful payment receipt is not enough', () => {
  assert.ok(!render({ payment_status: 'not_started' }).includes('Simulated payment secured'))
})

test('seller text in the preview is escaped and refunds do not look like new charges', () => {
  const html = render({ status: 'refunded', payment_status: 'mock_refunded',
    terms: { shipping: 'standard', items: [{ id: 1, title: '<img src=x onerror=alert(1)>' }] } })
  assert.ok(html.includes('&lt;img'))
  assert.ok(!html.includes('<img'))
  assert.ok(html.includes('Simulated payment refunded'))
  assert.ok(html.includes('Refund confirmation'))
  assert.ok(!html.includes('Simulated payment secured'))
})
