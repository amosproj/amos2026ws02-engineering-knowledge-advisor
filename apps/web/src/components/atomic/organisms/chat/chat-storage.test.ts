import { describe, expect, it } from 'vitest'

import type { ChatTurn, Conversation } from './chat-model'
import { parseConversation, serializeConversation } from './chat-storage'

const model = { provider: 'example', model: 'test' }

const turn = (status: ChatTurn['status']): ChatTurn => ({
    id: '1',
    question: 'Question',
    answer: 'Answer',
    activities: [
        { type: 'reasoning', content: 'Thinking' },
        {
            type: 'tool',
            callId: 'call',
            name: 'search',
            arguments: { query: 'pump', limit: 3 },
            result: { content: 'Found', isError: false },
        },
    ],
    status,
    model,
    result: {
        provider: 'example',
        model: 'test',
        finishReason: 'stop',
        usage: { prompt_tokens: 10, completion_tokens: 5, total_tokens: null },
    },
})

describe('chat storage', () => {
    it('restores a serialized conversation unchanged', () => {
        const conversation: Conversation = {
            turns: [
                turn('completed'),
                { ...turn('failed'), error: { code: 'x', message: 'Failed' } },
            ],
            draft: 'Next question',
            model,
        }
        expect(parseConversation(serializeConversation(conversation))).toEqual(conversation)
    })

    it('restores a pending turn as interrupted', () => {
        const raw = serializeConversation({ turns: [turn('pending')], draft: '' })
        expect(parseConversation(raw)?.turns[0].status).toBe('interrupted')
    })

    it('ignores corrupted, invalid or other-version data', () => {
        const valid = JSON.parse(serializeConversation({ turns: [turn('completed')], draft: '' }))
        const invalidTurn = { ...valid.conversation.turns[0], status: 'unknown' }
        expect(parseConversation('{not json')).toBeUndefined()
        expect(parseConversation('null')).toBeUndefined()
        expect(parseConversation(JSON.stringify({ ...valid, version: 2 }))).toBeUndefined()
        expect(
            parseConversation(
                JSON.stringify({
                    ...valid,
                    conversation: { ...valid.conversation, turns: [invalidTurn] },
                }),
            ),
        ).toBeUndefined()
    })
})
