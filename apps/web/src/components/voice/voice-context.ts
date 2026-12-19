import * as React from 'react'

import type { SessionEndReason, VoiceStatus } from './model/voice-protocol'

export interface DictationHandlers {
    onText(committed: string, tentative: string): void
    onEnded(finalText: string, reason: SessionEndReason): void
}

export type DictationStartError = 'busy' | 'not-ready' | 'mic-failed'

export interface VoiceContextValue {
    status: VoiceStatus
    /** This tab owns the running dictation. */
    isOwnSession: boolean
    /** RMS of the mic's latest 100 ms while this tab dictates, 0..1. */
    micLevel(): number
    download(): void
    cancelDownload(): void
    removeModel(): void
    prepare(): void
    /** Rejects with a `DictationStartError`. */
    startDictation(handlers: DictationHandlers): Promise<void>
    /** Enter / mic button: stop the mic, the final text arrives through `onEnded`. */
    endDictation(): void
    /** Unmount or navigation: stop and drop the dictation. */
    cancelDictation(): void
    hasDictationField: boolean
    /** Called by each dictation field on mount; returns the unregister function. */
    registerDictationField(): () => void
}

export const VoiceContext = React.createContext<VoiceContextValue | undefined>(undefined)

export function useVoice() {
    const context = React.useContext(VoiceContext)
    if (!context) throw new Error('useVoice must be used within a VoiceProvider')
    return context
}
