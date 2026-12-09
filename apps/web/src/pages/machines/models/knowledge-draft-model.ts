import { z } from 'zod'

import { CONFIDENCE_LEVELS, ITEM_TYPES } from '../query/knowledge-api'
import type { KnowledgeForm } from './knowledge-model'

const KEY_PREFIX = 'knowledge-draft:'

const text = z.string().catch('')

const knowledgeDraftSchema = z.object({
    machineId: z.string(),
    itemId: z.string().optional(),
    version: z.string().optional(),
    values: z.object({
        statement: text,
        name: text,
        reasoning: text,
        condition: text,
        consequence: text,
        recommendation: text,
        confidence: z.enum(['', ...CONFIDENCE_LEVELS]).catch(''),
        itemType: z.enum(['', ...ITEM_TYPES]).catch(''),
        reference: text,
    }),
})

export type KnowledgeDraft = z.output<typeof knowledgeDraftSchema>

export function parseKnowledgeDraft(raw: string | null): KnowledgeDraft | undefined {
    if (raw === null) return undefined
    try {
        const result = knowledgeDraftSchema.safeParse(JSON.parse(raw))
        return result.success ? result.data : undefined
    } catch {
        return undefined
    }
}

export function isDraftChanged(values: KnowledgeForm, base: KnowledgeForm) {
    return Object.entries(base).some(([key, value]) => values[key as keyof KnowledgeForm] !== value)
}

const listeners = new Set<() => void>()

function notify() {
    listeners.forEach((listener) => listener())
}

export function subscribeKnowledgeDrafts(listener: () => void) {
    const onStorage = (event: StorageEvent) => {
        if (event.key === null || event.key.startsWith(KEY_PREFIX)) listener()
    }
    listeners.add(listener)
    window.addEventListener('storage', onStorage)
    return () => {
        listeners.delete(listener)
        window.removeEventListener('storage', onStorage)
    }
}

function readRaw(partId: string) {
    try {
        return localStorage.getItem(KEY_PREFIX + partId)
    } catch {
        return null
    }
}

export function readKnowledgeDraft(partId: string) {
    return parseKnowledgeDraft(readRaw(partId))
}

export function hasKnowledgeDraft(partId: string) {
    return readKnowledgeDraft(partId) !== undefined
}

export function saveKnowledgeDraft(partId: string, draft: KnowledgeDraft) {
    const raw = JSON.stringify(draft)
    if (readRaw(partId) === raw) return
    try {
        localStorage.setItem(KEY_PREFIX + partId, raw)
    } catch {
        return
    }
    notify()
}

export function clearKnowledgeDraft(partId: string) {
    if (readRaw(partId) === null) return
    try {
        localStorage.removeItem(KEY_PREFIX + partId)
    } catch {
        return
    }
    notify()
}

export function knowledgeDraftPartIds(machineId: string): string[] {
    try {
        return Object.keys(localStorage)
            .filter((key) => key.startsWith(KEY_PREFIX))
            .map((key) => key.slice(KEY_PREFIX.length))
            .filter((partId) => readKnowledgeDraft(partId)?.machineId === machineId)
            .sort()
    } catch {
        return []
    }
}
