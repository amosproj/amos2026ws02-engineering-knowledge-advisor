import { describe, expect, it } from 'vitest'

import type { RecordTree } from '../query/machine-api'
import {
    ancestorIds,
    findPart,
    indexAssembly,
    isHidden,
    occurrencesOf,
    showNode,
    toAssemblyNode,
    visibleRows,
} from './assembly-tree-model'

function instance(
    id: string,
    name: string,
    children: RecordTree[] = [],
    { groupId = `G-${id}`, occurrenceId = `O-${id}` as string | null } = {},
): RecordTree {
    return {
        record: {
            '@id': id,
            '@type': 'AssemblyInstance',
            name,
            instanceOf: groupId,
            occurrenceId: occurrenceId ?? undefined,
        },
        children,
    }
}

describe('toAssemblyNode', () => {
    it('keeps only instances and sorts them by name naturally', () => {
        const screw = instance('c', 'Screw:1')
        screw.record.path = 'Cell/Gripper:2/Screw:1'
        const tree = instance('root', 'Cell', [
            instance('b', 'Gripper:10'),
            { record: { '@id': 'k', '@type': 'KnowledgeItem' }, children: [] },
            instance('a', 'Gripper:2', [screw]),
        ])

        const node = toAssemblyNode(tree)

        expect(node.children.map((child) => child.name)).toEqual(['Gripper:2', 'Gripper:10'])
        expect(node.children[0].children[0]).toMatchObject({
            id: 'c',
            groupId: 'G-c',
            path: 'Cell/Gripper:2/Screw:1',
        })
    })
})

describe('indexAssembly', () => {
    it('finds each instance by its own occurrence, even when instances share a group', () => {
        const screw = { groupId: 'G-screw' }
        const index = indexAssembly(
            toAssemblyNode(
                instance('root', 'Cell', [
                    instance('a', 'Frame', [
                        instance('s1', 'Screw:1', [], screw),
                        instance('s2', 'Screw:2', [], screw),
                    ]),
                    instance('b', 'Cover', [], { occurrenceId: null }),
                ]),
            ),
        )

        expect(index.byOccurrence.get('O-s2')?.id).toBe('s2')
        expect(index.byOccurrence.size).toBe(4)
        expect(ancestorIds(index.parentIds, 's2')).toEqual(['a', 'root'])
    })
})

describe('showNode', () => {
    // root > a > b > (c, d), a > e, root > f
    const index = indexAssembly(
        toAssemblyNode(
            instance('root', 'Cell', [
                instance('a', 'A', [
                    instance('b', 'B', [instance('c', 'C'), instance('d', 'D')]),
                    instance('e', 'E'),
                ]),
                instance('f', 'F'),
            ]),
        ),
    )

    it('brings back only the shown branch from below a hidden ancestor', () => {
        const hidden = showNode(index, new Set(['a']), 'c')

        expect([...hidden].sort()).toEqual(['d', 'e'])
        expect(isHidden(hidden, index.parentIds, 'c')).toBe(false)
    })

    it('keeps the hidden parts below the shown one hidden', () => {
        const hidden = showNode(index, new Set(['a', 'c']), 'b')

        expect([...hidden].sort()).toEqual(['c', 'e'])
    })
})

describe('occurrencesOf', () => {
    it('stands for an unmapped node with its nearest mapped descendants', () => {
        const node = toAssemblyNode(
            instance(
                'a',
                'A',
                [
                    instance('b', 'B'),
                    instance('c', 'C', [instance('d', 'D')], { occurrenceId: null }),
                ],
                {
                    occurrenceId: null,
                },
            ),
        )

        expect(occurrencesOf(node).sort()).toEqual(['O-b', 'O-d'])
    })
})

describe('visibleRows', () => {
    it('lists children only below expanded nodes', () => {
        const root = toAssemblyNode(
            instance('root', 'Cell', [
                instance('a', 'Frame', [instance('c', 'Screw')]),
                instance('b', 'Gripper', [instance('d', 'Finger')]),
            ]),
        )

        const rows = visibleRows(root, new Set(['root', 'a']))

        expect(
            rows.map(({ node, parentId, level, position, setSize }) => [
                node.id,
                parentId,
                level,
                `${position}/${setSize}`,
            ]),
        ).toEqual([
            ['root', undefined, 1, '1/1'],
            ['a', 'root', 2, '1/2'],
            ['c', 'a', 3, '1/1'],
            ['b', 'root', 2, '2/2'],
        ])
    })
})

describe('findPart', () => {
    it('finds an instance, or the first instance of a group in tree order', () => {
        const index = indexAssembly(
            toAssemblyNode(
                instance('root', 'Cell', [
                    instance('z', 'Arm:2', [instance('y', 'Jaw:1', [], { groupId: 'G' })]),
                    instance('b', 'Arm:1', [instance('x', 'Jaw:1', [], { groupId: 'G' })]),
                ]),
            ),
        )
        expect(findPart(index, 'y')?.id).toBe('y')
        expect(findPart(index, 'G')?.id).toBe('x')
        expect(findPart(index, 'unknown')).toBeUndefined()
    })
})
