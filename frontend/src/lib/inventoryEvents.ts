export const INVENTORY_UPDATED_EVENT = 'dukaan:inventory-updated'
export const DAILY_SUMMARY_UPDATED_EVENT = 'dukaan:daily-summary-updated'
export const SUPPLIERS_UPDATED_EVENT = 'dukaan:suppliers-updated'
export const EXPENSES_UPDATED_EVENT = 'dukaan:expenses-updated'
export const KHATA_UPDATED_EVENT = 'dukaan:khata-updated'

export function notifyInventoryUpdated() {
  window.dispatchEvent(new Event(INVENTORY_UPDATED_EVENT))
}

export function notifyDailySummaryUpdated() {
  window.dispatchEvent(new Event(DAILY_SUMMARY_UPDATED_EVENT))
}

export function notifySuppliersUpdated() {
  window.dispatchEvent(new Event(SUPPLIERS_UPDATED_EVENT))
}

export function notifyExpensesUpdated() {
  window.dispatchEvent(new Event(EXPENSES_UPDATED_EVENT))
}
