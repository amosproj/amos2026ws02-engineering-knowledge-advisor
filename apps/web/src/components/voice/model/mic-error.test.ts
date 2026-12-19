import { describe, expect, it } from 'vitest'

import { micErrorTitle } from './mic-error'

describe('micErrorTitle', () => {
    it.each([
        ['NotAllowedError', 'Allow the microphone in the browser to use voice input.'],
        ['NotFoundError', 'No microphone found.'],
        ['NotReadableError', 'The microphone could not be started. Another app may be using it.'],
    ])('explains %s', (name, title) => {
        expect(micErrorTitle(new DOMException('', name))).toBe(title)
    })
})
