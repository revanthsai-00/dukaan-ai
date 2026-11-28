import { useCallback, useEffect, useState } from 'react'
import { ArrowUpRight, AudioLines, IndianRupee, Mic, Package, RefreshCw, Send, Store } from 'lucide-react'
import { addSaleFromText, getSales, getSummary, type Sale, type Summary } from './lib/api'
import { notifyDailySummaryUpdated, notifyInventoryUpdated } from './lib/inventoryEvents'
import { StatCard } from './components/StatCard'
import { DailySummarySection } from './components/DailySummarySection'
import { InventorySection } from './components/InventorySection'
import { KhataSection } from './components/KhataSection'
import { SupplierSection } from './components/SupplierSection'
import { ExpenseSection } from './components/ExpenseSection'
import './styles.css'

const money = (value: string | number) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 }).format(Number(value || 0))

export default function App() {
  const [summary, setSummary] = useState<Summary>({ today_sales: '0', transactions: 0, currency: 'INR' })
  const [sales, setSales] = useState<Sale[]>([])
  const [command, setCommand] = useState('')
  const [paymentMethod, setPaymentMethod] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')

  const refresh = useCallback(async () => {
    const [nextSummary, nextSales] = await Promise.all([getSummary(), getSales()])
    setSummary(nextSummary); setSales(nextSales)
  }, [])
  useEffect(() => { refresh().catch((e: Error) => setError(e.message)) }, [refresh])

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!command.trim() || busy) return
    setBusy(true); setError(''); setMessage('')
    try {
      const sale = await addSaleFromText(command.trim(), paymentMethod)
      notifyInventoryUpdated()
      notifyDailySummaryUpdated()
      setMessage(`Recorded ${sale.quantity} × ${sale.product_name} · ${money(sale.total_amount)}`)
      setCommand('')
      setPaymentMethod('')
      await refresh()
    } catch (e) { setError(e instanceof Error ? e.message : 'Something went wrong.') }
    finally { setBusy(false) }
  }

  return <main className="app-shell">
    <header className="topbar">
      <div className="brand"><div className="brand-mark"><Store size={21}/></div><div><b>dukaan<span>ai</span></b><small>YOUR SHOP, SIMPLIFIED</small></div></div>
      <div className="topbar-right"><span className="live-dot"/> Local workspace <div className="avatar">D</div></div>
    </header>
    <section className="welcome"><div><div className="eyebrow">MONDAY · YOUR BUSINESS AT A GLANCE</div><h1>Good evening, <em>shop owner.</em></h1><p>One voice note is all it takes to keep your dukaan up to date.</p></div><div className="date-pill">Today <ArrowUpRight size={15}/></div></section>
    <section className="stats-grid">
      <StatCard label="TODAY'S SALES" value={money(summary.today_sales)} helper="Recorded transactions"/>
      <StatCard label="TRANSACTIONS" value={String(summary.transactions)} helper="Sales entries today"/>
      <StatCard label="AVERAGE SALE" value={money(summary.transactions ? Number(summary.today_sales) / summary.transactions : 0)} helper="Per transaction"/>
    </section>
    <DailySummarySection />
    <InventorySection />
    <SupplierSection />
    <ExpenseSection />
    <section className="workspace-grid">
      <div className="main-column">
        <section className="voice-card">
          <div className="voice-heading"><div><div className="eyebrow light">VOICE-POWERED BOOKKEEPING</div><h2>Tell Dukaan what happened.</h2><p>Speak in Telugu, English, or mix both. Wispr Flow types your words here.</p></div><div className="sound-icon"><AudioLines size={23}/></div></div>
          <form onSubmit={submit}>
            <label className="sr-only" htmlFor="command">Describe a sale</label>
            <textarea id="command" value={command} onChange={e => setCommand(e.target.value)} placeholder={'Try: “I sold 10 milk packets at 30 rupees each”\nOr dictate in Telugu using Wispr Flow…'} rows={3}/>
            <label className="payment-method" htmlFor="payment-method">Payment received
              <select id="payment-method" required value={paymentMethod} onChange={event => setPaymentMethod(event.target.value)}>
                <option value="" disabled>Choose payment method</option>
                <option value="cash">Cash</option>
                <option value="upi">UPI</option>
                <option value="card">Card</option>
                <option value="other">Other</option>
              </select>
            </label>
            <div className="composer-footer"><span><Mic size={14}/> Click the box, then use your Wispr Flow shortcut</span><button disabled={busy || !command.trim() || !paymentMethod} type="submit">{busy ? 'Saving…' : 'Record sale'} <Send size={15}/></button></div>
          </form>
          {message && <div className="notice success">✓ {message}</div>}{error && <div className="notice error">{error}</div>}
          <div className="examples"><span>TRY SAYING</span><button type="button" onClick={() => setCommand('Sold 10 milk packets at 30 rupees each')}>“Sold 10 milk packets at ₹30 each”</button><button type="button" onClick={() => setCommand('I sold 5 rice bags at 60 rupees each')}>“Sold 5 rice bags at ₹60 each”</button></div>
        </section>
        <section className="activity-card"><div className="section-heading"><div><div className="eyebrow">YOUR LATEST RECORDS</div><h2>Recent sales</h2></div><button className="icon-button" onClick={() => refresh().catch((e: Error) => setError(e.message))} aria-label="Refresh sales"><RefreshCw size={17}/></button></div>
          {sales.length === 0 ? <div className="empty"><div className="empty-icon"><Package size={23}/></div><b>No sales recorded yet</b><span>Your first voice transaction will show up here.</span></div> : <div className="sales-list">{sales.map(sale => <article className="sale-row" key={sale.id}><div className="product-icon"><IndianRupee size={17}/></div><div className="sale-info"><b>{sale.product_name}</b><span>{sale.quantity} × {money(sale.unit_price)} · {new Date(sale.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span></div><strong>{money(sale.total_amount)}</strong></article>)}</div>}
        </section>
        <KhataSection />
      </div>
      <aside className="side-column"><section className="tip-card"><div className="tip-label"><span>✦</span> QUICK TIP</div><h3>Talk like you normally do.</h3><p>No forms. No spreadsheets. Just tell Dukaan what happened, in the language you're comfortable with.</p><div className="tip-example">“Ramesh ki 500 rupees credit ichanu”</div><small>Khata asks for missing details and confirmation before saving.</small></section><section className="setup-card"><div className="setup-icon"><Mic size={19}/></div><b>Using Wispr Flow?</b><p>Click the voice input area, activate your Wispr Flow shortcut, speak naturally, then review the text before recording.</p><a href="https://wisprflow.ai/" target="_blank" rel="noreferrer">Get Wispr Flow <ArrowUpRight size={14}/></a></section></aside>
    </section>
    <footer>DUKAAN AI <span>·</span> BUILT FOR THE PEOPLE WHO KEEP INDIA RUNNING</footer>
  </main>
}
