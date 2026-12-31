import { describe, expect, it } from 'vitest'

import { findMachineId, type RecordAncestors } from './machine-api'

const node = (id: string, type: string, parents: RecordAncestors[] = []): RecordAncestors => ({
    record: { '@id': id, '@type': type },
    parents,
})

describe('findMachineId', () => {
    it('finds the machine among the ancestors', () => {
        const instance = node('I', 'AssemblyInstance', [
            node('G', 'AssemblyGroup', [node('M', 'Machine')]),
            node('P', 'AssemblyInstance'),
        ])
        expect(findMachineId(instance)).toBe('M')
        expect(findMachineId(node('K', 'KnowledgeItem'))).toBeUndefined()
    })
})
