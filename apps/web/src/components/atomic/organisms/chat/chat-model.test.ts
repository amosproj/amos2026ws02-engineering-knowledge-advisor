import { describe, expect, it, vi } from 'vitest'

import * as registry from './activities/tool-registry'
import { ToolHandler } from './activities/activity-handler'
import {
    buildHistory,
    chatReducer,
    resolveModel,
    type ChatState,
    type ChatTurn,
} from './chat-model'

const model = { provider: 'example', model: 'test' }

const turn = (id: string, status: ChatTurn['status'], answer = `Answer ${id}`): ChatTurn => ({
    id,
    question: `Question ${id}`,
    answer,
    activities: [],
    status,
    model,
})

const pending = (state: ChatState, id: string) =>
    chatReducer(state, { type: 'start', key: 'a', retry: false, turn: turn(id, 'pending', '') })

describe('buildHistory', () => {
    it('sends only selected successful tool context and keeps the answer when context cannot fit', () => {
        const previous = turn('1', 'completed')
        previous.activities = [
            {
                type: 'tool',
                name: 'example',
                callId: '1',
                result: { isError: false, content: 'raw private content' },
            },
            {
                type: 'tool',
                name: 'example',
                callId: '2',
                result: { isError: true, content: 'error' },
            },
            { type: 'tool', name: 'example', callId: '3' },
            { type: 'reasoning', content: 'reasoning' },
        ]
        expect(buildHistory([previous], 'Now')?.[1]).toEqual({
            role: 'assistant',
            content: 'Answer 1',
        })
        const handler = new ToolHandler()
        handler.toHistory = (activity, current) => ({ id: activity.callId, turn: current.id })
        const spy = vi.spyOn(registry, 'toolHandlerFor').mockReturnValue(handler)
        try {
            expect(buildHistory([previous], 'Now')?.[1]).toEqual({
                role: 'assistant',
                content: 'Answer 1',
                tool_context: [{ name: 'example', data: { id: '1', turn: '1' } }],
            })
            const full = { ...previous, answer: 'x'.repeat(32000) }
            expect(buildHistory([full], 'Now')?.[1]).not.toHaveProperty('tool_context')
            handler.toHistory = () => ({ text: 'x'.repeat(30_000) })
            const older = {
                ...turn('0', 'completed', 'x'.repeat(32_000)),
                question: 'x'.repeat(3_000),
            }
            const history = buildHistory([older, previous], 'x'.repeat(32_000))
            expect(history).toHaveLength(4)
            expect(history?.[3]).toEqual({ role: 'assistant', content: previous.answer })
        } finally {
            spy.mockRestore()
        }
    })

    it('sends only completed pairs with their original question, oldest first', () => {
        const turns = [turn('1', 'completed'), turn('2', 'failed'), turn('3', 'completed')]
        expect(buildHistory(turns, 'Now')).toEqual([
            { role: 'user', content: 'Question 1' },
            { role: 'assistant', content: 'Answer 1' },
            { role: 'user', content: 'Question 3' },
            { role: 'assistant', content: 'Answer 3' },
        ])
    })

    it('keeps the most recent pairs within 40 messages', () => {
        const turns = Array.from({ length: 25 }, (_, index) => turn(String(index), 'completed'))
        const history = buildHistory(turns, 'Now') ?? []
        expect(history).toHaveLength(40)
        expect(history[0].content).toBe('Question 5')
        expect(history.at(-1)?.content).toBe('Answer 24')
    })

    it('stays within 96 000 characters including the current message', () => {
        const long = 'x'.repeat(31_000)
        const turns = ['1', '2', '3'].map((id) => turn(id, 'completed', long))
        expect(buildHistory(turns, long)?.[0].content).toBe('Question 2')
        expect(buildHistory(turns, 'Now')).toHaveLength(6)
    })

    it('skips a pair whose message exceeds 32 000 characters', () => {
        const turns = [turn('1', 'completed'), turn('2', 'completed', 'x'.repeat(32_001))]
        expect(buildHistory(turns, 'Now')?.map((message) => message.content)).toEqual([
            'Question 1',
            'Answer 1',
        ])
    })
})

describe('chatReducer', () => {
    it('sending keeps the model used and refuses a second generation', () => {
        const state = pending({}, '1')
        expect(state.a.model).toEqual(model)
        expect(pending(state, '2')).toBe(state)
    })

    it('fails a done answer without text but keeps its activities and metadata', () => {
        let state = pending({}, '1')
        state = chatReducer(state, {
            type: 'event',
            key: 'a',
            turnId: '1',
            event: { type: 'harness_reasoning', content: 'Thinking' },
        })
        state = chatReducer(state, {
            type: 'event',
            key: 'a',
            turnId: '1',
            event: { type: 'text', content: '  \n' },
        })
        state = chatReducer(state, {
            type: 'event',
            key: 'a',
            turnId: '1',
            event: { type: 'done', provider: 'example', model: 'resolved', finish_reason: 'stop' },
        })
        const [failed] = state.a.turns
        expect(failed.status).toBe('failed')
        expect(failed.error?.code).toBe('empty_answer')
        expect(failed.activities).toHaveLength(1)
        expect(failed.result).toMatchObject({ model: 'resolved', finishReason: 'stop' })
    })

    it('ignores events for a turn that is no longer pending or was replaced', () => {
        let state = pending({}, '1')
        state = chatReducer(state, { type: 'stop', key: 'a', turnId: '1', status: 'cancelled' })
        const late = {
            type: 'event',
            key: 'a',
            turnId: '1',
            event: { type: 'text', content: 'Late' },
        } as const
        expect(chatReducer(state, late)).toBe(state)

        state = chatReducer(state, {
            type: 'start',
            key: 'a',
            retry: true,
            turn: turn('2', 'pending', ''),
        })
        expect(state.a.turns.map((current) => current.id)).toEqual(['2'])
        expect(chatReducer(state, late)).toBe(state)
    })

    it('retries only the last failed turn and keeps the draft', () => {
        let state: ChatState = { a: { turns: [turn('1', 'completed')], draft: 'Next' } }
        const retry = {
            type: 'start',
            key: 'a',
            retry: true,
            turn: turn('2', 'pending', ''),
        } as const
        expect(chatReducer(state, retry)).toBe(state)

        state = { a: { turns: [turn('1', 'interrupted')], draft: 'Next' } }
        state = chatReducer(state, retry)
        expect(state.a.turns.map((current) => current.id)).toEqual(['2'])
        expect(state.a.draft).toBe('Next')
    })

    it('does not clear or change model during a generation, and clear keeps the model', () => {
        let state = chatReducer({}, { type: 'setModel', key: 'a', model })
        state = pending(state, '1')
        expect(chatReducer(state, { type: 'clear', key: 'a' })).toBe(state)
        expect(
            chatReducer(state, { type: 'setModel', key: 'a', model: { ...model, model: 'other' } }),
        ).toBe(state)

        state = chatReducer(state, { type: 'stop', key: 'a', turnId: '1', status: 'cancelled' })
        state = chatReducer(state, { type: 'setDraft', key: 'a', draft: 'Draft' })
        state = chatReducer(state, { type: 'clear', key: 'a' })
        expect(state.a).toEqual({ turns: [], draft: '', model })
    })
})

describe('resolveModel', () => {
    const providers = [
        { provider: 'a', default_model: 'a1', is_default_provider: false, enabled_models: ['a1'] },
        {
            provider: 'b',
            default_model: 'b1',
            is_default_provider: true,
            enabled_models: ['b1', 'b2'],
        },
    ]

    it('uses the backend default and never substitutes an unavailable choice', () => {
        expect(resolveModel(providers, undefined)).toEqual({ provider: 'b', model: 'b1' })
        expect(resolveModel(providers, { provider: 'a', model: 'a1' })).toEqual({
            provider: 'a',
            model: 'a1',
        })
        expect(resolveModel(providers, { provider: 'a', model: 'b2' })).toBeUndefined()
        expect(resolveModel(providers.slice(0, 1), undefined)).toBeUndefined()
    })
})
