import { describe, expect, it } from 'vitest'

import { toolResults } from './activity-handler'
import { getMachinesHandler } from './get-machines-handler'
import type { ChatActivity, ToolActivity, TurnStatus } from '../chat-model'
import { GetRecordHandler } from './get-record-handler'
import { activitySummary, handlerFor } from './registry'

const tool = (
    name: string | undefined,
    args: Record<string, unknown> | undefined,
    result?: string | { error: string },
) =>
    ({
        type: 'tool',
        callId: `${name}-${JSON.stringify(args)}-${JSON.stringify(result)}`,
        name,
        arguments: args,
        result:
            result === undefined
                ? undefined
                : typeof result === 'string'
                  ? { content: result, isError: false }
                  : { content: result.error, isError: true },
    }) satisfies ToolActivity

describe('status', () => {
    it('marks a call without result as running while pending, interrupted otherwise', () => {
        const status = (activity: ChatActivity, turnStatus: TurnStatus) =>
            handlerFor(activity).status(activity, turnStatus)
        const call = tool('get_record', { record_id: 'F1' })
        expect(status(call, 'pending')).toBe('running')
        expect(status(call, 'cancelled')).toBe('interrupted')
        expect(status(call, 'failed')).toBe('interrupted')
        expect(status(tool('x', {}, 'ok'), 'completed')).toBe('success')
        expect(status(tool('x', {}, { error: 'no' }), 'failed')).toBe('error')
        expect(status({ type: 'reasoning', content: 'a' }, 'pending')).toBe('success')
    })
})

describe('get_record result', () => {
    const handler = new GetRecordHandler()
    const result = (content: string) => handler.result(tool('get_record', {}, content))

    it('ignores truncated, empty or unexpected results', () => {
        expect(result('{"@id": "A", "name": "x\n[truncated]')).toBeUndefined()
        expect(result('No result.')).toBeUndefined()
        expect(result('["A"]')).toBeUndefined()
        expect(handler.result(tool('get_record', {}, { error: '{}' }))).toBeUndefined()
    })
})

describe('reasoning label', () => {
    const label = (content: string) => {
        const activity: ChatActivity = { type: 'reasoning', content }
        return handlerFor(activity).label(activity, 'success')
    }

    it('skips machine cards and citations', () => {
        expect(
            label('```machine-card\n{"id": "M1"}\n```\n**Check** <fact-cite>1</fact-cite>'),
        ).toBe('Check ')
        expect(label('<fact-cite>1</fact-cite>\n~~~machine-card\n{}')).toBe('Reasoning')
    })
})

describe('toolResults', () => {
    it('returns only valid results from the selected tool and reuses parsed values', () => {
        const content = JSON.stringify({ machines: [{ id: 'm1', name: 'Press' }] })
        const activities = [
            tool('get_machines', {}, content),
            tool('get_record', {}, content),
            tool('get_machines', {}, { error: content }),
            tool('get_machines', {}, 'not json'),
            tool('get_machines', {}, '{}'),
            tool('get_machines', {}),
        ]
        const results = toolResults(activities, getMachinesHandler)
        expect(results).toEqual([JSON.parse(content)])
        expect(toolResults(activities, getMachinesHandler)[0]).toBe(results[0])
    })
})

it('groups typed tools with the same generic summary', () => {
    const calls = [tool('get_machines', {}, '{}'), tool('retrieve_facts', {}, '{}')]
    expect(activitySummary(calls, 'completed')).toBe('Ran 2 tools')
})
