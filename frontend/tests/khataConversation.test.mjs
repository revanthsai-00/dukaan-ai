import assert from 'node:assert/strict'
import test from 'node:test'
import { getOrCreateConversationId, pendingCreditLabel } from '../src/lib/khataConversation.js'

test('reuses the persisted conversation id across page loads', () => {
  const values = new Map()
  const storage = {
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => { values.set(key, value) },
  }
  let created = 0
  const createId = () => `conversation-${++created}`

  assert.equal(getOrCreateConversationId(storage, createId), 'conversation-1')
  assert.equal(getOrCreateConversationId(storage, createId), 'conversation-1')
  assert.equal(created, 1)
})

test('formats the pending credit details for the Khata panel', () => {
  assert.equal(
    pendingCreditLabel({ customer_name: 'Ramesh', quantity: '5', product_name: 'rice bags', amount: '500.00' }),
    'Ramesh · 5 · rice bags — ₹500.00',
  )
})

test('formats a pending repayment without product details', () => {
  assert.equal(
    pendingCreditLabel({ transaction_type: 'repayment', customer_name: 'Ramesh', amount: '200.00' }),
    'Ramesh — ₹200.00 repayment',
  )
})
