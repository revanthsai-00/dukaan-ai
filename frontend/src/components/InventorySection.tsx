import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, Check, PackagePlus, RefreshCw, Send } from 'lucide-react'
import { getInventory, receiveInventory, type InventoryItem, updateInventoryThreshold } from '../lib/api'
import { INVENTORY_UPDATED_EVENT, notifyInventoryUpdated } from '../lib/inventoryEvents'
import './inventory.css'

const quantity = (value: string | number) => new Intl.NumberFormat('en-IN', { maximumFractionDigits: 3 }).format(Number(value || 0))
export function InventorySection() {
  const [items, setItems] = useState<InventoryItem[]>([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [editingThreshold, setEditingThreshold] = useState<number | null>(null)
  const [thresholdDraft, setThresholdDraft] = useState('')
  const [savingThreshold, setSavingThreshold] = useState(false)
  const lowStockItems = items.filter(item => Number(item.quantity_on_hand) <= Number(item.low_stock_threshold))

  const refresh = useCallback(async () => {
    setItems(await getInventory())
  }, [])

  useEffect(() => {
    refresh().catch((reason: Error) => setError(reason.message))
  }, [refresh])

  useEffect(() => {
    const handleInventoryUpdated = () => {
      refresh().catch((reason: Error) => setError(reason.message))
    }
    window.addEventListener(INVENTORY_UPDATED_EVENT, handleInventoryUpdated)
    return () => window.removeEventListener(INVENTORY_UPDATED_EVENT, handleInventoryUpdated)
  }, [refresh])

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!text.trim() || busy) return
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const receipt = await receiveInventory(text.trim())
      setMessage(`Stock updated: ${receipt.items.map(item => `${quantity(item.quantity_on_hand)} ${item.product_name}`).join(', ')} on hand.`)
      setText('')
      notifyInventoryUpdated()
      await refresh()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not update inventory.')
    } finally {
      setBusy(false)
    }
  }

  async function saveThreshold(itemId: number) {
    if (savingThreshold || thresholdDraft.trim() === '' || !Number.isFinite(Number(thresholdDraft)) || Number(thresholdDraft) < 0) return
    setSavingThreshold(true)
    setError('')
    try {
      const updatedItem = await updateInventoryThreshold(itemId, thresholdDraft)
      setItems(current => current.map(item => item.id === itemId ? updatedItem : item))
      setEditingThreshold(null)
      setMessage(`Low-stock alert updated for ${updatedItem.product_name}.`)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not update the low-stock alert.')
    } finally {
      setSavingThreshold(false)
    }
  }

  return <section className="inventory-card" aria-labelledby="inventory-heading">
    <div className="section-heading">
      <div><div className="eyebrow">STOCK ON HAND</div><h2 id="inventory-heading">Inventory</h2></div>
      <button className="icon-button" onClick={() => refresh().catch((reason: Error) => setError(reason.message))} aria-label="Refresh inventory"><RefreshCw size={17}/></button>
    </div>
    <p className="inventory-intro">Record received goods to add stock. Each sale or confirmed Khata credit deducts stock automatically.</p>
    <form className="inventory-receive" onSubmit={submit}>
      <label className="sr-only" htmlFor="inventory-received">Describe received stock</label>
      <textarea id="inventory-received" value={text} onChange={event => setText(event.target.value)} placeholder="Try: Received 100 rice bags and 50 oil tins"/>
      <button type="submit" disabled={busy || !text.trim()}>{busy ? 'Adding…' : 'Add received stock'} <Send size={14}/></button>
    </form>
    <div className="inventory-examples">
      <button type="button" onClick={() => setText('Received 100 rice bags and 50 oil tins')}>“Received 100 rice bags and 50 oil tins”</button>
      <button type="button" onClick={() => setText('Got 50 milk packets delivered')}>“Got 50 milk packets delivered”</button>
    </div>
    {message && <div className="notice success">{message}</div>}
    {error && <div className="notice error">{error}</div>}
    {lowStockItems.length > 0 && <div className="inventory-low-stock" role="status">
      <AlertTriangle size={17} aria-hidden="true"/>
      <span><strong>Low stock alert:</strong> {lowStockItems.length} {lowStockItems.length === 1 ? 'item is' : 'items are'} at or below their restock thresholds.</span>
    </div>}
    <div className="inventory-list" aria-live="polite">
      {items.length === 0
        ? <p className="inventory-empty"><PackagePlus size={18}/> No stock recorded. Describe your first received goods above.</p>
        : items.map(item => <article className="inventory-row" key={item.id}>
          <span className="inventory-product">
            {item.product_name}
            {Number(item.quantity_on_hand) <= Number(item.low_stock_threshold) && <span className="inventory-low-stock-badge">Low stock</span>}
          </span>
          <div className="inventory-quantity">
            <strong>{quantity(item.quantity_on_hand)}</strong>
            {editingThreshold === item.id ? <div className="inventory-threshold-editor">
              <label htmlFor={`threshold-${item.id}`}>Alert at</label>
              <input id={`threshold-${item.id}`} type="number" min="0" step="0.001" value={thresholdDraft} onChange={event => setThresholdDraft(event.target.value)} />
              <button type="button" disabled={savingThreshold || thresholdDraft.trim() === ''} onClick={() => void saveThreshold(item.id)} aria-label={`Save low-stock threshold for ${item.product_name}`}><Check size={14}/></button>
              <button type="button" disabled={savingThreshold} onClick={() => setEditingThreshold(null)}>Cancel</button>
            </div> : <button type="button" className="inventory-threshold-button" onClick={() => { setEditingThreshold(item.id); setThresholdDraft(item.low_stock_threshold) }}>Alert at {quantity(item.low_stock_threshold)}</button>}
          </div>
        </article>)}
    </div>
  </section>
}
