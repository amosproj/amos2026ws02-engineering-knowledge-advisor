import { describe, expect, it } from 'vitest'

import {
    activatePartTab,
    closePartTab,
    initialPartTabs,
    keepPartTabs,
    openPartTab,
    pinPartTab,
    type PartTabs,
} from './part-tabs-model'

const state = (activeId: string | undefined, ...ids: string[]): PartTabs => ({
    tabs: ids.map((id) => ({ id: id.replace('*', ''), preview: id.endsWith('*') })),
    activeId,
})

describe('initialPartTabs', () => {
    it('opens the part from the url as a preview', () => {
        expect(initialPartTabs('a')).toEqual(state('a', 'a*'))
    })

    it('starts on the assistant without a part', () => {
        expect(initialPartTabs(undefined)).toEqual(state(undefined))
    })

    it('pins the given parts before the part from the url', () => {
        expect(initialPartTabs('c', ['a', 'b'])).toEqual(state('c', 'a', 'b', 'c*'))
    })

    it('pins the part from the url when it is given', () => {
        expect(initialPartTabs('b', ['a', 'b'])).toEqual(state('b', 'a', 'b'))
    })
})

describe('openPartTab', () => {
    it('replaces the preview tab in place', () => {
        expect(openPartTab(state('a', 'a*', 'b'), 'c', false)).toEqual(state('c', 'c*', 'b'))
    })

    it('inserts a new tab right of the active one when there is no preview', () => {
        expect(openPartTab(state('a', 'a', 'b'), 'c', false)).toEqual(state('c', 'a', 'c*', 'b'))
    })

    it('inserts first when the assistant is active', () => {
        expect(openPartTab(state(undefined, 'a'), 'c', true)).toEqual(state('c', 'c', 'a'))
    })

    it('activates a part that is already open', () => {
        expect(openPartTab(state('b', 'a*', 'b'), 'a', false)).toEqual(state('a', 'a*', 'b'))
    })

    it('pins a part that is already open as a preview', () => {
        expect(openPartTab(state('b', 'a*', 'b'), 'a', true)).toEqual(state('a', 'a', 'b'))
    })

    it('keeps a pinned tab when another part is opened', () => {
        expect(openPartTab(state('a', 'a'), 'b', false)).toEqual(state('b', 'a', 'b*'))
    })
})

describe('pinPartTab', () => {
    it('turns a preview tab into a regular tab', () => {
        expect(pinPartTab(state('a', 'a*'), 'a')).toEqual(state('a', 'a'))
    })
})

describe('activatePartTab', () => {
    it('switches to the assistant', () => {
        expect(activatePartTab(state('a', 'a'), undefined)).toEqual(state(undefined, 'a'))
    })
})

describe('closePartTab', () => {
    it('activates the tab on the right of the closed active tab', () => {
        expect(closePartTab(state('b', 'a', 'b', 'c'), 'b')).toEqual(state('c', 'a', 'c'))
    })

    it('activates the tab on the left when the last tab is closed', () => {
        expect(closePartTab(state('c', 'a', 'c'), 'c')).toEqual(state('a', 'a'))
    })

    it('falls back to the assistant when no part tab is left', () => {
        expect(closePartTab(state('a', 'a'), 'a')).toEqual(state(undefined))
    })

    it('keeps the active tab when another tab is closed', () => {
        expect(closePartTab(state('a', 'a', 'b'), 'b')).toEqual(state('a', 'a'))
    })
})

describe('keepPartTabs', () => {
    it('drops the tabs of parts that no longer exist', () => {
        expect(keepPartTabs(state('b', 'a', 'b', 'c'), (id) => id === 'a')).toEqual(state('a', 'a'))
    })

    it('returns the same state when every part exists', () => {
        const current = state('a', 'a', 'b')
        expect(keepPartTabs(current, () => true)).toBe(current)
    })
})
