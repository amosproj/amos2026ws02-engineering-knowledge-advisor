import type { VoiceLanguage } from '@pages/settings/models/settings-model'

export type { VoiceLanguage }

/** Language Whisper transcribed in. */
export type SpokenLanguage = 'de' | 'en'

export type VoiceState =
    | 'checking'
    | 'unsupported'
    | 'not-downloaded'
    | 'downloading'
    | 'cached'
    | 'loading'
    | 'warming-up'
    | 'ready'
    | 'error'

export interface VoiceSession {
    clientId: string
    sessionId: string
    phase: 'dictating' | 'finishing'
}

/** Shared by every tab: the worker broadcasts it on each change. */
export interface VoiceStatus {
    state: VoiceState
    downloadedBytes: number
    totalBytes: number
    slow: boolean
    unsupportedReason?: string
    error?: string
    session?: VoiceSession
}

export function downloadPercent({ downloadedBytes, totalBytes }: VoiceStatus) {
    return totalBytes ? Math.floor((downloadedBytes / totalBytes) * 100) : 0
}

/** Tab → worker. */
export type ClientMessage =
    | { type: 'hello'; clientId: string; autoDownload: boolean; saveData: boolean }
    | { type: 'download' }
    | { type: 'cancel-download' }
    | { type: 'remove-model' }
    | { type: 'prepare' }
    | { type: 'start'; sessionId: string; language: VoiceLanguage }
    | { type: 'audio'; sessionId: string; samples: Float32Array }
    | { type: 'heartbeat'; sessionId: string }
    | { type: 'end'; sessionId: string }
    | { type: 'cancel'; sessionId: string }
    | { type: 'bye' }

export type SessionEndReason = 'end' | 'timeout' | 'cancel' | 'error'

/** Worker → tab. */
export type WorkerMessage =
    | { type: 'status'; status: VoiceStatus }
    | {
          type: 'text'
          sessionId: string
          committed: string
          tentative: string
          language?: SpokenLanguage
      }
    | {
          type: 'session-ended'
          sessionId: string
          finalText: string
          reason: SessionEndReason
          error?: string
      }
    | { type: 'session-rejected'; sessionId: string; reason: 'busy' | 'not-ready' }

export const SAMPLE_RATE = 16000
/** 100 ms of 16 kHz audio. */
export const FRAME_SAMPLES = 1600
