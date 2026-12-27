import { LiveSegmenter } from './live-segmenter'
import type {
    ClientMessage,
    SessionEndReason,
    SpokenLanguage,
    VoiceLanguage,
    VoiceStatus,
    WorkerMessage,
} from './voice-protocol'

/** The model behind the engine; the real one is Whisper on WebGPU, tests use a fake. */
export interface Transcriber {
    isCached(): Promise<boolean>
    download(
        onProgress: (loaded: number, total: number) => void,
        signal: AbortSignal,
    ): Promise<void>
    remove(): Promise<void>
    /** Onto the GPU, from the browser cache. */
    load(): Promise<void>
    /** Seconds needed for 5 s of audio; more than 5 means slower than real time. */
    warmUp(): Promise<number>
    transcribe(
        audio: Float32Array,
        language: VoiceLanguage,
    ): Promise<{ text: string; language: SpokenLanguage }>
    unload(): Promise<void>
}

export interface DeviceInfo {
    supported: boolean
    reason?: string
    slow: boolean
}

export interface EngineDeps {
    transcriber: Transcriber
    checkDevice(): Promise<DeviceInfo>
    setTimeout(fn: () => void, ms: number): unknown
    clearTimeout(handle: unknown): void
}

const IDLE_UNLOAD_MS = 10 * 60 * 1000
const ORPHAN_MS = 3000
const MAX_SESSION_MS = 5 * 60 * 1000
const MAX_SILENCE_SECONDS = 60
const WARM_UP_AUDIO_SECONDS = 5

/** Whisper markers for "nothing said", e.g. "[BLANK_AUDIO]", "(music)", "[Musik]". */
const cleanText = (text: string) =>
    text
        .replace(/\s*[[(][^\])]*[\])]\s*/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()

interface Session {
    clientId: string
    sessionId: string
    language: VoiceLanguage
    lockedLanguage?: SpokenLanguage
    segmenter: LiveSegmenter
    committed: string[]
    tentative: string
    finishing?: SessionEndReason
    orphanTimer?: unknown
    maxTimer?: unknown
}

/**
 * One model and one dictation session for every tab of the app. Lives in the SharedWorker
 * (or in a dedicated worker as fallback); tabs talk to it through `handle`.
 */
export class VoiceEngine {
    private readonly clients = new Map<string, (message: WorkerMessage) => void>()
    private status: VoiceStatus = {
        state: 'checking',
        downloadedBytes: 0,
        totalBytes: 0,
        slow: false,
    }
    private initialized?: Promise<void>
    private downloadAbort?: AbortController
    private loading?: Promise<void>
    /** A form asked to load the model before the device check was done. */
    private prepareRequested = false
    private session?: Session
    private running = false
    private pumpScheduled = false
    private idleTimer?: unknown

    private readonly deps: EngineDeps

    constructor(deps: EngineDeps) {
        this.deps = deps
    }

    addClient(clientId: string, send: (message: WorkerMessage) => void) {
        this.clients.set(clientId, send)
        send({ type: 'status', status: this.status })
    }

    /**
     * With `send`, only that connection is removed: a tab that reconnected with the same id
     * (React StrictMode, reload) keeps its newer connection when the old one says bye late.
     */
    removeClient(clientId: string, send?: (message: WorkerMessage) => void) {
        if (send && this.clients.get(clientId) !== send) return
        this.clients.delete(clientId)
        if (this.session?.clientId === clientId) this.dropSession()
    }

    async handle(clientId: string, message: ClientMessage): Promise<void> {
        const session = this.session
        const own =
            session?.clientId === clientId &&
            'sessionId' in message &&
            session.sessionId === message.sessionId
        switch (message.type) {
            case 'hello':
                this.initialized ??= this.initialize(message.autoDownload && !message.saveData)
                return this.initialized
            case 'download':
                return this.download()
            case 'cancel-download':
                this.downloadAbort?.abort()
                return
            case 'remove-model':
                return this.removeModel()
            case 'prepare':
                return this.ensureLoaded()
            case 'start':
                return this.start(clientId, message.sessionId, message.language)
            case 'audio':
                if (!own || session!.finishing) return
                session!.segmenter.push(message.samples)
                this.touch(session!)
                if (session!.segmenter.silenceSeconds >= MAX_SILENCE_SECONDS) this.finish('timeout')
                this.schedulePump()
                return
            case 'heartbeat':
                if (own) this.touch(session!)
                return
            case 'end':
                if (own) this.finish('end')
                return
            case 'cancel':
                if (own) this.dropSession()
                return
            case 'bye':
                this.removeClient(clientId)
                return
        }
    }

    // ---------- status ----------

    private setStatus(patch: Partial<VoiceStatus>) {
        this.status = { ...this.status, ...patch }
        for (const send of this.clients.values()) send({ type: 'status', status: this.status })
    }

    private sendTo(clientId: string, message: WorkerMessage) {
        this.clients.get(clientId)?.(message)
    }

    // ---------- model ----------

    private async initialize(autoDownload: boolean) {
        const device = await this.deps.checkDevice()
        if (!device.supported) {
            this.setStatus({
                state: 'unsupported',
                unsupportedReason: device.reason,
                slow: device.slow,
            })
            return
        }
        const cached = await this.deps.transcriber.isCached()
        this.setStatus({ state: cached ? 'cached' : 'not-downloaded', slow: device.slow })
        if (cached && this.prepareRequested) await this.ensureLoaded()
        else if (!cached && autoDownload) await this.download()
    }

    private async download() {
        if (this.status.state !== 'not-downloaded' && this.status.state !== 'error') return
        const abort = new AbortController()
        this.downloadAbort = abort
        this.setStatus({
            state: 'downloading',
            downloadedBytes: 0,
            totalBytes: 0,
            error: undefined,
        })
        try {
            await this.deps.transcriber.download(
                (downloadedBytes, totalBytes) => this.setStatus({ downloadedBytes, totalBytes }),
                abort.signal,
            )
            this.setStatus({ state: 'cached' })
        } catch (error) {
            if (abort.signal.aborted)
                this.setStatus({ state: 'not-downloaded', downloadedBytes: 0 })
            else this.setStatus({ state: 'error', error: (error as Error).message })
        } finally {
            this.downloadAbort = undefined
        }
    }

    private async removeModel() {
        if (this.session) this.dropSession()
        this.downloadAbort?.abort()
        if (this.loading) await this.loading.catch(() => {})
        this.clearIdleTimer()
        await this.deps.transcriber.unload()
        await this.deps.transcriber.remove()
        this.setStatus({
            state: 'not-downloaded',
            downloadedBytes: 0,
            totalBytes: 0,
            error: undefined,
        })
    }

    private async ensureLoaded(): Promise<void> {
        if (this.loading) return this.loading
        if (this.status.state === 'checking') {
            this.prepareRequested = true
            return
        }
        if (this.status.state === 'ready') {
            this.armIdleTimer()
            return
        }
        if (this.status.state !== 'cached' && this.status.state !== 'error') return
        this.loading = this.load().finally(() => {
            this.loading = undefined
        })
        return this.loading
    }

    private async load() {
        try {
            if (this.status.state === 'error') {
                // the failed model may still hold GPU memory; a lost device cannot be disposed
                await this.deps.transcriber.unload().catch(() => {})
                if (!(await this.deps.transcriber.isCached())) {
                    this.setStatus({ state: 'not-downloaded', error: undefined })
                    return
                }
            }
            this.setStatus({ state: 'loading', error: undefined })
            await this.deps.transcriber.load()
            this.setStatus({ state: 'warming-up' })
            const seconds = await this.deps.transcriber.warmUp()
            this.setStatus({
                state: 'ready',
                slow: this.status.slow || seconds > WARM_UP_AUDIO_SECONDS,
            })
            this.armIdleTimer()
            this.schedulePump()
        } catch (error) {
            this.setStatus({ state: 'error', error: (error as Error).message })
            if (this.session) this.endSession('error', (error as Error).message)
        }
    }

    private armIdleTimer() {
        this.clearIdleTimer()
        this.idleTimer = this.deps.setTimeout(() => void this.unloadIfIdle(), IDLE_UNLOAD_MS)
    }

    private clearIdleTimer() {
        if (this.idleTimer !== undefined) this.deps.clearTimeout(this.idleTimer)
        this.idleTimer = undefined
    }

    private async unloadIfIdle() {
        this.idleTimer = undefined
        if (this.session || this.status.state !== 'ready') return
        await this.deps.transcriber.unload()
        this.setStatus({ state: 'cached' })
    }

    // ---------- sessions ----------

    private start(clientId: string, sessionId: string, language: VoiceLanguage) {
        const usable = ['cached', 'loading', 'warming-up', 'ready'].includes(this.status.state)
        if (!usable) {
            this.sendTo(clientId, { type: 'session-rejected', sessionId, reason: 'not-ready' })
            return
        }
        if (this.session) {
            this.sendTo(clientId, { type: 'session-rejected', sessionId, reason: 'busy' })
            return
        }
        const session: Session = {
            clientId,
            sessionId,
            language,
            segmenter: new LiveSegmenter(),
            committed: [],
            tentative: '',
        }
        this.session = session
        this.clearIdleTimer()
        session.maxTimer = this.deps.setTimeout(() => {
            if (this.session === session) this.finish('timeout')
        }, MAX_SESSION_MS)
        this.touch(session)
        this.setStatus({ session: { clientId, sessionId, phase: 'dictating' } })
        // audio is buffered by the segmenter while the model loads
        void this.ensureLoaded()
    }

    /** Audio or a heartbeat arrived: the owning tab is still there. */
    private touch(session: Session) {
        if (session.orphanTimer !== undefined) this.deps.clearTimeout(session.orphanTimer)
        if (session.finishing) return
        session.orphanTimer = this.deps.setTimeout(() => {
            if (this.session === session) this.dropSession()
        }, ORPHAN_MS)
    }

    private finish(reason: SessionEndReason) {
        const session = this.session
        if (!session || session.finishing) return
        session.finishing = reason
        // no more audio comes; the tab waits for the final text, and a closed tab is caught by removeClient
        if (session.orphanTimer !== undefined) this.deps.clearTimeout(session.orphanTimer)
        session.orphanTimer = undefined
        this.setStatus({
            session: {
                clientId: session.clientId,
                sessionId: session.sessionId,
                phase: 'finishing',
            },
        })
        this.schedulePump()
    }

    /** Session ends without final text (cancel, tab gone). */
    private dropSession() {
        const session = this.session
        if (!session) return
        this.clearSessionTimers(session)
        this.session = undefined
        this.sendTo(session.clientId, {
            type: 'session-ended',
            sessionId: session.sessionId,
            finalText: '',
            reason: 'cancel',
        })
        this.setStatus({ session: undefined })
        if (this.status.state === 'ready') this.armIdleTimer()
    }

    private endSession(reason: SessionEndReason, error?: string) {
        const session = this.session
        if (!session) return
        this.clearSessionTimers(session)
        this.session = undefined
        this.sendTo(session.clientId, {
            type: 'session-ended',
            sessionId: session.sessionId,
            finalText: session.committed.join(' '),
            reason,
            ...(error ? { error } : {}),
        })
        this.setStatus({ session: undefined })
        if (this.status.state === 'ready') this.armIdleTimer()
    }

    private clearSessionTimers(session: Session) {
        if (session.orphanTimer !== undefined) this.deps.clearTimeout(session.orphanTimer)
        if (session.maxTimer !== undefined) this.deps.clearTimeout(session.maxTimer)
    }

    // ---------- transcription loop ----------

    /** Coalesces work so that frames arriving together are segmented together. */
    private schedulePump() {
        if (this.pumpScheduled) return
        this.pumpScheduled = true
        queueMicrotask(() => {
            this.pumpScheduled = false
            void this.pump()
        })
    }

    private async pump() {
        if (this.running || this.status.state !== 'ready') return
        const session = this.session
        if (!session) return
        this.running = true
        try {
            let action = session.segmenter.next()
            while (action && session.finishing && action.kind === 'tentative')
                action = session.segmenter.next()
            if (!action && session.finishing) action = session.segmenter.flush()
            if (action) {
                const language = session.lockedLanguage ?? session.language
                const result = await this.deps.transcriber.transcribe(action.audio, language)
                if (this.session !== session) return
                const text = cleanText(result.text)
                if (action.kind === 'commit') {
                    if (text) session.committed.push(text)
                    session.tentative = ''
                    if (session.language === 'auto') session.lockedLanguage ??= result.language
                } else {
                    session.tentative = text
                }
                this.sendTo(session.clientId, {
                    type: 'text',
                    sessionId: session.sessionId,
                    committed: session.committed.join(' '),
                    tentative: session.tentative,
                    language: session.lockedLanguage ?? result.language,
                })
            } else if (session.finishing) {
                this.endSession(session.finishing)
                return
            } else {
                return
            }
        } catch (error) {
            if (this.session === session) {
                this.setStatus({ state: 'error', error: (error as Error).message })
                this.endSession('error', (error as Error).message)
            }
            return
        } finally {
            this.running = false
            // a new session may have started while this run belonged to a cancelled one
            if (this.session !== session) this.schedulePump()
        }
        this.schedulePump()
    }
}
