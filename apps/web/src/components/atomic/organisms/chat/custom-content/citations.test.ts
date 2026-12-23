import { describe, expect, it } from 'vitest'

import type { RecordAncestors } from '@pages/machines/query/machine-api'

import type { ChatTurn } from '../chat-model'
import { citedIds, describeSource, isKnownSource } from './citations'

describe('citedIds', () => {
    it('lists ids in document order, once, without code', () => {
        const answer = [
            'A <fact-cite>b</fact-cite> and `<fact-cite>x</fact-cite>`',
            '- B <fact-cite> c , a </fact-cite>\n- again <fact-cite>b</fact-cite>',
            '```\n<fact-cite>y</fact-cite>\n```',
            '| h |\n| - |\n| <fact-cite>d</fact-cite> |',
        ].join('\n\n')
        expect(citedIds(answer)).toEqual(['b', 'c', 'a', 'd'])
    })
})

describe('isKnownSource', () => {
    it('matches only record ids in successful tool results', () => {
        const turn = (content: string, isError = false) =>
            ({
                activities: [{ type: 'tool', callId: '1', result: { content, isError } }],
            }) as unknown as ChatTurn
        const history = [
            turn('{"facts": [{"id": 12, "record_id": "abc"}], "not_found": ["gone"]}'),
            turn('"err"', true),
        ]
        expect(isKnownSource(history, 'abc')).toBe(true)
        expect(isKnownSource(history, '12')).toBe(false)
        expect(isKnownSource(history, 'gone')).toBe(false)
        expect(isKnownSource(history, 'err')).toBe(false)
    })
})

describe('describeSource', () => {
    const node = (id: string, type: string, parents: RecordAncestors[] = []): RecordAncestors => ({
        record: { '@id': id, '@type': type },
        parents,
    })

    it('finds the direct parts and the machine', () => {
        const machine = node('M', 'Machine')
        const instance = node('I', 'AssemblyInstance', [node('P', 'AssemblyInstance', [machine])])
        const source = describeSource(
            node('K', 'KnowledgeItem', [instance, node('G', 'AssemblyGroup', [machine]), instance]),
        )
        expect(source.parts.map((part) => part['@id'])).toEqual(['I', 'G'])
        expect(source.machines).toEqual([{ machine: machine.record, isTarget: false }])
    })

    it('tells the machines an item targets from those of its parts', () => {
        const part = node('G', 'AssemblyGroup', [node('A', 'Machine')])
        const { machines } = describeSource(
            node('K', 'KnowledgeItem', [part, node('B', 'Machine')]),
        )
        expect(machines.map(({ machine, isTarget }) => [machine['@id'], isTarget])).toEqual([
            ['A', false],
            ['B', true],
        ])
    })
})
