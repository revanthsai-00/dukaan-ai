import { useCallback, useEffect, useState } from 'react'
import { RefreshCw, Send } from 'lucide-react'
import { addExpense, getExpenses, type Expense } from '../lib/api'
import { EXPENSES_UPDATED_EVENT, notifyDailySummaryUpdated } from '../lib/inventoryEvents'
import './expenses.css'

const money = (value: string | number) => new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 2,
}).format(Number(value || 0))

export function ExpenseSection() {
  const [expenses, setExpenses] = useState<Expense[]>([])
  const [amount, setAmount] = useState('')
  const [category, setCategory] = useState('other')
  const [description, setDescription] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')

  const refresh = useCallback(async () => {
    setExpenses(await getExpenses())
  }, [])

  useEffect(() => {
    const handleExpensesUpdated = () => { refresh().catch((reason: Error) => setError(reason.message)) }
    window.addEventListener(EXPENSES_UPDATED_EVENT, handleExpensesUpdated)
    handleExpensesUpdated()
    return () => window.removeEventListener(EXPENSES_UPDATED_EVENT, handleExpensesUpdated)
  }, [refresh])

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const expense = await addExpense({ amount, category, description: description.trim() })
      setMessage(`Recorded ${money(expense.amount)} for ${expense.category}.`)
      setAmount('')
      setDescription('')
      notifyDailySummaryUpdated()
      await refresh()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not record expense.')
    } finally {
      setBusy(false)
    }
  }

  return <section className="expense-card" aria-labelledby="expense-heading">
    <div className="section-heading">
      <div><div className="eyebrow">SHOP SPENDING</div><h2 id="expense-heading">Expenses</h2></div>
      <button className="icon-button" onClick={() => refresh().catch((reason: Error) => setError(reason.message))} aria-label="Refresh expenses"><RefreshCw size={17}/></button>
    </div>
    <form className="expense-form" onSubmit={submit}>
      <label>Amount<input required type="number" min="0.01" step="0.01" value={amount} onChange={event => setAmount(event.target.value)} placeholder="₹"/></label>
      <label>Category<select value={category} onChange={event => setCategory(event.target.value)}><option value="rent">Rent</option><option value="utilities">Utilities</option><option value="wages">Wages</option><option value="transport">Transport</option><option value="other">Other</option></select></label>
      <label className="expense-description">Description<input required maxLength={500} value={description} onChange={event => setDescription(event.target.value)} placeholder="Shop electricity bill"/></label>
      <button type="submit" disabled={busy || !amount || !description.trim()}>{busy ? 'Saving…' : 'Add expense'} <Send size={14}/></button>
    </form>
    {message && <div className="notice success">{message}</div>}
    {error && <div className="notice error">{error}</div>}
    <div className="expense-list" aria-live="polite">
      {expenses.length === 0 ? <p className="expense-empty">No expenses recorded today.</p> : expenses.map(expense => <article className="expense-row" key={expense.id}>
        <span><b>{expense.description}</b><small>{expense.category}</small></span><strong>{money(expense.amount)}</strong>
      </article>)}
    </div>
  </section>
}
