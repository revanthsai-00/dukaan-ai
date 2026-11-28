import { useCallback, useEffect, useState } from 'react'
import { RefreshCw } from 'lucide-react'
import { getDailySummary, type DailySummary } from '../lib/api'
import { DAILY_SUMMARY_UPDATED_EVENT } from '../lib/inventoryEvents'
import './daily-summary.css'

const money = (value: string | number) => new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 2,
}).format(Number(value || 0))

export function DailySummarySection() {
  const [report, setReport] = useState<DailySummary | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const refresh = useCallback(async () => {
    setBusy(true)
    try {
      setReport(await getDailySummary())
      setError('')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load today’s report.')
    } finally {
      setBusy(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
    window.addEventListener(DAILY_SUMMARY_UPDATED_EVENT, refresh)
    return () => window.removeEventListener(DAILY_SUMMARY_UPDATED_EVENT, refresh)
  }, [refresh])

  return <section className="daily-summary-card" aria-labelledby="daily-summary-heading">
    <div className="section-heading">
      <div><div className="eyebrow">END-OF-DAY REPORT</div><h2 id="daily-summary-heading">Today’s cash summary</h2></div>
      <button className="icon-button" onClick={() => void refresh()} disabled={busy} aria-label="Refresh daily summary"><RefreshCw size={17}/></button>
    </div>
    {error && <div className="notice error">{error}</div>}
    {report && <>
      <p className="daily-summary-date">{new Date(`${report.business_date}T12:00:00`).toLocaleDateString('en-IN', { dateStyle: 'full', timeZone: 'Asia/Kolkata' })} · {report.transactions} sales recorded</p>
      <div className="daily-summary-total"><span>Total sales</span><strong>{money(report.sales_total)}</strong></div>
      <div className="daily-summary-grid">
        <div><span>Cash sales</span><strong>{money(report.cash_sales)}</strong></div>
        <div><span>UPI sales</span><strong>{money(report.upi_sales)}</strong></div>
        <div><span>Card sales</span><strong>{money(report.card_sales)}</strong></div>
        <div><span>Other payments</span><strong>{money(report.other_sales)}</strong></div>
        {Number(report.unclassified_sales) > 0 && <div><span>Older sales · method unknown</span><strong>{money(report.unclassified_sales)}</strong></div>}
        <div><span>Khata credit given · not cash received</span><strong>{money(report.credits_given)}</strong></div>
        <div><span>Khata repayments received</span><strong>{money(report.repayments_received)}</strong></div>
        <div><span>Expenses</span><strong>{money(report.expenses_total)}</strong></div>
        <div><span>Supplier payments made</span><strong>{money(report.supplier_payments)}</strong></div>
        <div><span>Estimated cost of goods sold</span><strong>{money(report.cost_of_goods_sold)}</strong></div>
        <div><span>Net receipts after recorded outflows</span><strong>{money(report.net_after_recorded_outflows)}</strong></div>
      </div>
      {report.cost_data_complete
        ? <div className="daily-profit"><span>Estimated gross profit <strong>{money(report.estimated_gross_profit ?? 0)}</strong></span><span>Estimated net profit <strong>{money(report.estimated_net_profit ?? 0)}</strong></span></div>
        : <p className="daily-summary-warning" role="status">Profit estimate is incomplete: supplier cost is missing for {money(report.unpriced_revenue)} of today’s sales/credit. Add those purchase costs to see profit.</p>}
      <p className="daily-summary-note">Profit uses weighted-average recorded supplier costs. This is a live report, not a locked day close.</p>
    </>}
  </section>
}
