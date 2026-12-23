import { useSyncExternalStore } from 'react'

import type { ViewInset } from './camera-rig'

export type InsetStore = ReturnType<typeof createInsetStore>

export function createInsetStore(initial: ViewInset) {
    let inset = initial
    const listeners = new Set<() => void>()
    return {
        get: () => inset,
        set(next: ViewInset) {
            if (
                next.left === inset.left &&
                next.right === inset.right &&
                next.top === inset.top &&
                next.bottom === inset.bottom
            ) {
                return
            }
            inset = next
            listeners.forEach((listener) => listener())
        },
        subscribe(listener: () => void) {
            listeners.add(listener)
            return () => {
                listeners.delete(listener)
            }
        },
    }
}

export function useInset(store: InsetStore) {
    return useSyncExternalStore(store.subscribe, store.get)
}
