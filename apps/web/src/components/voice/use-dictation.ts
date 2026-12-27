import * as React from 'react'

import { type DictationPhase, dictationKeyAction, insertDictation } from './model/dictation-keys'
import { downloadPercent, type SessionEndReason, type VoiceStatus } from './model/voice-protocol'
import { useVoice } from './voice-context'
import { UNSUPPORTED_MESSAGE } from './worker/device-check'

type EndMode = 'keep' | 'select'
interface Range {
    start: number
    end: number
}

export interface Dictation {
    dictating: boolean
    /** What the textarea shows: the value, or while dictating the value with the live text in it. */
    displayValue: string
    /** Classes for the textarea: its own text is hidden while the overlay shows the live text. */
    textareaClassName: string
    /** The live text split for the overlay; the tentative part is shown muted. */
    parts: { before: string; committed: string; tentative: string; after: string }
    /** Call first in the textarea's onKeyDown; true means the key was handled here. */
    handleKeyDown(event: React.KeyboardEvent<HTMLTextAreaElement>): boolean
    /** Pointer down or blur: an Esc selection is no longer protected. */
    releaseSelection(): void
    mic: {
        active: boolean
        finishing: boolean
        disabled: boolean
        tooltip: string
        /** Current mic level, 0..1. */
        level(): number
        onPointerEnter(): void
        onClick(): void
    }
}

/** Why the mic is disabled, or undefined when it can be used. */
function blockedReason(status: VoiceStatus, isOwnSession: boolean, dictatingHere: boolean) {
    switch (status.state) {
        case 'checking':
            return 'Checking voice input...'
        case 'unsupported':
            return status.unsupportedReason ?? UNSUPPORTED_MESSAGE
        case 'not-downloaded':
            return 'Download the voice model first'
        case 'downloading':
            return `Voice model downloading · ${downloadPercent(status)} %`
        case 'error':
            return status.error ?? 'The voice model could not be loaded'
    }
    if (status.session && !isOwnSession) return 'Voice input is in use in another window.'
    if (status.session && !dictatingHere) return 'Voice input is in use in another field.'
    return undefined
}

/**
 * Live voice dictation into a controlled textarea: Enter (or the mic) keeps the text, Esc keeps
 * and selects it so Backspace removes it, Ctrl/Cmd+Z undoes the last dictation. Only final text
 * reaches `onValueChange`.
 */
export function useDictation({
    value,
    onValueChange,
    disabled = false,
    textareaRef,
}: {
    value: string
    onValueChange(value: string): void
    disabled?: boolean
    /** The textarea the dictation types into; also pass it to `DictationOverlay`. */
    textareaRef: React.RefObject<HTMLTextAreaElement | null>
}): Dictation {
    const voice = useVoice()
    const { status, isOwnSession, registerDictationField, prepare, cancelDictation, micLevel } =
        voice
    const [phase, setPhase] = React.useState<DictationPhase>('idle')
    const [live, setLive] = React.useState({ committed: '', tentative: '' })
    /** The selection the dictation replaces. */
    const [anchor, setAnchor] = React.useState<Range>({ start: 0, end: 0 })
    const endMode = React.useRef<EndMode>('keep')
    const inserted = React.useRef<Range | undefined>(undefined)
    const lastDictation = React.useRef<{ before: string; after: string } | undefined>(undefined)
    const pendingSelection = React.useRef<Range | undefined>(undefined)
    const valueRef = React.useRef(value)
    const phaseRef = React.useRef(phase)

    React.useEffect(() => {
        valueRef.current = value
        phaseRef.current = phase
    })

    const dictating = phase === 'dictating' || phase === 'finishing'
    const reason = blockedReason(status, isOwnSession, dictating)
    const micDisabled = disabled || (reason !== undefined && !dictating)

    // shows the download in the header chip while a dictation field is on screen
    React.useEffect(() => registerDictationField(), [registerDictationField])

    // leaving mid-dictation discards it
    React.useEffect(
        () => () => {
            if (phaseRef.current === 'dictating' || phaseRef.current === 'finishing') {
                cancelDictation()
            }
        },
        [cancelDictation],
    )

    // apply the selection once the new value is rendered
    React.useLayoutEffect(() => {
        const selection = pendingSelection.current
        const textarea = textareaRef.current
        if (!selection || !textarea) return
        pendingSelection.current = undefined
        textarea.focus()
        textarea.setSelectionRange(selection.start, selection.end)
    })

    const onEnded = React.useCallback(
        ({ start, end }: Range, finalText: string, reason: SessionEndReason) => {
            setLive({ committed: '', tentative: '' })
            if (reason === 'cancel' || !finalText.trim()) {
                setPhase('idle')
                pendingSelection.current = { start, end }
                return
            }
            const before = valueRef.current
            const next = insertDictation(before, start, end, finalText)
            lastDictation.current = { before, after: next.value }
            onValueChange(next.value)
            const range = { start: next.selectionStart, end: next.selectionEnd }
            if (endMode.current === 'select' && reason === 'end') {
                inserted.current = range
                pendingSelection.current = range
                setPhase('selected')
            } else {
                inserted.current = undefined
                pendingSelection.current = { start: range.end, end: range.end }
                setPhase('idle')
            }
        },
        [onValueChange],
    )

    const start = async () => {
        const textarea = textareaRef.current
        const range = {
            start: textarea?.selectionStart ?? value.length,
            end: textarea?.selectionEnd ?? value.length,
        }
        setAnchor(range)
        endMode.current = 'keep'
        setLive({ committed: '', tentative: '' })
        setPhase('dictating')
        textarea?.focus()
        try {
            await voice.startDictation({
                onText: (committed, tentative) => setLive({ committed, tentative }),
                onEnded: (finalText, reason) => onEnded(range, finalText, reason),
            })
        } catch {
            setPhase('idle')
        }
    }

    const end = (mode: EndMode) => {
        endMode.current = mode
        setPhase('finishing')
        voice.endDictation()
    }

    const releaseSelection = () => {
        if (phase !== 'selected') return
        inserted.current = undefined
        setPhase('idle')
    }

    const undoLastDictation = () => {
        const last = lastDictation.current
        if (!last || value !== last.after) return false
        lastDictation.current = undefined
        inserted.current = undefined
        setPhase('idle')
        onValueChange(last.before)
        pendingSelection.current = anchor
        return true
    }

    const handleKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
        const modified = event.metaKey || event.ctrlKey || event.altKey
        const undo =
            (event.metaKey || event.ctrlKey) && !event.shiftKey && event.key.toLowerCase() === 'z'
        if (undo && !dictating && undoLastDictation()) {
            event.preventDefault()
            return true
        }
        switch (dictationKeyAction(phase, event.key)) {
            case 'end-keep':
                event.preventDefault()
                end('keep')
                return true
            case 'end-select':
                event.preventDefault()
                end('select')
                return true
            case 'block':
                if (event.key !== 'Tab' && !modified) event.preventDefault()
                return true
            case 'delete-selection': {
                event.preventDefault()
                const range = inserted.current
                setPhase('idle')
                inserted.current = undefined
                if (range) {
                    onValueChange(value.slice(0, range.start) + value.slice(range.end))
                    pendingSelection.current = { start: range.start, end: range.start }
                }
                return true
            }
            case 'collapse-then-default': {
                const range = inserted.current
                inserted.current = undefined
                setPhase('idle')
                if (range && !modified) event.currentTarget.setSelectionRange(range.end, range.end)
                return false
            }
            default:
                return false
        }
    }

    // while dictating: before + final + muted tentative + after (display only)
    const liveText = [live.committed, live.tentative].filter(Boolean).join(' ')
    const before = value.slice(0, anchor.start)
    const after = value.slice(anchor.end)
    const lead = liveText && before && !/\s$/.test(before) ? ' ' : ''
    const tail = liveText && after && !/^\s/.test(after) ? ' ' : ''

    return {
        dictating,
        displayValue: dictating ? before + lead + liveText + tail + after : value,
        textareaClassName: dictating ? 'text-transparent caret-transparent' : '',
        parts: {
            before: before + lead,
            committed: live.committed,
            tentative: (live.committed && live.tentative ? ' ' : '') + live.tentative,
            after: tail + after,
        },
        handleKeyDown,
        releaseSelection,
        mic: {
            active: dictating,
            finishing: phase === 'finishing',
            disabled: micDisabled || phase === 'finishing',
            tooltip:
                phase === 'finishing'
                    ? 'Finishing...'
                    : dictating
                      ? 'Stop dictation (Enter)'
                      : (reason ?? 'Start dictation'),
            level: micLevel,
            // the model loads on intent, not whenever a chat box is on screen (it takes ~4 GB)
            onPointerEnter: () => {
                if (!micDisabled && !status.slow) prepare()
            },
            onClick: () => (dictating ? end('keep') : void start()),
        },
    }
}
