import { useMemo, useSyncExternalStore } from 'react'

import {
    hasKnowledgeDraft,
    knowledgeDraftPartIds,
    subscribeKnowledgeDrafts,
} from '../models/knowledge-draft-model'

export function useHasKnowledgeDraft(partId: string) {
    return useSyncExternalStore(subscribeKnowledgeDrafts, () => hasKnowledgeDraft(partId))
}

export function useKnowledgeDraftPartIds(machineId: string): ReadonlySet<string> {
    const ids = useSyncExternalStore(subscribeKnowledgeDrafts, () =>
        knowledgeDraftPartIds(machineId).join('\n'),
    )
    return useMemo(() => new Set(ids ? ids.split('\n') : []), [ids])
}
