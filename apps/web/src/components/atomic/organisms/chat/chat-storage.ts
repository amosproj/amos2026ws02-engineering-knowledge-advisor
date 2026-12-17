import { usageSchema } from '@queries/stream/stream-schema'
import { z } from 'zod'

import { ASSISTANT_KEY, partKey, type ChatState, type Conversation } from './chat-model'

const KEY_PREFIX = 'chat:'
const STORAGE_VERSION = 1

const modelSchema = z.object({ provider: z.string(), model: z.string() })

const turnSchema = z.object({
    id: z.string(),
    question: z.string(),
    answer: z.string(),
    activities: z.array(
        z.discriminatedUnion('type', [
            z.object({ type: z.literal('reasoning'), content: z.string() }),
            z.object({
                type: z.literal('tool'),
                callId: z.string(),
                name: z.string().optional(),
                arguments: z.record(z.string(), z.unknown()).optional(),
                result: z.object({ content: z.string(), isError: z.boolean() }).optional(),
            }),
        ]),
    ),
    status: z
        .enum(['pending', 'completed', 'failed', 'cancelled', 'interrupted'])
        .transform((status) => (status === 'pending' ? 'interrupted' : status)),
    model: modelSchema,
    result: z
        .object({
            provider: z.string(),
            model: z.string(),
            finishReason: z.string().nullish(),
            usage: usageSchema.nullish(),
        })
        .optional(),
    error: z.object({ code: z.string(), message: z.string() }).optional(),
})

const storedSchema = z.object({
    version: z.literal(STORAGE_VERSION),
    conversation: z.object({
        turns: z.array(turnSchema),
        draft: z.string(),
        model: modelSchema.optional(),
    }),
})

export function serializeConversation(conversation: Conversation) {
    return JSON.stringify({ version: STORAGE_VERSION, conversation })
}

export function parseConversation(raw: string | null): Conversation | undefined {
    if (raw === null) return undefined
    try {
        const result = storedSchema.safeParse(JSON.parse(raw))
        return result.success ? result.data.conversation : undefined
    } catch {
        return undefined
    }
}

const partKeySchema = z.tuple([z.string(), z.string()])

function isValidKey(key: string) {
    if (key === ASSISTANT_KEY) return true
    try {
        const result = partKeySchema.safeParse(JSON.parse(key))
        return result.success && partKey(...result.data) === key
    } catch {
        return false
    }
}

const isEmpty = (conversation: Conversation) =>
    conversation.turns.length === 0 && conversation.draft.trim() === ''

export function loadConversations(): ChatState {
    const state: ChatState = {}
    try {
        for (const storageKey of Object.keys(localStorage)) {
            if (!storageKey.startsWith(KEY_PREFIX)) continue
            const key = storageKey.slice(KEY_PREFIX.length)
            if (!isValidKey(key)) continue
            const conversation = parseConversation(localStorage.getItem(storageKey))
            if (conversation) state[key] = conversation
        }
    } catch {
        return state
    }
    return state
}

export function saveConversations(previous: ChatState, next: ChatState) {
    for (const key of new Set([...Object.keys(previous), ...Object.keys(next)])) {
        const conversation = next[key]
        if (conversation === previous[key]) continue
        try {
            if (!conversation || isEmpty(conversation)) {
                localStorage.removeItem(KEY_PREFIX + key)
            } else {
                localStorage.setItem(KEY_PREFIX + key, serializeConversation(conversation))
            }
        } catch {
            continue
        }
    }
}
