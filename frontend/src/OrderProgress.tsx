import type { Deal } from './api'

const money = (cents: number) => new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(cents / 100)

/** Render stored demo results; never imply that money or email was sent. */
export function OrderProgress({ deal }: { deal: Deal }) {
  const released = deal.payment_status === 'mock_released'
  const awaitingDelivery = deal.status === 'awaiting_delivery'
  const paid = (released || deal.payment_status === 'mock_escrowed') && deal.status === 'completed'
  const refunded = deal.payment_status === 'mock_refunded' && deal.status === 'refunded'
  const finished = paid || refunded
  const shipmentCreated = awaitingDelivery || finished
  const rejected = deal.status === 'rejected'
  const financePending = deal.status === 'finance_pending'
  const approved = deal.finance_approved_by != null
  const reference = `DEMO-${deal.id}`
  return <section className="order-progress" aria-label={`Checkout progress for order ${deal.id}`}>
    <div className="section-heading"><h4>{finished ? 'Order receipt' : 'Checkout progress'}</h4><span className="demo-label">Simulation</span></div>
    <ol className="order-steps">
      <li data-done="true"><span className="step-marker" aria-hidden="true">✓</span><div><strong>Offer confirmed</strong><p>Your item, price and delivery terms are recorded.</p></div></li>
      {deal.finance_required && <li data-done={approved}><span className="step-marker" aria-hidden="true">{approved ? '✓' : '·'}</span><div><strong>{rejected ? 'Finance declined' : approved ? 'Finance approved' : 'Awaiting finance approval'}</strong><p>{financePending ? 'Payment and shipment wait for this review.' : rejected ? 'No payment or shipment was completed.' : 'The approver reviewed the stored terms.'}</p></div></li>}
      <li data-done={shipmentCreated}><span className="step-marker" aria-hidden="true">{shipmentCreated ? '✓' : '·'}</span><div><strong>{refunded ? 'Simulated payment refunded' : released ? 'Simulated funds released' : awaitingDelivery ? 'Simulated funds held in escrow' : paid ? 'Simulated payment secured' : rejected ? 'Payment not started' : 'Payment pending'}</strong><p>{shipmentCreated ? `${money(deal.price_cents)} · Reference ${reference}` : financePending ? 'Waiting for finance approval.' : rejected ? 'This offer was declined.' : deal.status === 'ready_for_payment' ? 'Continue to the payment page to enter your demo card details.' : 'Waiting for checkout authorization.'}</p></div></li>
      <li data-done={shipmentCreated}><span className="step-marker" aria-hidden="true">{shipmentCreated ? '✓' : '·'}</span><div><strong>{released ? 'Simulated delivery confirmed' : shipmentCreated ? 'Simulated shipment created' : 'Shipment not created'}</strong><p>{shipmentCreated ? `${deal.terms.shipping === 'free' ? 'Free shipping' : 'Standard delivery'} · ${deal.terms.listing_ids?.length ?? deal.terms.items?.length ?? 1} item(s). No carrier booking or tracking.` : 'Shipment is created only after simulated payment succeeds.'}</p></div></li>
    </ol>
    {finished && <details className="email-preview"><summary>View confirmation email preview</summary>
      <div className="email-preview-body"><p className="hint">Preview only · No email was sent.</p>
        <p><strong>Subject:</strong> {refunded ? 'Refund confirmation' : 'Order confirmation'} — {reference}</p>
        <p>{refunded ? 'Your simulated full refund is complete.' : 'Thank you. Your order is confirmed and the simulated payment is secured.'}</p>
        <ul>{deal.terms.items?.map(item => <li key={item.id}>{item.title}</li>)}</ul>
        <p>{refunded ? 'Refund total' : 'Order total'}: <strong>{money(deal.price_cents)}</strong><br />Delivery terms: {deal.terms.shipping === 'free' ? 'Free shipping' : 'Standard delivery'}</p>
        <p className="hint">This is a demo receipt. No money was transferred and no parcel was dispatched.</p>
      </div>
    </details>}
  </section>
}
