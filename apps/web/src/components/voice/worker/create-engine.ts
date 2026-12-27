import { VoiceEngine } from '../model/voice-engine'
import { checkDevice } from './device-check'
import { createWhisperTranscriber } from './whisper-transcriber'

export function createVoiceEngine() {
    return new VoiceEngine({
        transcriber: createWhisperTranscriber(),
        checkDevice,
        setTimeout: (fn, ms) => setTimeout(fn, ms),
        clearTimeout: (handle) => clearTimeout(handle as ReturnType<typeof setTimeout>),
    })
}
