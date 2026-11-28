export const INVENTORY_UPDATED_EVENT = 'dukaan:inventory-updated'
export const DAILY_SUMMARY_UPDATED_EVENT = 'dukaan:daily-summary-updated'

export function notifyInventoryUpdated() {
  window.dispatchEvent(new Event(INVENTORY_UPDATED_EVENT))
}

export function notifyDailySummaryUpdated() {
  window.dispatchEvent(new Event(DAILY_SUMMARY_UPDATED_EVENT))
}
