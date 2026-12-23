import { describe, expect, it, vi } from 'vitest'

import { type DeviceInfo, type Transcriber, VoiceEngine } from './voice-engine'
import { type ClientMessage, FRAME_SAMPLES, type WorkerMessage } from './voice-protocol'

const speech = () => Float32Array.from({ length: FRAME_SAMPLES }, (_, i) => 0.3 * Math.sin(i / 3))
const silence = () => new Float32Array(FRAME_SAMPLES)
const settle = async () => {
    // the engine only uses promises and microtasks, so draining microtasks is enough
    for (let i = 0; i < 50; i++) await Promise.resolve()
}

function deferred<T = void>() {
    let resolve!: (value: T) => void
    let reject!: (error: Error) => void
    const promise = new Promise<T>((res, rej) => {
        resolve = res
        reject = rej
    })
    return { promise, resolve, reject }
}

class ManualTimers {
    now = 0
    private timers = new Map<number, { at: number; fn: () => void }>()
    private nextId = 1
    setTimeout = (fn: () => void, ms: number) => {
        const id = this.nextId++
        this.timers.set(id, { at: this.now + ms, fn })
        return id
    }
    clearTimeout = (id: unknown) => {
        this.timers.delete(id as number)
    }
    async advance(ms: number) {
        const end = this.now + ms
        for (;;) {
            const due = [...this.timers.entries()]
                .filter(([, t]) => t.at <= end)
                .sort((a, b) => a[1].at - b[1].at)[0]
            if (!due) break
            this.timers.delete(due[0])
            this.now = due[1].at
            due[1].fn()
            await settle()
        }
        this.now = end
    }
}

function setup(
    options: { cached?: boolean; device?: DeviceInfo; load?: () => Promise<void> } = {},
) {
    let calls = 0
    const transcriber = {
        isCached: vi.fn<Transcriber['isCached']>(async () => options.cached ?? true),
        download: vi.fn<Transcriber['download']>(async (onProgress) => {
            onProgress(100, 200)
            onProgress(200, 200)
        }),
        remove: vi.fn<Transcriber['remove']>(async () => {}),
        load: vi.fn<Transcriber['load']>(options.load ?? (async () => {})),
        warmUp: vi.fn<Transcriber['warmUp']>(async () => 1),
        transcribe: vi.fn<Transcriber['transcribe']>(async () => ({
            text: `w${++calls}`,
            language: 'de',
        })),
        unload: vi.fn<Transcriber['unload']>(async () => {}),
    }
    const timers = new ManualTimers()
    const engine = new VoiceEngine({
        transcriber,
        checkDevice: async () => options.device ?? { supported: true, slow: false },
        setTimeout: timers.setTimeout,
        clearTimeout: timers.clearTimeout,
    })
    const inbox: Record<string, WorkerMessage[]> = {}
    const connect = async (id: string, hello: Partial<ClientMessage> = {}) => {
        inbox[id] = []
        engine.addClient(id, (message) => inbox[id].push(message))
        await engine.handle(id, {
            type: 'hello',
            clientId: id,
            autoDownload: false,
            saveData: false,
            ...hello,
        } as ClientMessage)
        await settle()
    }
    const status = (id: string) => [...inbox[id]].reverse().find((m) => m.type === 'status')?.status
    const of = <T extends WorkerMessage['type']>(id: string, type: T) =>
        inbox[id].filter((m): m is Extract<WorkerMessage, { type: T }> => m.type === type)
    const send = async (id: string, message: ClientMessage) => {
        await engine.handle(id, message)
        await settle()
    }
    const speak = async (id: string, sessionId: string, frames: Float32Array[]) => {
        // frames of one batch arrive before the engine gets to work on them
        for (const samples of frames) void engine.handle(id, { type: 'audio', sessionId, samples })
        await settle()
    }
    return { engine, transcriber, timers, connect, status, of, send, speak }
}

const times = (n: number, make: () => Float32Array) => Array.from({ length: n }, make)

describe('VoiceEngine', () => {
    it('reports unsupported', async () => {
        const t = setup({ device: { supported: false, reason: 'no webgpu', slow: false } })
        await t.connect('a')
        expect(t.status('a')).toMatchObject({
            state: 'unsupported',
            unsupportedReason: 'no webgpu',
        })
    })

    it('auto-downloads when allowed', async () => {
        const t = setup({ cached: false })
        await t.connect('a', { autoDownload: true })
        expect(t.transcriber.download).toHaveBeenCalledOnce()
        const states = t.of('a', 'status').map((m) => m.status)
        expect(
            states.some(
                (s) =>
                    s.state === 'downloading' && s.downloadedBytes === 100 && s.totalBytes === 200,
            ),
        ).toBe(true)
        expect(t.status('a')?.state).toBe('cached')
    })

    it('does not auto-download with save-data on', async () => {
        const t = setup({ cached: false })
        await t.connect('a', { autoDownload: true, saveData: true })
        expect(t.transcriber.download).not.toHaveBeenCalled()
        expect(t.status('a')?.state).toBe('not-downloaded')
    })

    it('rejects start before download', async () => {
        const t = setup({ cached: false })
        await t.connect('a')
        await t.send('a', { type: 'start', sessionId: 's1', language: 'auto' })
        expect(t.of('a', 'session-rejected')).toEqual([
            { type: 'session-rejected', sessionId: 's1', reason: 'not-ready' },
        ])
    })

    it('buffers audio until the model is ready', async () => {
        const load = deferred()
        const t = setup({ load: () => load.promise })
        await t.connect('a')
        await t.send('a', { type: 'start', sessionId: 's1', language: 'de' })
        expect(t.status('a')?.state).toBe('loading')
        await t.speak('a', 's1', [...times(10, speech), ...times(7, silence), ...times(5, speech)])
        expect(t.transcriber.transcribe).not.toHaveBeenCalled()
        load.resolve()
        await settle()
        await t.send('a', { type: 'end', sessionId: 's1' })
        const ended = t.of('a', 'session-ended')
        expect(ended).toHaveLength(1)
        expect(ended[0]).toMatchObject({ reason: 'end', finalText: 'w2' })
        const last = t.transcriber.transcribe.mock.calls.at(-1)![0] as Float32Array
        expect(last.length).toBe(22 * FRAME_SAMPLES)
    })

    it('keeps a finishing session alive while the model is still loading', async () => {
        const load = deferred()
        const t = setup({ load: () => load.promise })
        await t.connect('a')
        await t.send('a', { type: 'start', sessionId: 's1', language: 'de' })
        await t.speak('a', 's1', times(30, speech))
        await t.send('a', { type: 'end', sessionId: 's1' })
        await t.timers.advance(5000)
        expect(t.of('a', 'session-ended')).toHaveLength(0)
        load.resolve()
        await settle()
        expect(t.of('a', 'session-ended')[0]).toMatchObject({ reason: 'end', finalText: 'w1' })
    })

    it('sends tentative text only to the owner', async () => {
        const t = setup()
        await t.connect('a')
        await t.connect('b')
        await t.send('a', { type: 'start', sessionId: 's1', language: 'de' })
        await t.speak('a', 's1', times(5, speech))
        expect(t.of('a', 'text').at(-1)).toMatchObject({ committed: '', tentative: 'w1' })
        expect(t.of('b', 'text')).toHaveLength(0)
        expect(t.status('b')?.session).toMatchObject({ clientId: 'a', phase: 'dictating' })
    })

    it('rejects a second session while one is active', async () => {
        const t = setup()
        await t.connect('a')
        await t.connect('b')
        await t.send('a', { type: 'start', sessionId: 's1', language: 'de' })
        await t.send('b', { type: 'start', sessionId: 's2', language: 'de' })
        expect(t.of('b', 'session-rejected')).toEqual([
            { type: 'session-rejected', sessionId: 's2', reason: 'busy' },
        ])
        expect(t.status('a')?.session?.sessionId).toBe('s1')
    })

    it('ends an orphaned session after 3 s', async () => {
        const t = setup()
        await t.connect('a')
        await t.connect('b')
        await t.send('a', { type: 'start', sessionId: 's1', language: 'de' })
        await t.timers.advance(2900)
        expect(t.status('b')?.session).toBeDefined()
        await t.timers.advance(200)
        expect(t.status('b')?.session).toBeUndefined()
        expect(t.of('b', 'session-ended')).toHaveLength(0)
        await t.send('b', { type: 'start', sessionId: 's2', language: 'de' })
        expect(t.of('b', 'session-rejected')).toHaveLength(0)
    })

    it('keeps an active session alive with heartbeats', async () => {
        const t = setup()
        await t.connect('a')
        await t.send('a', { type: 'start', sessionId: 's1', language: 'de' })
        for (let i = 0; i < 5; i++) {
            await t.timers.advance(1000)
            await t.send('a', { type: 'heartbeat', sessionId: 's1' })
        }
        expect(t.status('a')?.session?.sessionId).toBe('s1')
    })

    it('cancels the session of a client that disconnects', async () => {
        const t = setup()
        await t.connect('a')
        await t.connect('b')
        await t.send('a', { type: 'start', sessionId: 's1', language: 'de' })
        t.engine.removeClient('a')
        await settle()
        expect(t.status('b')?.session).toBeUndefined()
    })

    it('a reconnect with the same client id survives the old connection leaving', async () => {
        const t = setup()
        const oldInbox: WorkerMessage[] = []
        const oldSend = (message: WorkerMessage) => oldInbox.push(message)
        t.engine.addClient('a', oldSend)
        await t.connect('a')
        t.engine.removeClient('a', oldSend)
        await t.send('a', { type: 'prepare' })
        expect(t.status('a')?.state).toBe('ready')
    })

    it('silent session inserts nothing', async () => {
        const t = setup()
        await t.connect('a')
        await t.send('a', { type: 'start', sessionId: 's1', language: 'de' })
        await t.speak('a', 's1', times(30, silence))
        await t.send('a', { type: 'end', sessionId: 's1' })
        expect(t.of('a', 'session-ended')[0]).toMatchObject({ finalText: '', reason: 'end' })
        expect(t.transcriber.transcribe).not.toHaveBeenCalled()
    })

    it('removes Whisper markers such as [BLANK_AUDIO]', async () => {
        const t = setup()
        t.transcriber.transcribe.mockResolvedValueOnce({
            text: ' [BLANK_AUDIO] Hallo  ',
            language: 'de',
        })
        await t.connect('a')
        await t.send('a', { type: 'start', sessionId: 's1', language: 'de' })
        await t.speak('a', 's1', times(3, speech))
        await t.send('a', { type: 'end', sessionId: 's1' })
        expect(t.of('a', 'session-ended')[0].finalText).toBe('Hallo')
    })

    it('keeps text on transcriber failure', async () => {
        const t = setup()
        await t.connect('a')
        await t.send('a', { type: 'start', sessionId: 's1', language: 'de' })
        await t.speak('a', 's1', [...times(10, speech), ...times(7, silence)])
        t.transcriber.transcribe.mockRejectedValueOnce(new Error('GPU lost'))
        await t.speak('a', 's1', times(5, speech))
        const ended = t.of('a', 'session-ended')
        expect(ended).toHaveLength(1)
        expect(ended[0]).toMatchObject({ reason: 'error', finalText: 'w1', error: 'GPU lost' })
        expect(t.status('a')).toMatchObject({ state: 'error', session: undefined })
    })

    it('locks auto language', async () => {
        const t = setup()
        t.transcriber.transcribe.mockResolvedValueOnce({ text: 'hello', language: 'en' })
        await t.connect('a')
        await t.send('a', { type: 'start', sessionId: 's1', language: 'auto' })
        await t.speak('a', 's1', [...times(10, speech), ...times(7, silence)])
        await t.speak('a', 's1', times(5, speech))
        const languages = t.transcriber.transcribe.mock.calls.map(([, language]) => language)
        expect(languages).toEqual(['auto', 'en'])
    })

    it('prepare during the device check loads once the model is known to be cached', async () => {
        const t = setup()
        t.engine.addClient('a', () => {})
        void t.engine.handle('a', { type: 'prepare' })
        await t.connect('a')
        expect(t.status('a')?.state).toBe('ready')
    })

    it('unloads after 10 min idle', async () => {
        const t = setup()
        await t.connect('a')
        await t.send('a', { type: 'prepare' })
        expect(t.status('a')?.state).toBe('ready')
        await t.timers.advance(10 * 60 * 1000)
        expect(t.transcriber.unload).toHaveBeenCalledOnce()
        expect(t.status('a')?.state).toBe('cached')
    })

    it('marks a slow device after a slow warm-up', async () => {
        const t = setup()
        t.transcriber.warmUp.mockResolvedValueOnce(7)
        await t.connect('a')
        await t.send('a', { type: 'prepare' })
        expect(t.status('a')).toMatchObject({ state: 'ready', slow: true })
    })

    it('auto-ends after 60 s of silence', async () => {
        const t = setup()
        await t.connect('a')
        await t.send('a', { type: 'start', sessionId: 's1', language: 'de' })
        await t.speak('a', 's1', times(3, speech))
        await t.speak('a', 's1', times(600, silence))
        expect(t.of('a', 'session-ended')[0]).toMatchObject({ reason: 'timeout' })
    })

    it('auto-ends after 5 min', async () => {
        const t = setup()
        await t.connect('a')
        await t.send('a', { type: 'start', sessionId: 's1', language: 'de' })
        for (let i = 0; i < 300; i++) {
            await t.timers.advance(1000)
            await t.send('a', { type: 'heartbeat', sessionId: 's1' })
        }
        expect(t.of('a', 'session-ended')[0]).toMatchObject({ reason: 'timeout' })
    })

    it('retry after a failed download offers the download again', async () => {
        const t = setup({ cached: false })
        t.transcriber.download.mockRejectedValueOnce(new Error('network'))
        await t.connect('a')
        await t.send('a', { type: 'download' })
        expect(t.status('a')).toMatchObject({ state: 'error', error: 'network' })
        await t.send('a', { type: 'prepare' })
        expect(t.status('a')?.state).toBe('not-downloaded')
    })

    it('retry after a failed load loads again', async () => {
        const t = setup()
        t.transcriber.load.mockRejectedValueOnce(new Error('GPU lost'))
        await t.connect('a')
        await t.send('a', { type: 'prepare' })
        expect(t.status('a')?.state).toBe('error')
        await t.send('a', { type: 'prepare' })
        expect(t.status('a')?.state).toBe('ready')
    })

    it.each(['returns', 'fails'])(
        'finishes a new dictation when a cancelled run %s',
        async (how) => {
            const t = setup()
            const first = deferred<{ text: string; language: 'de' }>()
            await t.connect('a')
            await t.send('a', { type: 'prepare' })
            t.transcriber.transcribe.mockReturnValueOnce(first.promise)
            await t.send('a', { type: 'start', sessionId: 's1', language: 'de' })
            await t.speak('a', 's1', times(5, speech))
            await t.send('a', { type: 'cancel', sessionId: 's1' })
            await t.send('a', { type: 'start', sessionId: 's2', language: 'de' })
            await t.speak('a', 's2', times(5, speech))
            await t.send('a', { type: 'end', sessionId: 's2' })
            if (how === 'returns') first.resolve({ text: 'cancelled', language: 'de' })
            else first.reject(new Error('cancelled run'))
            await settle()
            const ended = t.of('a', 'session-ended').filter((m) => m.sessionId === 's2')
            expect(ended).toMatchObject([{ reason: 'end', finalText: 'w1' }])
        },
    )

    it('frees the model before a retry loads it again', async () => {
        const t = setup()
        await t.connect('a')
        await t.send('a', { type: 'prepare' })
        t.transcriber.transcribe.mockRejectedValueOnce(new Error('GPU lost'))
        await t.send('a', { type: 'start', sessionId: 's1', language: 'de' })
        await t.speak('a', 's1', times(5, speech))
        expect(t.status('a')?.state).toBe('error')
        // disposing after a lost GPU can fail too and must not block the retry
        t.transcriber.unload.mockRejectedValueOnce(new Error('device lost'))
        await t.send('a', { type: 'prepare' })
        expect(t.transcriber.unload).toHaveBeenCalledOnce()
        expect(t.transcriber.load).toHaveBeenCalledTimes(2)
        expect(t.status('a')?.state).toBe('ready')
    })

    it('removes the model', async () => {
        const t = setup()
        await t.connect('a')
        await t.send('a', { type: 'prepare' })
        await t.send('a', { type: 'remove-model' })
        expect(t.transcriber.unload).toHaveBeenCalled()
        expect(t.transcriber.remove).toHaveBeenCalledOnce()
        expect(t.status('a')?.state).toBe('not-downloaded')
    })
})
