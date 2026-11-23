const CONVERSATION_KEY = 'dukaan-ai.khata-conversation-id'

export function getOrCreateConversationId(storage, createId = () => globalThis.crypto.randomUUID()) {
  const existing = storage.getItem(CONVERSATION_KEY)
  if (existing) return existing
  const id = createId()
  storage.setItem(CONVERSATION_KEY, id)
  return id
}

export function pendingCreditLabel(pending) {
  if (pending.transaction_type === 'repayment') {
    return [pending.customer_name, pending.amount ? `₹${pending.amount} repayment` : 'repayment amount needed'].filter(Boolean).join(' — ')
  }
  if (pending.items?.length) {
    return [pending.customer_name, pending.items.map(item => `${item.quantity} × ${item.product_name}`).join(', '), pending.amount ? `₹${pending.amount}` : ''].filter(Boolean).join(' — ')
  }
  const parts = [pending.customer_name, pending.quantity, pending.product_name]
    .filter(Boolean)
    .join(' · ')
  const amount = pending.amount ? `₹${pending.amount}` : ''
  return [parts, amount].filter(Boolean).join(' — ')
}
