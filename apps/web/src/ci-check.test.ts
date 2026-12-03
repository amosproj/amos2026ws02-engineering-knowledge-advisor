import { describe, expect, it } from 'vitest'

describe('ci check', () => {
    it('fails on purpose to check whether a failing CI blocks merging', () => {
        expect(1).toBe(2)
    })
})
