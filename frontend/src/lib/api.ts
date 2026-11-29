const API = import.meta.env.VITE_API_BASE_URL ?? ''
const ACCESS_TOKEN_KEY = 'dukaan-shop-access-token'
export type Sale = { id: number; product_name: string; quantity: string; unit_price: string; total_amount: string; payment_method: string | null; source_text: string; created_at: string }
export type Summary = { today_sales: string; transactions: number; currency: string }
export type DailySummary = { business_date: string; period_start: string; period_end: string; period_days: number; sales_total: string; transactions: number; cash_sales: string; upi_sales: string; card_sales: string; other_sales: string; unclassified_sales: string; credits_given: string; repayments_received: string; expenses_total: string; supplier_payments: string; cost_of_goods_sold: string; estimated_gross_profit: string | null; estimated_net_profit: string | null; cost_data_complete: boolean; unpriced_revenue: string; net_after_recorded_outflows: string }
export type Expense = { id: number; amount: string; category: string; description: string; expense_date: string; created_at: string }
export type InventoryItem = { id: number; product_name: string; quantity_on_hand: string; low_stock_threshold: string; updated_at: string }
export type InventoryReceipt = { items: InventoryItem[] }
export type InventoryReceiptDraft = { items: Array<{ product_name: string; quantity: string }>; reply: string }
export type Supplier = { id: number; name: string; total_purchased: string; outstanding: string; purchases: number }
export type SupplierPurchaseItemInput = { product_name: string; quantity: string; unit_cost: string }
export type SupplierPurchaseInput = { supplier_name: string; items: SupplierPurchaseItemInput[]; amount_paid: string }
export type SupplierLedgerEntry = { id: number; entry_type: 'purchase' | 'payment'; amount: string; amount_paid: string; outstanding: string; description: string; created_at: string }
export type AssistantItem = { product_name: string; quantity: string; unit_cost?: string | null }
export type AssistantIntent = 'sale' | 'stock_receipt' | 'inventory_threshold' | 'khata' | 'supplier_purchase' | 'supplier_payment' | 'expense' | 'data_question' | 'unknown'
export type AssistantCommand = { intent: AssistantIntent; reply: string; product_name: string | null; quantity: string | null; unit_price: string | null; payment_method: 'cash' | 'upi' | 'card' | 'other' | null; low_stock_threshold: string | null; items: AssistantItem[] | null; supplier_name: string | null; amount: string | null; amount_paid: string | null; category: 'rent' | 'utilities' | 'wages' | 'transport' | 'other' | null; description: string | null }
export type CreditItem = { product_name: string; quantity: string; unit_price: string }
export type Credit = { id: number; customer_id: number; customer_name: string; product_name: string; quantity: string; unit_price: string; amount: string; due_date: string | null; source_text: string; created_at: string; items: CreditItem[] | null }
export type Repayment = { id: number; customer_id: number; customer_name: string; amount: string; source_text: string; created_at: string }
export type CustomerBalance = { customer_id: number; customer_name: string; outstanding: string; transactions: number }
export type CustomerDueReminder = { customer_id: number; customer_name: string; balance_outstanding: string; outstanding: string; overdue_amount: string; due_soon_amount: string; next_due_date: string; last_reminded_at: string | null }
export type KhataHistoryEntry = { id: number; entry_type: 'credit' | 'repayment'; amount: string; running_balance: string; product_name: string | null; quantity: string | null; unit_price: string | null; items: CreditItem[] | null; due_date: string | null; source_text: string; created_at: string }
export type CustomerKhata = { customer_id: number; customer_name: string; outstanding: string; entries: KhataHistoryEntry[] }
export type CreditPending = { transaction_type?: 'credit' | 'repayment'; customer_name?: string | null; amount?: string | null; product_name?: string | null; quantity?: string | null; unit_price?: string | null; items?: CreditItem[] | null; source_text?: string }
export type CreditConversation = { conversation_id: string; status: string; reply: string; pending: CreditPending | null; credit: Credit | null; repayment: Repayment | null }
export type DataQuery = { answer: string; rows: Array<Record<string, string | number | null>> }
export type VoiceSaleReview = { intent: string; product_name: string | null; quantity: string | null; unit_price: string | null; payment_method: 'cash' | 'upi' | 'card' | 'other'; source_text: string; reply: string }

export const getApiAccessToken = () => typeof window === 'undefined' ? '' : window.sessionStorage.getItem(ACCESS_TOKEN_KEY) ?? ''
export const setApiAccessToken = (token: string) => {
  if (typeof window !== 'undefined') {
    if (token) window.sessionStorage.setItem(ACCESS_TOKEN_KEY, token)
    else window.sessionStorage.removeItem(ACCESS_TOKEN_KEY)
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getApiAccessToken()
  const response = await fetch(`${API}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init?.headers,
    },
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`)
  return data as T
}
export const getAuthStatus = () => request<{ required: boolean }>('/api/auth/status')
export const getSummary = () => request<Summary>('/api/summary')
export const getDailySummary = (periodDays = 1) => request<DailySummary>(`/api/daily-summary?period_days=${periodDays}`)
export const getExpenses = () => request<Expense[]>('/api/expenses')
export const addExpense = (expense: { amount: string; category: string; description: string }) => request<Expense>('/api/expenses', { method: 'POST', body: JSON.stringify(expense) })
export const parseAssistantCommand = (text: string) => request<AssistantCommand>('/api/assistant/command', { method: 'POST', body: JSON.stringify({ text }) })
export const queryShopData = (question: string) => request<DataQuery>('/api/khata/query', { method: 'POST', body: JSON.stringify({ question }) })
export const getSales = () => request<Sale[]>('/api/sales')
export const addSaleFromText = (text: string, payment_method: 'cash' | 'upi' | 'card' | 'other') => request<VoiceSaleReview>('/api/sales/voice', { method: 'POST', body: JSON.stringify({ text, payment_method }) })
export const confirmVoiceSale = (sale: { product_name: string; quantity: string; unit_price: string; payment_method: 'cash' | 'upi' | 'card' | 'other'; source_text: string }) => request<Sale>('/api/sales/voice/confirm', { method: 'POST', body: JSON.stringify(sale) })
export const addManualSale = (sale: { product_name: string; quantity: string; unit_price: string; payment_method: 'cash' | 'upi' | 'card' | 'other'; source_text: string }) => request<Sale>('/api/sales/manual', { method: 'POST', body: JSON.stringify(sale) })
export const getInventory = () => request<InventoryItem[]>('/api/inventory')
export const updateInventoryThreshold = (itemId: number, low_stock_threshold: string) => request<InventoryItem>(`/api/inventory/${itemId}/threshold`, { method: 'PATCH', body: JSON.stringify({ low_stock_threshold }) })
export const receiveInventory = (text: string) => request<InventoryReceiptDraft>('/api/inventory/receive', { method: 'POST', body: JSON.stringify({ text }) })
export const receiveReviewedInventory = (items: AssistantItem[]) => request<InventoryReceipt>('/api/inventory/receive/reviewed', { method: 'POST', body: JSON.stringify({ items }) })
export const getSuppliers = () => request<Supplier[]>('/api/suppliers')
export const getSupplierLedger = (supplierId: number) => request<SupplierLedgerEntry[]>(`/api/suppliers/${supplierId}/ledger`)
export const receiveSupplierPurchase = (payload: SupplierPurchaseInput) => request<{ id: number; supplier_id: number; total_amount: string; amount_paid: string; outstanding: string; created_at: string }>('/api/suppliers/purchases', { method: 'POST', body: JSON.stringify(payload) })
export const recordSupplierPayment = (supplierId: number, amount: string) => request<void>(`/api/suppliers/${supplierId}/payments`, { method: 'POST', body: JSON.stringify({ amount }) })
export const sendCreditMessage = (conversation_id: string, text: string) => request<CreditConversation>('/api/khata/conversation', { method: 'POST', body: JSON.stringify({ conversation_id, text }) })
export const getCreditConversation = (conversation_id: string) => request<CreditConversation>(`/api/khata/conversation/${encodeURIComponent(conversation_id)}`)
export const getCustomerBalances = () => request<CustomerBalance[]>('/api/khata/customers')
export const getCustomerDueReminders = () => request<CustomerDueReminder[]>('/api/khata/due')
export const markCustomerReminded = (customerId: number) => request<{ customer_id: number; last_reminded_at: string }>(`/api/khata/customers/${customerId}/reminded`, { method: 'POST' })
export const getCustomerKhata = (customerId: number) => request<CustomerKhata>(`/api/khata/customers/${customerId}`)
export const getCreditTransactions = () => request<Credit[]>('/api/khata/credits')
export const getRepayments = () => request<Repayment[]>('/api/khata/repayments')
