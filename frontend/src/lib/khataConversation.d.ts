export type KeyValueStorage = Pick<Storage, 'getItem' | 'setItem'>
export function getOrCreateConversationId(storage: KeyValueStorage, createId?: () => string): string
export function pendingCreditLabel(pending: Record<string, unknown>): string
