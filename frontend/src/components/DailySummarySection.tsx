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
  const [period, setPeriod] = useState('1')
  const [customDays, setCustomDays] = useState('14')
  const selectedDays = period === 'custom' ? Number(customDays) : Number(period)

  const refresh = useCallback(async () => {
    if (!Number.isInteger(selectedDays) || selectedDays < 1 || selectedDays > 3650) {
      setReport(null)
      setError('')
      return
    }
    setBusy(true)
    try {
      setReport(await getDailySummary(selectedDays))
      setError('')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load today’s report.')
    } finally {
      setBusy(false)
    }
  }, [selectedDays])

  useEffect(() => {
    void refresh()
    window.addEventListener(DAILY_SUMMARY_UPDATED_EVENT, refresh)
    return () => window.removeEventListener(DAILY_SUMMARY_UPDATED_EVENT, refresh)
  }, [refresh])

  return <section className="daily-summary-card" aria-labelledby="daily-summary-heading">
    <div className="section-heading">
      <div><div className="eyebrow">SHOP REPORT</div><h2 id="daily-summary-heading">{selectedDays === 1 ? 'Today’s cash summary' : 'Shop summary'}</h2></div>
      <button className="icon-button" onClick={() => void refresh()} disabled={busy} aria-label="Refresh daily summary"><RefreshCw size={17}/></button>
    </div>
    <div className="daily-report-controls">
      <label htmlFor="daily-report-period">Report period</label>
      <select
        id="daily-report-period"
        value={period}
        onChange={event => setPeriod(event.target.value)}
        disabled={busy}
      >
        <option value="1">Today</option>
        <option value="7">Last 7 days (weekly)</option>
        <option value="30">Last 30 days (monthly)</option>
        <option value="365">Last 365 days (yearly)</option>
        <option value="custom">Custom number of days</option>
      </select>
      {period === 'custom' && <>
        <label className="sr-only" htmlFor="daily-report-custom-days">Custom number of days</label>
        <input
          id="daily-report-custom-days"
          type="number"
          min="1"
          max="3650"
          step="1"
          value={customDays}
          onChange={event => setCustomDays(event.target.value)}
          disabled={busy}
        />
      </>}
      {period === 'custom' && (!Number.isInteger(selectedDays) || selectedDays < 1 || selectedDays > 3650)
        && <span className="daily-report-validation">Enter a number from 1 to 3,650.</span>}
    </div>
    {error && <div className="notice error">{error}</div>}
    {report && <>
      <p className="daily-summary-date">
        {report.period_days === 1
          ? new Date(`${report.period_end}T12:00:00`).toLocaleDateString('en-IN', { dateStyle: 'full', timeZone: 'Asia/Kolkata' })
          : `${new Date(`${report.period_start}T12:00:00`).toLocaleDateString('en-IN')} – ${new Date(`${report.period_end}T12:00:00`).toLocaleDateString('en-IN')}`}
        {' · '}{report.transactions} sales recorded
      </p>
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
        : <p className="daily-summary-warning" role="status">Profit estimate is incomplete: supplier cost is missing for {money(report.unpriced_revenue)} of sales/credit in this period. Add those purchase costs to see profit.</p>}
      <p className="daily-summary-note">Profit uses weighted-average recorded supplier costs. This is a live report, not a locked day close.</p>
    </>}
  </section>
}
