/** Messages the user sent while a main turn runs, held in the browser until it ends (FR-044). */

export interface QueuedMessage {
  localId: number
  text: string
}

export interface QueueState {
  items: QueuedMessage[]
  nextId: number
}

export type QueueAction =
  | { type: 'enqueue'; text: string }
  | { type: 'edit'; localId: number; text: string }
  | { type: 'remove'; localId: number }
  | { type: 'shift' }

export const emptyQueue: QueueState = { items: [], nextId: 1 }

export function queueReducer(state: QueueState, action: QueueAction): QueueState {
  switch (action.type) {
    case 'enqueue':
      if (!action.text.trim()) return state
      return { items: [...state.items, { localId: state.nextId, text: action.text }], nextId: state.nextId + 1 }
    case 'edit':
      return { ...state, items: state.items.map((i) => (i.localId === action.localId ? { ...i, text: action.text } : i)) }
    case 'remove':
      return { ...state, items: state.items.filter((i) => i.localId !== action.localId) }
    case 'shift':
      return { ...state, items: state.items.slice(1) }
  }
}
