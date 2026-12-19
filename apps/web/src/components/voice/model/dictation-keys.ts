/** idle: no dictation; selected: dictation just ended with Esc and its text is selected. */
export type DictationPhase = 'idle' | 'dictating' | 'finishing' | 'selected'

export type DictationKeyAction =
    'end-keep' | 'end-select' | 'delete-selection' | 'collapse-then-default' | 'block' | 'default'

export function dictationKeyAction(phase: DictationPhase, key: string): DictationKeyAction {
    switch (phase) {
        case 'dictating':
            if (key === 'Enter') return 'end-keep'
            if (key === 'Escape') return 'end-select'
            return 'block'
        case 'finishing':
            return 'block'
        case 'selected':
            return key === 'Backspace' || key === 'Delete'
                ? 'delete-selection'
                : 'collapse-then-default'
        default:
            return 'default'
    }
}

const isSpace = (char: string | undefined) => char === undefined || /\s/.test(char)

/** Puts `text` in place of value[start, end) with a space on each side where needed. */
export function insertDictation(value: string, start: number, end: number, text: string) {
    const trimmed = text.trim()
    if (!trimmed) return { value, selectionStart: start, selectionEnd: start }
    const before = value.slice(0, start)
    const after = value.slice(end)
    const lead = isSpace(before.at(-1)) ? '' : ' '
    const tail = isSpace(after[0]) ? '' : ' '
    const selectionStart = before.length + lead.length
    return {
        value: before + lead + trimmed + tail + after,
        selectionStart,
        selectionEnd: selectionStart + trimmed.length,
    }
}
