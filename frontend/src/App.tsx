import { useCallback, useEffect, useState } from 'react'
import { ArrowUpRight, IndianRupee, KeyRound, Mic, Package, RefreshCw, Store } from 'lucide-react'
import { getApiAccessToken, getAuthStatus, getSales, getSummary, setApiAccessToken, type Sale, type Summary } from './lib/api'
import { StatCard } from './components/StatCard'
import { DailySummarySection } from './components/DailySummarySection'
import { InventorySection } from './components/InventorySection'
import { KhataSection } from './components/KhataSection'
import { SupplierSection } from './components/SupplierSection'
import { ExpenseSection } from './components/ExpenseSection'
import { UniversalCommandSection } from './components/UniversalCommandSection'
import './styles.css'

const money = (value: string | number) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 }).format(Number(value || 0))

export default function App() {
  const [summary, setSummary] = useState<Summary>({ today_sales: '0', transactions: 0, currency: 'INR' })
  const [sales, setSales] = useState<Sale[]>([])
  const [error, setError] = useState('')
  const [authenticationRequired, setAuthenticationRequired] = useState(false)
  const [authenticated, setAuthenticated] = useState(false)
  const [authLoading, setAuthLoading] = useState(true)
  const [accessTokenInput, setAccessTokenInput] = useState('')

  const refresh = useCallback(async () => {
    const [nextSummary, nextSales] = await Promise.all([getSummary(), getSales()])
    setSummary(nextSummary); setSales(nextSales)
  }, [])
  useEffect(() => {
    let active = true
    async function initialize() {
      try {
        const status = await getAuthStatus()
        if (!active) return
        setAuthenticationRequired(status.required)
        const token = getApiAccessToken()
        if (status.required && !token) return
        try {
          await refresh()
          if (active) setAuthenticated(true)
        } catch (reason) {
          setApiAccessToken('')
          if (active) {
            setError(status.required
              ? 'The saved shop access token is invalid. Enter the owner token to continue.'
              : reason instanceof Error ? reason.message : 'Could not load shop data.')
            setAuthenticated(false)
          }
        }
      } catch (reason) {
        if (active) setError(reason instanceof Error ? reason.message : 'Could not check shop access.')
      } finally {
        if (active) setAuthLoading(false)
      }
    }
    void initialize()
    return () => { active = false }
  }, [refresh])

  async function unlockShop(event: React.FormEvent) {
    event.preventDefault()
    setError('')
    setApiAccessToken(accessTokenInput.trim())
    try {
      await refresh()
      setAuthenticated(true)
      setAccessTokenInput('')
    } catch (reason) {
      setApiAccessToken('')
      setError(reason instanceof Error
        ? reason.message
        : 'Access token was rejected or the shop API is unavailable.')
    }
  }

  function lockShop() {
    setApiAccessToken('')
    setAuthenticated(false)
    setSummary({ today_sales: '0', transactions: 0, currency: 'INR' })
    setSales([])
  }

  if (authLoading) {
    return <main className="app-shell"><section className="auth-gate"><Store size={26}/><h1>Loading your shop…</h1></section></main>
  }

  if (authenticationRequired && !authenticated) {
    return <main className="app-shell">
      <header className="topbar"><div className="brand"><div className="brand-mark"><Store size={21}/></div><div><b>dukaan<span>ai</span></b><small>YOUR SHOP, SIMPLIFIED</small></div></div></header>
      <section className="auth-gate">
        <div className="auth-gate-icon"><KeyRound size={20}/></div>
        <div className="eyebrow">OWNER ACCESS</div>
        <h1>Unlock your shop</h1>
        <p>Enter the shop access token configured by the owner or deployment administrator.</p>
        <form onSubmit={unlockShop}>
          <label htmlFor="shop-access-token">Shop access token</label>
          <input id="shop-access-token" type="password" autoComplete="current-password" value={accessTokenInput} onChange={event => setAccessTokenInput(event.target.value)} required />
          {error && <div className="notice error" role="alert">{error}</div>}
          <button type="submit">Unlock shop</button>
        </form>
      </section>
    </main>
  }

  return <main className="app-shell">
    <header className="topbar">
      <div className="brand"><div className="brand-mark"><Store size={21}/></div><div><b>dukaan<span>ai</span></b><small>YOUR SHOP, SIMPLIFIED</small></div></div>
      <div className="topbar-right"><span className="live-dot"/> Local workspace {authenticationRequired && <button className="auth-lock-button" onClick={lockShop}>Lock shop</button>}<div className="avatar">D</div></div>
    </header>
    <section className="welcome"><div><div className="eyebrow">MONDAY · YOUR BUSINESS AT A GLANCE</div><h1>Good evening, <em>shop owner.</em></h1><p>Record sales, stock, Khata and shop costs from one command box.</p></div><div className="date-pill">Today <ArrowUpRight size={15}/></div></section>
    <section className="stats-grid">
      <StatCard label="TODAY'S SALES" value={money(summary.today_sales)} helper="Recorded transactions"/>
      <StatCard label="TRANSACTIONS" value={String(summary.transactions)} helper="Sales entries today"/>
      <StatCard label="AVERAGE SALE" value={money(summary.transactions ? Number(summary.today_sales) / summary.transactions : 0)} helper="Per transaction"/>
    </section>
    {error && <div className="notice error">{error}</div>}
    <UniversalCommandSection onSaleRecorded={refresh} />
    <DailySummarySection />
    <InventorySection />
    <SupplierSection />
    <ExpenseSection />
    <section className="workspace-grid">
      <div className="main-column">
        <section className="activity-card"><div className="section-heading"><div><div className="eyebrow">YOUR LATEST RECORDS</div><h2>Recent sales</h2></div><button className="icon-button" onClick={() => refresh().catch((e: Error) => setError(e.message))} aria-label="Refresh sales"><RefreshCw size={17}/></button></div>
          {sales.length === 0 ? <div className="empty"><div className="empty-icon"><Package size={23}/></div><b>No sales recorded yet</b><span>Your first voice transaction will show up here.</span></div> : <div className="sales-list">{sales.map(sale => <article className="sale-row" key={sale.id}><div className="product-icon"><IndianRupee size={17}/></div><div className="sale-info"><b>{sale.product_name}</b><span>{sale.quantity} × {money(sale.unit_price)} · {new Date(sale.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span></div><strong>{money(sale.total_amount)}</strong></article>)}</div>}
        </section>
        <KhataSection />
      </div>
      <aside className="side-column"><section className="tip-card"><div className="tip-label"><span>✦</span> QUICK TIP</div><h3>Talk like you normally do.</h3><p>One command box routes your words to the right shop workflow. Review extracted details before saving.</p><div className="tip-example">“Ramesh ki 500 rupees credit ichanu”</div><small>Khata asks for missing details and confirmation before saving.</small></section><section className="setup-card"><div className="setup-icon"><Mic size={19}/></div><b>Using Wispr Flow?</b><p>Click the command box, activate your Wispr Flow shortcut, speak naturally, then review the text before sending.</p><a href="https://wisprflow.ai/" target="_blank" rel="noreferrer">Get Wispr Flow <ArrowUpRight size={14}/></a></section></aside>
    </section>
    <footer>DUKAAN AI <span>·</span> BUILT FOR THE PEOPLE WHO KEEP INDIA RUNNING</footer>
  </main>
}
