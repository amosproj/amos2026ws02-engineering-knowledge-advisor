import { describe, expect, it } from 'vitest'

import { dictationKeyAction, insertDictation } from './dictation-keys'

describe('dictationKeyAction', () => {
    it('ends and keeps on Enter, ends and selects on Escape while dictating', () => {
        expect(dictationKeyAction('dictating', 'Enter')).toBe('end-keep')
        expect(dictationKeyAction('dictating', 'Escape')).toBe('end-select')
    })

    it('blocks typing while dictating or finishing', () => {
        expect(dictationKeyAction('dictating', 'a')).toBe('block')
        expect(dictationKeyAction('finishing', 'Enter')).toBe('block')
        expect(dictationKeyAction('finishing', 'a')).toBe('block')
    })

    it('deletes the selected dictation with Backspace or Delete', () => {
        expect(dictationKeyAction('selected', 'Backspace')).toBe('delete-selection')
        expect(dictationKeyAction('selected', 'Delete')).toBe('delete-selection')
    })

    it('other key after Esc collapses before acting', () => {
        expect(dictationKeyAction('selected', 'a')).toBe('collapse-then-default')
        expect(dictationKeyAction('selected', 'ArrowLeft')).toBe('collapse-then-default')
    })

    it('leaves keys alone when idle', () => {
        expect(dictationKeyAction('idle', 'Enter')).toBe('default')
        expect(dictationKeyAction('idle', 'Escape')).toBe('default')
    })
})

describe('insertDictation', () => {
    it('adds spaces where the neighbours are not whitespace', () => {
        expect(insertDictation('Hello world', 5, 5, 'big')).toEqual({
            value: 'Hello big world',
            selectionStart: 6,
            selectionEnd: 9,
        })
    })

    it('inserts into an empty value', () => {
        expect(insertDictation('', 0, 0, 'Text')).toEqual({
            value: 'Text',
            selectionStart: 0,
            selectionEnd: 4,
        })
    })

    it('replaces the selected range', () => {
        expect(insertDictation('one two three', 4, 7, 'zwei')).toEqual({
            value: 'one zwei three',
            selectionStart: 4,
            selectionEnd: 8,
        })
    })

    it('inserts nothing for empty text', () => {
        expect(insertDictation('abc', 1, 1, '')).toEqual({
            value: 'abc',
            selectionStart: 1,
            selectionEnd: 1,
        })
    })
})
