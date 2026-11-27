const API = import.meta.env.VITE_API_BASE_URL ?? ''
export type Sale = { id: number; product_name: string; quantity: string; unit_price: string; total_amount: string; source_text: string; created_at: string }
export type Summary = { today_sales: string; transactions: number; currency: string }
export type InventoryItem = { id: number; product_name: string; quantity_on_hand: string; updated_at: string }
export type InventoryReceipt = { items: InventoryItem[] }
export type CreditItem = { product_name: string; quantity: string; unit_price: string }
export type Credit = { id: number; customer_id: number; customer_name: string; product_name: string; quantity: string; unit_price: string; amount: string; source_text: string; created_at: string; items: CreditItem[] | null }
export type Repayment = { id: number; customer_id: number; customer_name: string; amount: string; source_text: string; created_at: string }
export type CustomerBalance = { customer_id: number; customer_name: string; outstanding: string; transactions: number }
export type KhataHistoryEntry = { id: number; entry_type: 'credit' | 'repayment'; amount: string; running_balance: string; product_name: string | null; quantity: string | null; unit_price: string | null; items: CreditItem[] | null; source_text: string; created_at: string }
export type CustomerKhata = { customer_id: number; customer_name: string; outstanding: string; entries: KhataHistoryEntry[] }
export type CreditPending = { transaction_type?: 'credit' | 'repayment'; customer_name?: string | null; amount?: string | null; product_name?: string | null; quantity?: string | null; unit_price?: string | null; items?: CreditItem[] | null; source_text?: string }
export type CreditConversation = { conversation_id: string; status: string; reply: string; pending: CreditPending | null; credit: Credit | null; repayment: Repayment | null }
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API}${path}`, { ...init, headers: { 'Content-Type': 'application/json', ...init?.headers } })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`)
  return data as T
}
export const getSummary = () => request<Summary>('/api/summary')
export const getSales = () => request<Sale[]>('/api/sales')
export const addSaleFromText = (text: string) => request<Sale>('/api/sales/voice', { method: 'POST', body: JSON.stringify({ text }) })
export const getInventory = () => request<InventoryItem[]>('/api/inventory')
export const receiveInventory = (text: string) => request<InventoryReceipt>('/api/inventory/receive', { method: 'POST', body: JSON.stringify({ text }) })
export const sendCreditMessage = (conversation_id: string, text: string) => request<CreditConversation>('/api/khata/conversation', { method: 'POST', body: JSON.stringify({ conversation_id, text }) })
export const getCreditConversation = (conversation_id: string) => request<CreditConversation>(`/api/khata/conversation/${encodeURIComponent(conversation_id)}`)
export const getCustomerBalances = () => request<CustomerBalance[]>('/api/khata/customers')
export const getCustomerKhata = (customerId: number) => request<CustomerKhata>(`/api/khata/customers/${customerId}`)
export const getCreditTransactions = () => request<Credit[]>('/api/khata/credits')
export const getRepayments = () => request<Repayment[]>('/api/khata/repayments')
