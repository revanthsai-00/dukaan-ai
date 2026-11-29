import { useEffect, useState } from 'react'
import { AudioLines, Check, Plus, Send, X } from 'lucide-react'
import {
  addExpense,
  addManualSale,
  getInventory,
  getSuppliers,
  getCreditConversation,
  parseAssistantCommand,
  queryShopData,
  receiveReviewedInventory,
  receiveSupplierPurchase,
  recordSupplierPayment,
  sendCreditMessage,
  updateInventoryThreshold,
  type AssistantCommand,
  type AssistantIntent,
  type CreditConversation,
  type SupplierPurchaseItemInput,
} from '../lib/api'
import { getOrCreateConversationId } from '../lib/khataConversation.js'
import {
  KHATA_UPDATED_EVENT,
  notifyDailySummaryUpdated,
  notifyExpensesUpdated,
  notifyInventoryUpdated,
  notifySuppliersUpdated,
} from '../lib/inventoryEvents'
import './universal-command.css'

type ReviewDraft = Omit<AssistantCommand, 'quantity' | 'unit_price' | 'amount' | 'amount_paid' | 'low_stock_threshold' | 'items'> & {
  quantity: string
  unit_price: string
  amount: string
  amount_paid: string
  low_stock_threshold: string
  items: SupplierPurchaseItemInput[] | null
  raw_text: string
}

const intentLabels: Record<AssistantIntent, string> = {
  sale: 'Sale',
  stock_receipt: 'Stock received',
  inventory_threshold: 'Inventory alert threshold',
  khata: 'Customer Khata',
  supplier_purchase: 'Supplier purchase',
  supplier_payment: 'Supplier payment',
  expense: 'Shop expense',
  data_question: 'Shop data question',
  unknown: 'Needs clarification',
}

const categories = ['rent', 'utilities', 'wages', 'transport', 'other'] as const

function toDraft(command: AssistantCommand, rawText: string): ReviewDraft {
  return {
    ...command,
    quantity: String(command.quantity ?? ''),
    unit_price: String(command.unit_price ?? ''),
    amount: String(command.amount ?? ''),
    amount_paid: String(command.amount_paid ?? '0'),
    low_stock_threshold: String(command.low_stock_threshold ?? ''),
    items: command.items?.map(item => ({
      product_name: item.product_name,
      quantity: String(item.quantity),
      unit_cost: item.unit_cost == null ? '' : String(item.unit_cost),
    })) ?? null,
    category: command.category ?? (command.intent === 'expense' ? 'other' : null),
    raw_text: rawText,
  }
}

function numberIs(value: string, predicate: (number: number) => boolean) {
  const parsed = Number(value)
  return value.trim() !== '' && Number.isFinite(parsed) && predicate(parsed)
}

export function UniversalCommandSection({ onSaleRecorded }: { onSaleRecorded: () => Promise<void> }) {
  const [conversationId] = useState(() => getOrCreateConversationId(window.localStorage))
  const [text, setText] = useState('')
  const [reportPeriod, setReportPeriod] = useState('7')
  const [customReportDays, setCustomReportDays] = useState('14')
  const [draft, setDraft] = useState<ReviewDraft | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [questionAnswer, setQuestionAnswer] = useState('')
  const [questionRows, setQuestionRows] = useState<Array<Record<string, string | number | null>>>([])
  const [khataActive, setKhataActive] = useState(false)
  const [khataResult, setKhataResult] = useState<CreditConversation | null>(null)

  useEffect(() => {
    getCreditConversation(conversationId).then(conversation => {
      if (conversation.pending) {
        setKhataActive(true)
        setKhataResult(conversation)
      }
    }).catch((reason: Error) => setError(reason.message))
  }, [conversationId])

  async function sendKhataMessage(messageText: string) {
    const result = await sendCreditMessage(conversationId, messageText)
    setKhataActive(result.status === 'pending' || result.status === 'awaiting_confirmation')
    setKhataResult(result)
    setMessage('')
    if (result.status === 'confirmed') {
      notifyDailySummaryUpdated()
      if (result.credit) notifyInventoryUpdated()
    }
    window.dispatchEvent(new Event(KHATA_UPDATED_EVENT))
  }

  async function processCommand(commandText: string) {
    if (!commandText || busy) return
    setBusy(true)
    setError('')
    setMessage('')
    setQuestionAnswer('')
    setQuestionRows([])
    try {
      if (khataActive) {
        await sendKhataMessage(commandText)
        setText('')
        return
      }
      const parsed = await parseAssistantCommand(commandText)
      setDraft(toDraft(parsed, commandText))
      setText('')
      if (parsed.intent === 'data_question') {
        const answer = await queryShopData(commandText)
        setQuestionAnswer(answer.answer)
        setQuestionRows(answer.rows)
      } else if (parsed.intent === 'khata') {
        await sendKhataMessage(commandText)
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not understand that shop command.')
    } finally {
      setBusy(false)
    }
  }

  function interpretCommand(event: React.FormEvent) {
    event.preventDefault()
    void processCommand(text.trim())
  }

  function requestShopReport() {
    const days = reportPeriod === 'custom' ? Number(customReportDays) : Number(reportPeriod)
    if (!Number.isInteger(days) || days < 1 || days > 3650 || busy) return
    void processCommand(
      days === 1
        ? "Give me today's shop summary"
        : `Give me a shop summary for the last ${days} days`,
    )
  }

  async function confirmKhata() {
    if (!khataResult || busy) return
    setBusy(true)
    setError('')
    try {
      await sendKhataMessage('confirm')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not confirm the Khata entry.')
    } finally {
      setBusy(false)
    }
  }

  async function cancelKhata() {
    if (!khataResult || busy) return
    setBusy(true)
    setError('')
    try {
      await sendKhataMessage('cancel')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not cancel the Khata draft.')
    } finally {
      setBusy(false)
    }
  }

  function updateItem(index: number, field: keyof SupplierPurchaseItemInput, value: string) {
    setDraft(current => current?.items
      ? { ...current, items: current.items.map((item, itemIndex) => itemIndex === index ? { ...item, [field]: value } : item) }
      : current)
  }

  function canSave(): boolean {
    if (!draft) return false
    if (draft.intent === 'sale') {
      return Boolean(draft.product_name?.trim() && draft.payment_method)
        && numberIs(draft.quantity, value => value > 0)
        && numberIs(draft.unit_price, value => value >= 0)
    }
    if (draft.intent === 'stock_receipt') {
      return Boolean(draft.items?.length)
        && draft.items!.every(item => item.product_name.trim() && numberIs(item.quantity, value => value > 0))
    }
    if (draft.intent === 'inventory_threshold') {
      return Boolean(draft.product_name?.trim())
        && numberIs(draft.low_stock_threshold, value => value >= 0)
    }
    if (draft.intent === 'expense') {
      return numberIs(draft.amount, value => value > 0) && Boolean(draft.category && draft.description?.trim())
    }
    if (draft.intent === 'supplier_purchase') {
      return Boolean(draft.supplier_name?.trim() && draft.items?.length)
        && draft.items!.every(item => item.product_name.trim()
          && numberIs(item.quantity, value => value > 0)
          && numberIs(item.unit_cost ?? '', value => value >= 0))
        && numberIs(draft.amount_paid, value => value >= 0)
    }
    if (draft.intent === 'supplier_payment') {
      return Boolean(draft.supplier_name?.trim()) && numberIs(draft.amount, value => value > 0)
    }
    return false
  }

  async function saveReviewedCommand() {
    if (!draft || !canSave() || busy) return
    setBusy(true)
    setError('')
    setMessage('')
    try {
      if (draft.intent === 'sale') {
        const sale = await addManualSale({
          product_name: draft.product_name!.trim(),
          quantity: draft.quantity,
          unit_price: draft.unit_price,
          payment_method: draft.payment_method!,
          source_text: draft.raw_text,
        })
        setMessage(`Sale recorded: ${sale.quantity} × ${sale.product_name} · ₹${sale.total_amount}.`)
        setDraft(null)
        notifyInventoryUpdated()
        notifyDailySummaryUpdated()
        try {
          await onSaleRecorded()
        } catch (reason) {
          setError(`Sale was saved, but the dashboard did not refresh: ${reason instanceof Error ? reason.message : 'Refresh failed.'}`)
        }
      } else if (draft.intent === 'stock_receipt') {
        const result = await receiveReviewedInventory(draft.items!.map(item => ({
          product_name: item.product_name.trim(),
          quantity: item.quantity,
        })))
        setMessage(`Stock updated: ${result.items.map(item => `${item.quantity_on_hand} ${item.product_name}`).join(', ')} on hand.`)
        notifyInventoryUpdated()
      } else if (draft.intent === 'inventory_threshold') {
        const inventory = await getInventory()
        const normalizedName = draft.product_name!.trim().replace(/\s+/g, ' ').toLocaleLowerCase()
        const matches = inventory.filter(item => item.product_name.trim().replace(/\s+/g, ' ').toLocaleLowerCase() === normalizedName)
        if (matches.length !== 1) {
          throw new Error(matches.length ? 'More than one product matches that name.' : `No tracked inventory item named "${draft.product_name}" was found.`)
        }
        await updateInventoryThreshold(matches[0].id, draft.low_stock_threshold)
        setMessage(`Low-stock alert for ${matches[0].product_name} is now set to ${draft.low_stock_threshold}.`)
        notifyInventoryUpdated()
      } else if (draft.intent === 'expense') {
        const expense = await addExpense({
          amount: draft.amount,
          category: draft.category!,
          description: draft.description!.trim(),
        })
        setMessage(`Expense recorded: ₹${expense.amount} for ${expense.category}.`)
        notifyDailySummaryUpdated()
        notifyExpensesUpdated()
      } else if (draft.intent === 'supplier_purchase') {
        const purchase = await receiveSupplierPurchase({
          supplier_name: draft.supplier_name!.trim(),
          items: draft.items!.map(item => ({
            product_name: item.product_name.trim(),
            quantity: item.quantity,
            unit_cost: item.unit_cost ?? '',
          })),
          amount_paid: draft.amount_paid,
        })
        setMessage(`Supplier purchase recorded. ₹${purchase.amount_paid} paid; ₹${purchase.outstanding} remains due.`)
        notifyInventoryUpdated()
        notifySuppliersUpdated()
      } else if (draft.intent === 'supplier_payment') {
        const suppliers = await getSuppliers()
        const name = draft.supplier_name!.trim().replace(/\s+/g, ' ').toLocaleLowerCase()
        const matches = suppliers.filter(supplier => supplier.name.trim().replace(/\s+/g, ' ').toLocaleLowerCase() === name)
        if (matches.length !== 1) {
          throw new Error(matches.length ? 'More than one supplier matches that name; open the supplier ledger and choose the correct one.' : `No supplier named "${draft.supplier_name}" has a recorded balance.`)
        }
        await recordSupplierPayment(matches[0].id, draft.amount)
        setMessage(`Payment of ₹${draft.amount} recorded for ${matches[0].name}.`)
        notifyDailySummaryUpdated()
        notifySuppliersUpdated()
      }
      setDraft(null)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not save the reviewed command.')
    } finally {
      setBusy(false)
    }
  }

  function dismissDraft() {
    setDraft(null)
    setMessage('')
    setQuestionAnswer('')
    setQuestionRows([])
    setError('')
  }

  return <section className="voice-card universal-command-card" aria-labelledby="universal-command-heading">
    <div className="universal-command-heading">
      <div>
        <div className="eyebrow light">ONE COMMAND FOR YOUR SHOP</div>
        <h2 id="universal-command-heading">Tell Dukaan what happened.</h2>
        <p>Describe a sale, stock receipt, Khata entry, supplier purchase, payment, expense, change an inventory alert, or ask about your shop.</p>
      </div>
      <div className="universal-command-icon"><AudioLines size={23}/></div>
    </div>
    <form onSubmit={interpretCommand}>
      <div className="report-period-picker">
        <div className="report-period-controls">
          <label htmlFor="shop-report-period">Report period</label>
          <select
            id="shop-report-period"
            value={reportPeriod}
            onChange={event => setReportPeriod(event.target.value)}
            disabled={busy}
          >
            <option value="1">Today</option>
            <option value="7">Last 7 days (weekly)</option>
            <option value="30">Last 30 days (monthly)</option>
            <option value="365">Last 365 days (yearly)</option>
            <option value="custom">Custom number of days</option>
          </select>
          {reportPeriod === 'custom' && <>
            <label className="sr-only" htmlFor="custom-shop-report-days">Custom number of days</label>
            <input
              id="custom-shop-report-days"
              type="number"
              min="1"
              max="3650"
              step="1"
              value={customReportDays}
              onChange={event => setCustomReportDays(event.target.value)}
              aria-label="Custom number of days"
              disabled={busy}
            />
          </>}
        </div>
        <button
          type="button"
          className="report-period-button"
          onClick={requestShopReport}
          disabled={busy || (reportPeriod === 'custom' && (!Number.isInteger(Number(customReportDays)) || Number(customReportDays) < 1 || Number(customReportDays) > 3650))}
        >
          {busy ? 'Loading…' : 'Get shop report'}
        </button>
      </div>
      <label className="sr-only" htmlFor="universal-shop-command">Describe what happened in your shop</label>
      <textarea
        id="universal-shop-command"
        maxLength={2000}
        value={text}
        onChange={event => setText(event.target.value)}
        placeholder={'Try: “Sold 4 rice bags at 60 each, UPI” · “How much rice is left?”\n“Weekly sales report” · “Monthly shop summary” · “Sales for last 14 days”'}
        rows={3}
      />
      <div className="universal-command-footer">
        <span><AudioLines size={14}/> Type naturally or use your dictation tool; review details before saving.</span>
        <button type="submit" disabled={busy || !text.trim()}>{busy ? 'Working…' : khataActive ? 'Continue Khata' : 'Understand command'} <Send size={14}/></button>
      </div>
    </form>
    {error && <div className="notice error">{error}</div>}
    {message && <div className="notice success">✓ {message}</div>}
    {questionAnswer && <div className="assistant-answer"><b>Shop data</b><p>{questionAnswer}</p>
      {questionRows.length > 0 && <div className="assistant-data-rows">{questionRows.map((row, index) => <article key={`${String(row.product_name ?? row.customer_name ?? 'row')}-${index}`}>
        {Object.entries(row).map(([key, value]) => <span key={key}><b>{key.replace(/_/g, ' ')}:</b> {String(value ?? '—')}</span>)}
      </article>)}</div>}
    </div>}
    {draft && draft.intent !== 'khata' && draft.intent !== 'data_question' && draft.intent !== 'unknown' && <section className="assistant-review" aria-live="polite">
      <div className="assistant-review-heading">
        <div><span className="assistant-intent">Routed to {intentLabels[draft.intent]}</span><h3>Review before saving</h3></div>
        <button type="button" className="assistant-dismiss" onClick={dismissDraft} aria-label="Discard command review"><X size={16}/></button>
      </div>
      {draft.reply && <p className="assistant-parser-reply">{draft.reply}</p>}
      {draft.intent === 'sale' && <>
        <label>Product<input value={draft.product_name ?? ''} onChange={event => setDraft({ ...draft, product_name: event.target.value })}/></label>
        <div className="assistant-fields-row">
          <label>Quantity<input type="number" min="0.001" step="0.001" value={draft.quantity} onChange={event => setDraft({ ...draft, quantity: event.target.value })}/></label>
          <label>Unit price<input type="number" min="0" step="0.01" value={draft.unit_price} onChange={event => setDraft({ ...draft, unit_price: event.target.value })}/></label>
          <label>Payment method<select value={draft.payment_method ?? ''} onChange={event => setDraft({ ...draft, payment_method: event.target.value as ReviewDraft['payment_method'] })}><option value="">Choose</option><option value="cash">Cash</option><option value="upi">UPI</option><option value="card">Card</option><option value="other">Other</option></select></label>
        </div>
      </>}
      {draft.intent === 'stock_receipt' && <div className="assistant-item-list">
        {(draft.items ?? []).map((item, index) => <div className="assistant-fields-row" key={index}>
          <label>Product<input value={item.product_name} onChange={event => updateItem(index, 'product_name', event.target.value)}/></label>
          <label>Quantity<input type="number" min="0.001" step="0.001" value={item.quantity} onChange={event => updateItem(index, 'quantity', event.target.value)}/></label>
          <button type="button" className="assistant-remove" aria-label={`Remove product ${index + 1}`} onClick={() => setDraft({ ...draft, items: draft.items?.filter((_, itemIndex) => itemIndex !== index) ?? [] })}><X size={14}/></button>
        </div>)}
        <button type="button" className="assistant-add-item" onClick={() => setDraft({ ...draft, items: [...(draft.items ?? []), { product_name: '', quantity: '', unit_cost: '' }] })}><Plus size={14}/> Add product</button>
      </div>}
      {draft.intent === 'inventory_threshold' && <>
        <label>Tracked product<input value={draft.product_name ?? ''} onChange={event => setDraft({ ...draft, product_name: event.target.value })}/></label>
        <label>Alert when stock is at or below<input type="number" min="0" step="0.001" value={draft.low_stock_threshold} onChange={event => setDraft({ ...draft, low_stock_threshold: event.target.value })}/></label>
      </>}
      {draft.intent === 'expense' && <>
        <div className="assistant-fields-row">
          <label>Amount<input type="number" min="0.01" step="0.01" value={draft.amount} onChange={event => setDraft({ ...draft, amount: event.target.value })}/></label>
          <label>Category<select value={draft.category ?? 'other'} onChange={event => setDraft({ ...draft, category: event.target.value as ReviewDraft['category'] })}>{categories.map(category => <option value={category} key={category}>{category[0].toUpperCase() + category.slice(1)}</option>)}</select></label>
        </div>
        <label>Description<input value={draft.description ?? ''} onChange={event => setDraft({ ...draft, description: event.target.value })}/></label>
      </>}
      {draft.intent === 'supplier_purchase' && <>
        <label>Supplier<input value={draft.supplier_name ?? ''} onChange={event => setDraft({ ...draft, supplier_name: event.target.value })}/></label>
        <div className="assistant-item-list">
          {(draft.items ?? []).map((item, index) => <div className="assistant-fields-row" key={index}>
            <label>Product<input value={item.product_name} onChange={event => updateItem(index, 'product_name', event.target.value)}/></label>
            <label>Quantity<input type="number" min="0.001" step="0.001" value={item.quantity} onChange={event => updateItem(index, 'quantity', event.target.value)}/></label>
            <label>Unit cost<input type="number" min="0" step="0.01" value={item.unit_cost ?? ''} onChange={event => updateItem(index, 'unit_cost', event.target.value)}/></label>
            <button type="button" className="assistant-remove" aria-label={`Remove product ${index + 1}`} onClick={() => setDraft({ ...draft, items: draft.items?.filter((_, itemIndex) => itemIndex !== index) ?? [] })}><X size={14}/></button>
          </div>)}
          <button type="button" className="assistant-add-item" onClick={() => setDraft({ ...draft, items: [...(draft.items ?? []), { product_name: '', quantity: '', unit_cost: '' }] })}><Plus size={14}/> Add product</button>
        </div>
        <label>Paid now<input type="number" min="0" step="0.01" value={draft.amount_paid} onChange={event => setDraft({ ...draft, amount_paid: event.target.value })}/></label>
      </>}
      {draft.intent === 'supplier_payment' && <>
        <label>Supplier<input value={draft.supplier_name ?? ''} onChange={event => setDraft({ ...draft, supplier_name: event.target.value })}/></label>
        <label>Payment amount<input type="number" min="0.01" step="0.01" value={draft.amount} onChange={event => setDraft({ ...draft, amount: event.target.value })}/></label>
      </>}
      <div className="assistant-review-actions">
        <button type="button" className="assistant-cancel" onClick={dismissDraft} disabled={busy}>Discard</button>
        <button type="button" onClick={() => void saveReviewedCommand()} disabled={busy || !canSave()}>{busy ? 'Saving…' : 'Confirm and save'} <Check size={15}/></button>
      </div>
    </section>}
    {khataResult && <section className="assistant-review assistant-khata-review" aria-live="polite">
      <div className="assistant-review-heading"><div><span className="assistant-intent">Routed to Customer Khata</span><h3>{khataResult.status === 'awaiting_confirmation' ? 'Confirm this entry' : 'Khata conversation'}</h3></div><button type="button" className="assistant-dismiss" onClick={() => { setKhataResult(null); setKhataActive(false) }} aria-label="Close Khata response"><X size={16}/></button></div>
      <p>{khataResult.reply}</p>
      {khataResult.pending && <div className="assistant-khata-pending"><b>Not saved yet</b><span>{khataResult.pending.customer_name ?? 'Customer needed'} · {khataResult.pending.amount ? `₹${khataResult.pending.amount}` : 'amount needed'}</span></div>}
      <div className="assistant-review-actions">
        {khataResult.pending && <button type="button" className="assistant-cancel" onClick={() => void cancelKhata()} disabled={busy}>Cancel draft</button>}
        {khataResult.status === 'awaiting_confirmation' && <button type="button" onClick={() => void confirmKhata()} disabled={busy}>{busy ? 'Saving…' : 'Confirm Khata'} <Check size={15}/></button>}
      </div>
    </section>}
    {draft?.intent === 'unknown' && <div className="assistant-answer"><b>Could not route that command</b><p>{draft.reply || 'Try describing a sale, received stock, customer credit or repayment, supplier purchase/payment, an expense, or a question about your shop.'}</p></div>}
    <p className="assistant-footnote">AI prepares a draft; review it before saving. Khata entries keep their separate confirmation step. Dictation is converted to text by your device/tool; Dukaan AI does not record audio.</p>
  </section>
}
