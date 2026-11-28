import { useCallback, useEffect, useState } from 'react'
import { Plus, RefreshCw, Send } from 'lucide-react'
import {
  getSupplierLedger,
  getSuppliers,
  receiveSupplierPurchase,
  recordSupplierPayment,
  type Supplier,
  type SupplierLedgerEntry,
  type SupplierPurchaseItemInput,
} from '../lib/api'
import { SUPPLIERS_UPDATED_EVENT, notifyInventoryUpdated } from '../lib/inventoryEvents'
import './supplier.css'

const money = (value: string | number) => new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 2,
}).format(Number(value || 0))

const emptyItem = (): SupplierPurchaseItemInput => ({ product_name: '', quantity: '', unit_cost: '' })

export function SupplierSection() {
  const [suppliers, setSuppliers] = useState<Supplier[]>([])
  const [supplierName, setSupplierName] = useState('')
  const [items, setItems] = useState<SupplierPurchaseItemInput[]>([emptyItem()])
  const [amountPaid, setAmountPaid] = useState('0')
  const [selectedSupplier, setSelectedSupplier] = useState<number | null>(null)
  const [ledger, setLedger] = useState<SupplierLedgerEntry[]>([])
  const [paymentDrafts, setPaymentDrafts] = useState<Record<number, string>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')

  const refresh = useCallback(async () => {
    setSuppliers(await getSuppliers())
  }, [])

  useEffect(() => {
    const handleSuppliersUpdated = () => { refresh().catch((reason: Error) => setError(reason.message)) }
    window.addEventListener(SUPPLIERS_UPDATED_EVENT, handleSuppliersUpdated)
    handleSuppliersUpdated()
    return () => window.removeEventListener(SUPPLIERS_UPDATED_EVENT, handleSuppliersUpdated)
  }, [refresh])

  async function submitPurchase(event: React.FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const purchase = await receiveSupplierPurchase({
        supplier_name: supplierName.trim(),
        items,
        amount_paid: amountPaid,
      })
      setMessage(`Purchase recorded. ${money(purchase.amount_paid)} paid; ${money(purchase.outstanding)} remains due.`)
      setSupplierName('')
      setItems([emptyItem()])
      setAmountPaid('0')
      notifyInventoryUpdated()
      await refresh()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not record supplier purchase.')
    } finally {
      setBusy(false)
    }
  }

  async function openLedger(supplierId: number) {
    setSelectedSupplier(supplierId)
    setError('')
    try {
      setLedger(await getSupplierLedger(supplierId))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load supplier ledger.')
    }
  }

  async function submitPayment(supplierId: number) {
    const amount = paymentDrafts[supplierId]?.trim()
    if (!amount || busy) return
    setBusy(true)
    setError('')
    setMessage('')
    try {
      await recordSupplierPayment(supplierId, amount)
      setMessage('Supplier payment recorded.')
      setPaymentDrafts(current => ({ ...current, [supplierId]: '' }))
      await refresh()
      if (selectedSupplier === supplierId) await openLedger(supplierId)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not record supplier payment.')
    } finally {
      setBusy(false)
    }
  }

  function updateItem(index: number, field: keyof SupplierPurchaseItemInput, value: string) {
    setItems(current => current.map((item, itemIndex) => itemIndex === index ? { ...item, [field]: value } : item))
  }

  const selectedSupplierName = suppliers.find(supplier => supplier.id === selectedSupplier)?.name

  return <section className="supplier-card" aria-labelledby="supplier-heading">
    <div className="section-heading">
      <div><div className="eyebrow">PURCHASES & PAYABLES</div><h2 id="supplier-heading">Supplier ledger</h2></div>
      <button className="icon-button" onClick={() => refresh().catch((reason: Error) => setError(reason.message))} aria-label="Refresh suppliers"><RefreshCw size={17}/></button>
    </div>
    <p className="supplier-intro">Record stock bought from suppliers. Purchases increase inventory; amounts not yet paid show as outstanding.</p>
    <form className="supplier-purchase-form" onSubmit={submitPurchase}>
      <label>Supplier name<input required maxLength={160} value={supplierName} onChange={event => setSupplierName(event.target.value)} placeholder="e.g. Fresh Foods"/></label>
      <div className="supplier-items-heading"><b>Purchased items</b><button type="button" onClick={() => setItems(current => [...current, emptyItem()])}><Plus size={14}/> Add item</button></div>
      {items.map((item, index) => <div className="supplier-item-input" key={index}>
        <label>Product<input required maxLength={160} value={item.product_name} onChange={event => updateItem(index, 'product_name', event.target.value)} placeholder="Rice bags"/></label>
        <label>Quantity<input required type="number" min="0.001" step="0.001" value={item.quantity} onChange={event => updateItem(index, 'quantity', event.target.value)} placeholder="10"/></label>
        <label>Unit cost<input required type="number" min="0" step="0.01" value={item.unit_cost} onChange={event => updateItem(index, 'unit_cost', event.target.value)} placeholder="₹ per unit"/></label>
        {items.length > 1 && <button className="supplier-remove-item" type="button" aria-label={`Remove item ${index + 1}`} onClick={() => setItems(current => current.filter((_, itemIndex) => itemIndex !== index))}>Remove</button>}
      </div>)}
      <div className="supplier-purchase-footer">
        <label>Paid now<input required type="number" min="0" step="0.01" value={amountPaid} onChange={event => setAmountPaid(event.target.value)}/></label>
        <button type="submit" disabled={busy}>{busy ? 'Saving…' : 'Record purchase'} <Send size={14}/></button>
      </div>
    </form>
    {message && <div className="notice success">{message}</div>}
    {error && <div className="notice error">{error}</div>}
    <div className="supplier-list">
      {suppliers.length === 0 ? <p className="supplier-empty">No supplier purchases recorded yet.</p> : suppliers.map(supplier => <article className="supplier-row" key={supplier.id}>
        <div className="supplier-info"><b>{supplier.name}</b><span>{supplier.purchases} {supplier.purchases === 1 ? 'purchase' : 'purchases'} · Total {money(supplier.total_purchased)}</span><strong>Outstanding {money(supplier.outstanding)}</strong></div>
        <div className="supplier-actions">
          <button type="button" className="supplier-link" onClick={() => void openLedger(supplier.id)}>View ledger</button>
          {Number(supplier.outstanding) > 0 && <div className="supplier-payment-form">
            <label className="sr-only" htmlFor={`supplier-payment-${supplier.id}`}>Payment amount to {supplier.name}</label>
            <input id={`supplier-payment-${supplier.id}`} type="number" min="0.01" max={supplier.outstanding} step="0.01" placeholder="Payment amount" value={paymentDrafts[supplier.id] ?? ''} onChange={event => setPaymentDrafts(current => ({ ...current, [supplier.id]: event.target.value }))}/>
            <button type="button" disabled={busy || !paymentDrafts[supplier.id]} onClick={() => void submitPayment(supplier.id)}>Pay</button>
          </div>}
        </div>
      </article>)}
    </div>
    {selectedSupplierName && <section className="supplier-ledger" aria-live="polite">
      <div className="supplier-items-heading"><b>{selectedSupplierName} · ledger</b><button type="button" onClick={() => setSelectedSupplier(null)}>Close</button></div>
      {ledger.length === 0 ? <p className="supplier-empty">No ledger entries.</p> : ledger.map(entry => <article className="supplier-ledger-entry" key={`${entry.entry_type}-${entry.id}`}>
        <span><b>{entry.entry_type === 'purchase' ? 'Purchase' : 'Payment'}</b><small>{entry.description} · {new Date(entry.created_at).toLocaleDateString()}</small></span>
        <span><strong>{entry.entry_type === 'payment' ? '−' : ''}{money(entry.entry_type === 'payment' ? entry.amount : entry.amount_paid)}{entry.entry_type === 'purchase' ? ` paid of ${money(entry.amount)}` : ''}</strong><small>Due {money(entry.outstanding)}</small></span>
      </article>)}
    </section>}
  </section>
}
