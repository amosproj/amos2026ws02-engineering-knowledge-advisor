import { describe, expect, it } from 'vitest'

import type { KnowledgeItemView } from '../query/knowledge-api'
import {
    knowledgeScope,
    toKnowledgeBody,
    toKnowledgeChanges,
    toKnowledgeForm,
    type KnowledgeForm,
} from './knowledge-model'
import { isDraftChanged, parseKnowledgeDraft } from './knowledge-draft-model'

function item(): KnowledgeItemView {
    return {
        record: {
            '@id': 'KI-1',
            statement: 'Text',
            buckets: [],
            appliesTo: [],
            appliesToInstance: ['AI-1'],
            appliesToMachine: [],
        },
        version: '1',
    }
}

const EDITOR = { name: 'Max Muster', email: 'max.muster@example.com' }
const EMPTY: KnowledgeForm = {
    statement: '',
    source: '',
    reference: '',
    buckets: [],
    scope: 'instance',
}

describe('toKnowledgeBody', () => {
    it('links the item to the instance and leaves out empty text', () => {
        expect(
            toKnowledgeBody({ ...EMPTY, statement: 'Chamfer the nest.' }, 'AI-1', 'AG-1', {
                name: EDITOR.name,
                email: '',
            }),
        ).toEqual({
            '@type': 'KnowledgeItem',
            editorName: EDITOR.name,
            statement: 'Chamfer the nest.',
            buckets: [],
            appliesToInstance: ['AI-1'],
        })
    })
    it('links the flat record to the group only', () => {
        const fields = {
            statement: 'Check the stop.',
            source: 'Meeting',
            reference: 'DIN',
            buckets: ['safety', 'other'],
        }
        expect(toKnowledgeBody({ ...fields, scope: 'group' }, 'AI-1', 'AG-1', EDITOR)).toEqual({
            '@type': 'KnowledgeItem',
            ...fields,
            editorName: EDITOR.name,
            editorEmail: EDITOR.email,
            appliesTo: ['AG-1'],
        })
    })
})

describe('toKnowledgeChanges', () => {
    it('clears fields and moves group knowledge to one instance', () => {
        expect(
            toKnowledgeChanges(
                { ...EMPTY, statement: 'X' },
                { ...EMPTY, buckets: ['a'], scope: 'group' },
                'AI-1',
                'AG-1',
                { name: 'Erika', email: '' },
            ),
        ).toEqual({
            statement: 'X',
            source: null,
            reference: null,
            editorName: 'Erika',
            editorEmail: null,
            buckets: [],
            appliesTo: [],
            appliesToInstance: ['AI-1'],
        })
    })
    it('preserves multiple targets and unchanged buckets', () => {
        const shared = item()
        shared.record.appliesToMachine = ['M']
        shared.record.buckets = ['unknown']
        const base = toKnowledgeForm(shared)
        expect(knowledgeScope(shared)).toBe('multiple')
        expect(
            toKnowledgeChanges({ ...base, statement: 'X' }, base, 'AI-1', 'AG-1', EDITOR),
        ).toEqual({
            statement: 'X',
            source: null,
            reference: null,
            editorName: EDITOR.name,
            editorEmail: EDITOR.email,
        })
    })
})

describe('toKnowledgeForm', () => {
    it('starts empty for a new item and from the item when editing', () => {
        expect(toKnowledgeForm()).toEqual(EMPTY)
        const edited = item()
        edited.record.reference = 'VDI 2221'
        edited.record.source = 'Meeting'
        expect(toKnowledgeForm(edited)).toEqual({
            ...EMPTY,
            statement: 'Text',
            reference: 'VDI 2221',
            source: 'Meeting',
        })
    })
    it('allows reading group items without a statement', () => {
        const edited = item()
        delete edited.record.statement
        edited.record.appliesToInstance = []
        edited.record.appliesTo = ['AG']
        expect(toKnowledgeForm(edited)).toEqual({ ...EMPTY, scope: 'group' })
    })
})

describe('knowledge drafts', () => {
    it('restores scope and buckets before statement validation', () => {
        const values = { ...EMPTY, scope: 'group', buckets: ['a'] }
        expect(parseKnowledgeDraft(JSON.stringify({ machineId: 'M', values }))?.values).toEqual(
            values,
        )
    })
    it('compares bucket selections by content and detects scope changes', () => {
        const values = { ...EMPTY, buckets: ['a', 'b'] }
        expect(isDraftChanged(values, { ...values, buckets: ['b', 'a'] })).toBe(false)
        expect(isDraftChanged(values, EMPTY)).toBe(true)
        expect(isDraftChanged(values, { ...values, scope: 'group' })).toBe(true)
    })
})
