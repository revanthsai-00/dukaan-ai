import { useCallback, useEffect, useState } from 'react'
import { ArrowUpRight, RefreshCw, Send } from 'lucide-react'
import {
  getCreditConversation,
  getCreditTransactions,
  getCustomerBalances,
  getCustomerDueReminders,
  getCustomerKhata,
  getRepayments,
  markCustomerReminded,
  sendCreditMessage,
  type Credit,
  type CreditPending,
  type CustomerBalance,
  type CustomerDueReminder,
  type CustomerKhata,
  type Repayment,
} from '../lib/api'
import { getOrCreateConversationId, pendingCreditLabel } from '../lib/khataConversation.js'
import { KHATA_UPDATED_EVENT, notifyDailySummaryUpdated, notifyInventoryUpdated } from '../lib/inventoryEvents'
import './khata.css'

const money = (value: string | number) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 }).format(Number(value || 0))
const formatDate = (value: string) => new Date(`${value}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })
type ChatLine = { role: 'you' | 'dukaan'; text: string }

export function KhataSection() {
  const [conversationId] = useState(() => getOrCreateConversationId(window.localStorage))
  const [balances, setBalances] = useState<CustomerBalance[]>([])
  const [dueReminders, setDueReminders] = useState<CustomerDueReminder[]>([])
  const [credits, setCredits] = useState<Credit[]>([])
  const [repayments, setRepayments] = useState<Repayment[]>([])
  const [pending, setPending] = useState<CreditPending | null>(null)
  const [selectedCustomer, setSelectedCustomer] = useState<CustomerKhata | null>(null)
  const [loadingCustomer, setLoadingCustomer] = useState<number | null>(null)
  const [markingCustomer, setMarkingCustomer] = useState<number | null>(null)
  const [status, setStatus] = useState('idle')
  const [reply, setReply] = useState('Record credit or repayment in Telugu, English, or Roman Telugu. I’ll ask for anything missing, then ask you to confirm.')
  const [lines, setLines] = useState<ChatLine[]>([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const refresh = useCallback(async () => {
    const [nextBalances, nextDueReminders, nextCredits, nextRepayments, conversation] = await Promise.all([
      getCustomerBalances(), getCustomerDueReminders(), getCreditTransactions(), getRepayments(), getCreditConversation(conversationId),
    ])
    setBalances(nextBalances)
    setDueReminders(nextDueReminders)
    setCredits(nextCredits)
    setRepayments(nextRepayments)
    setPending(conversation.pending)
    setStatus(conversation.status)
    if (conversation.pending) setReply(`Pending credit restored: ${pendingCreditLabel(conversation.pending)}. Continue with a correction, or confirm/cancel when ready.`)
  }, [conversationId])

  useEffect(() => {
    const handleKhataUpdated = () => { refresh().catch((e: Error) => setError(e.message)) }
    window.addEventListener(KHATA_UPDATED_EVENT, handleKhataUpdated)
    refresh().catch((e: Error) => setError(e.message))
    return () => window.removeEventListener(KHATA_UPDATED_EVENT, handleKhataUpdated)
  }, [refresh])

  async function send(message: string) {
    const clean = message.trim()
    if (!clean || busy) return
    setBusy(true); setError(''); setText('')
    setLines(current => [...current, { role: 'you', text: clean }])
    try {
      const result = await sendCreditMessage(conversationId, clean)
      setPending(result.pending)
      setStatus(result.status)
      setReply(result.reply)
      setLines(current => [...current, { role: 'dukaan', text: result.reply }])
      if (result.status === 'confirmed') {
        notifyDailySummaryUpdated()
        if (result.credit) notifyInventoryUpdated()
      }
      if (result.status === 'confirmed' || result.status === 'cancelled') await refresh()
      else if (result.status === 'awaiting_confirmation') await refreshLists()
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not update Khata.') }
    finally { setBusy(false) }
  }

  async function refreshLists() {
    const [nextBalances, nextDueReminders, nextCredits, nextRepayments] = await Promise.all([getCustomerBalances(), getCustomerDueReminders(), getCreditTransactions(), getRepayments()])
    setBalances(nextBalances); setDueReminders(nextDueReminders); setCredits(nextCredits); setRepayments(nextRepayments)
  }

  async function markFollowedUp(customerId: number) {
    setMarkingCustomer(customerId)
    setError('')
    try {
      await markCustomerReminded(customerId)
      setDueReminders(await getCustomerDueReminders())
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not mark customer followed up.') }
    finally { setMarkingCustomer(null) }
  }

  async function openCustomer(customerId: number) {
    setLoadingCustomer(customerId); setError('')
    try { setSelectedCustomer(await getCustomerKhata(customerId)) }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not load customer history.') }
    finally { setLoadingCustomer(null) }
  }

  return <section className="khata-card" aria-labelledby="khata-heading">
    <div className="section-heading">
      <div><div className="eyebrow">CUSTOMER CREDIT LEDGER</div><h2 id="khata-heading">Khata</h2></div>
      <button className="icon-button" onClick={() => refresh().catch((e: Error) => setError(e.message))} aria-label="Refresh Khata"><RefreshCw size={17}/></button>
    </div>
    <p className="khata-intro">Record credit or repayments in Telugu, English, or Roman Telugu. Try “Ramesh ki 500 rupees credit ichanu” or “Ramesh 200 rupees ichadu.”</p>
    <div className="khata-chat" aria-live="polite">
      {lines.length === 0 && <p className="khata-reply">{reply}</p>}
      {lines.map((line, index) => <p className={`chat-line ${line.role}`} key={`${index}-${line.role}`}><b>{line.role === 'you' ? 'You' : 'Dukaan'}</b>{line.text}</p>)}
      {pending && <div className="pending-credit"><b>Pending {pending.transaction_type === 'repayment' ? 'repayment' : 'credit'} · not saved</b><span>{pendingCreditLabel(pending) || 'Details needed'}</span>{pending.unit_price && <span>Unit price {money(pending.unit_price)}</span>}</div>}
    </div>
    {error && <div className="notice error">{error}</div>}
    <form className="khata-composer" onSubmit={event => { event.preventDefault(); void send(text) }}>
      <label className="sr-only" htmlFor="khata-command">Credit conversation message</label>
      <textarea id="khata-command" value={text} onChange={event => setText(event.target.value)} placeholder="Ramesh ki 500 rupees credit ichanu… or Ramesh 200 ichadu…" rows={2}/>
      <div className="khata-actions">
        <button type="button" className="khata-secondary" disabled={!pending || busy} onClick={() => void send('cancel')}>Cancel pending</button>
        {status === 'awaiting_confirmation' && <button type="button" className="khata-secondary" disabled={busy} onClick={() => void send('confirm')}>Confirm {pending?.transaction_type === 'repayment' ? 'repayment' : 'credit'}</button>}
        <button type="submit" disabled={busy || !text.trim()}>{busy ? 'Sending…' : 'Send'} <Send size={14}/></button>
      </div>
    </form>
    <div className="khata-ledgers">
      <section className="khata-due-section">
        <div className="khata-subheading"><b>Due &amp; overdue follow-ups</b><span>Next 7 days</span></div>
        <p className="khata-reminder-note">Owner-only reminders. No message is sent to customers. New credit is due in 30 days by default.</p>
        {dueReminders.length === 0 ? <p className="khata-empty">No outstanding credit is due within the next 7 days.</p> : dueReminders.map(customer => <article className="khata-due-row" key={customer.customer_id}>
          <div className="khata-due-details"><b>{customer.customer_name}</b><span>{Number(customer.overdue_amount) > 0 && `Overdue ${money(customer.overdue_amount)} · `}{Number(customer.due_soon_amount) > 0 && `Due soon ${money(customer.due_soon_amount)} · `}due {formatDate(customer.next_due_date)}</span><small>Total outstanding {money(customer.balance_outstanding)}{customer.last_reminded_at ? ` · Followed up ${new Date(customer.last_reminded_at).toLocaleDateString('en-IN')}` : ''}</small></div>
          <button type="button" className="history-close" disabled={markingCustomer === customer.customer_id} onClick={() => void markFollowedUp(customer.customer_id)}>{markingCustomer === customer.customer_id ? 'Saving…' : 'Mark followed up'}</button>
        </article>)}
      </section>
      <section><div className="khata-subheading"><b>Outstanding balances</b><span>{balances.length} customers</span></div>
        {balances.length === 0 ? <p className="khata-empty">No customer credit recorded.</p> : balances.map(customer => <button className="balance-row customer-button" type="button" onClick={() => void openCustomer(customer.customer_id)} key={customer.customer_id}><span>{customer.customer_name}<small>{customer.transactions} credit {customer.transactions === 1 ? 'entry' : 'entries'} · View history</small></span><strong>{loadingCustomer === customer.customer_id ? 'Loading…' : money(customer.outstanding)}</strong></button>)}
      </section>
      <section><div className="khata-subheading"><b>Recent credit</b><span>Latest entries</span></div>
        {credits.length === 0 ? <p className="khata-empty">Confirmed credit entries will appear here.</p> : credits.slice(0, 5).map(credit => <div className="balance-row credit-row" key={credit.id}><span>{credit.customer_name}<small>{credit.items?.length ? credit.items.map(item => `${item.quantity} × ${item.product_name}`).join(', ') : `${credit.quantity} × ${credit.product_name}`}</small></span><strong>{money(credit.amount)}</strong></div>)}
      </section>
      <section><div className="khata-subheading"><b>Recent repayments</b><span>Latest payments</span></div>
        {repayments.length === 0 ? <p className="khata-empty">Confirmed repayments will appear here.</p> : repayments.slice(0, 5).map(repayment => <div className="balance-row credit-row" key={repayment.id}><span>{repayment.customer_name}<small>Customer payment received</small></span><strong className="repayment-amount">−{money(repayment.amount)}</strong></div>)}
      </section>
    </div>
    {selectedCustomer && <section className="customer-history" aria-live="polite">
      <div className="khata-subheading"><div><b>{selectedCustomer.customer_name}'s Khata</b><span>Current balance {money(selectedCustomer.outstanding)}</span></div><button className="history-close" type="button" onClick={() => setSelectedCustomer(null)}>Close</button></div>
      <div className="history-list">{selectedCustomer.entries.map(entry => <article className={`history-entry ${entry.entry_type}`} key={`${entry.entry_type}-${entry.id}`}><div><b>{entry.entry_type === 'credit' ? 'Credit given' : 'Repayment received'}</b><span>{entry.entry_type === 'credit' ? entry.items?.length ? entry.items.map(item => `${item.quantity} × ${item.product_name} at ${money(item.unit_price)}`).join(', ') : `${entry.quantity} × ${entry.product_name} at ${money(entry.unit_price ?? '0')}` : 'Customer payment'} · {new Date(entry.created_at).toLocaleDateString()}</span><small>“{entry.source_text}”</small></div><div><strong className={entry.entry_type === 'repayment' ? 'repayment-amount' : ''}>{entry.entry_type === 'repayment' ? '−' : '+'}{money(entry.amount)}</strong><small>Balance {money(entry.running_balance)}</small></div></article>)}</div>
    </section>}
    <a className="khata-help" href="#khata-heading"><ArrowUpRight size={14}/> Pending details stay available when you return to this dashboard.</a>
  </section>
}
