import * as React from 'react'

import { toast } from '../atomic/organisms/toast'
import { useSettings } from '../providers/settings-provider'
import { type MicCapture, startMicCapture } from './mic-capture'
import { micErrorTitle } from './model/mic-error'
import type { ClientMessage, VoiceStatus, WorkerMessage } from './model/voice-protocol'
import {
    type DictationHandlers,
    type DictationStartError,
    VoiceContext,
    type VoiceContextValue,
} from './voice-context'

const INITIAL_STATUS: VoiceStatus = {
    state: 'checking',
    downloadedBytes: 0,
    totalBytes: 0,
    slow: false,
}
const HEARTBEAT_MS = 1000
const USABLE = new Set(['cached', 'loading', 'warming-up', 'ready'])

/** `crypto.randomUUID` is missing on plain HTTP, where the rest of the app must keep working. */
const createId = () => crypto.getRandomValues(new Uint32Array(4)).join('-')

interface Connection {
    post(message: ClientMessage, transfer?: Transferable[]): void
    close(): void
}

interface ActiveSession {
    sessionId: string
    handlers: DictationHandlers
    mic?: MicCapture
    heartbeat?: ReturnType<typeof setInterval>
}

/**
 * One worker for all tabs (SharedWorker), or one for this tab when a SharedWorker cannot start or
 * cannot use WebGPU. `onFailed` is called if the SharedWorker cannot be loaded.
 */
function connect(
    onMessage: (message: WorkerMessage) => void,
    shared: boolean,
    onFailed: () => void,
): Connection {
    if (shared) {
        const worker = new SharedWorker(
            new URL('./worker/voice.shared-worker.ts', import.meta.url),
            {
                type: 'module',
                name: 'voice',
            },
        )
        worker.onerror = onFailed
        worker.port.onmessage = (event: MessageEvent<WorkerMessage>) => onMessage(event.data)
        worker.port.start()
        return {
            post: (message, transfer = []) => worker.port.postMessage(message, transfer),
            close: () => worker.port.close(),
        }
    }
    const worker = new Worker(new URL('./worker/voice.worker.ts', import.meta.url), {
        type: 'module',
    })
    worker.onmessage = (event: MessageEvent<WorkerMessage>) => onMessage(event.data)
    return {
        post: (message, transfer = []) => worker.postMessage(message, transfer),
        close: () => worker.terminate(),
    }
}

export function VoiceProvider({ children }: { children: React.ReactNode }) {
    const { settings } = useSettings()
    const [status, setStatus] = React.useState<VoiceStatus>(INITIAL_STATUS)
    const [fieldCount, setFieldCount] = React.useState(0)
    const clientId = React.useMemo(() => createId(), [])
    const connection = React.useRef<Connection | undefined>(undefined)
    /** Messages sent before the worker is connected (e.g. a prepare while the page is still starting). */
    const queued = React.useRef<ClientMessage[]>([])
    const session = React.useRef<ActiveSession | undefined>(undefined)
    const settingsRef = React.useRef(settings)
    React.useEffect(() => {
        settingsRef.current = settings
    }, [settings])

    const stopMic = React.useCallback((active: ActiveSession) => {
        active.mic?.stop()
        active.mic = undefined
    }, [])

    const closeSession = React.useCallback(
        (active: ActiveSession) => {
            stopMic(active)
            // the heartbeat runs from start until the session has ended (also while finishing)
            if (active.heartbeat) clearInterval(active.heartbeat)
            active.heartbeat = undefined
            if (session.current === active) session.current = undefined
        },
        [stopMic],
    )

    React.useEffect(() => {
        let usingShared = 'SharedWorker' in window
        // a SharedWorker that cannot start, or has no WebGPU while the page does: model in this tab
        const switchToTabWorker = () => {
            if (!usingShared) return
            usingShared = false
            open()
        }
        const onMessage = (message: WorkerMessage) => {
            const active = session.current
            switch (message.type) {
                case 'status':
                    if (
                        message.status.state === 'unsupported' &&
                        usingShared &&
                        'gpu' in navigator
                    ) {
                        switchToTabWorker()
                        return
                    }
                    setStatus(message.status)
                    return
                case 'text':
                    if (active?.sessionId === message.sessionId) {
                        active.handlers.onText(message.committed, message.tentative)
                    }
                    return
                case 'session-ended':
                    if (active?.sessionId !== message.sessionId) return
                    closeSession(active)
                    if (message.reason === 'error') {
                        toast.add({
                            type: 'error',
                            title: 'Voice input stopped',
                            description: message.error,
                        })
                    }
                    active.handlers.onEnded(message.finalText, message.reason)
                    return
                case 'session-rejected':
                    if (active?.sessionId !== message.sessionId) return
                    closeSession(active)
                    if (message.reason === 'busy') {
                        toast.add({
                            type: 'info',
                            title: 'Voice input is in use in another window.',
                        })
                    }
                    active.handlers.onEnded('', 'cancel')
                    return
            }
        }
        const open = () => {
            connection.current?.post({ type: 'bye' })
            connection.current?.close()
            const next: Connection = connect(onMessage, usingShared, () => {
                if (connection.current === next) switchToTabWorker()
            })
            connection.current = next
            const nav = navigator as Navigator & { connection?: { saveData?: boolean } }
            next.post({
                type: 'hello',
                clientId,
                autoDownload: settingsRef.current.voiceAutoDownload,
                saveData: nav.connection?.saveData ?? false,
            })
            for (const message of queued.current.splice(0)) next.post(message)
        }
        open()
        const onPageHide = () => {
            const active = session.current
            if (active) connection.current?.post({ type: 'end', sessionId: active.sessionId })
            connection.current?.post({ type: 'bye' })
        }
        // back/forward cache: pagehide said bye, so a restored page connects again
        const onPageShow = (event: PageTransitionEvent) => {
            if (event.persisted) open()
        }
        window.addEventListener('pagehide', onPageHide)
        window.addEventListener('pageshow', onPageShow)
        return () => {
            window.removeEventListener('pagehide', onPageHide)
            window.removeEventListener('pageshow', onPageShow)
            const active = session.current
            if (active) {
                connection.current?.post({ type: 'cancel', sessionId: active.sessionId })
                closeSession(active)
            }
            connection.current?.post({ type: 'bye' })
            connection.current?.close()
            connection.current = undefined
        }
    }, [clientId, closeSession, stopMic])

    const post = React.useCallback((message: ClientMessage) => {
        if (connection.current) connection.current.post(message)
        else queued.current.push(message)
    }, [])

    const startDictation = React.useCallback(
        async (handlers: DictationHandlers) => {
            const fail = (reason: DictationStartError) => Promise.reject(reason)
            if (!USABLE.has(status.state)) return fail('not-ready')
            if (status.session || session.current) return fail('busy')
            const active: ActiveSession = { sessionId: createId(), handlers }
            session.current = active
            const { sessionId } = active
            post({ type: 'start', sessionId, language: settingsRef.current.voiceLanguage })
            // from now on, so a slow mic permission prompt cannot make the session look abandoned
            active.heartbeat = setInterval(
                () => post({ type: 'heartbeat', sessionId }),
                HEARTBEAT_MS,
            )
            try {
                active.mic = await startMicCapture((frame) => {
                    if (session.current !== active || !active.mic) return
                    connection.current?.post({ type: 'audio', sessionId, samples: frame }, [
                        frame.buffer,
                    ])
                })
            } catch (error) {
                post({ type: 'cancel', sessionId })
                closeSession(active)
                toast.add({ type: 'error', title: micErrorTitle(error) })
                return fail('mic-failed')
            }
            if (session.current !== active) {
                // rejected or cancelled while the mic was opening
                active.mic.stop()
                active.mic = undefined
            }
        },
        [closeSession, post, status.session, status.state],
    )

    const endDictation = React.useCallback(() => {
        const active = session.current
        if (!active) return
        stopMic(active)
        post({ type: 'end', sessionId: active.sessionId })
    }, [post, stopMic])

    const cancelDictation = React.useCallback(() => {
        const active = session.current
        if (!active) return
        post({ type: 'cancel', sessionId: active.sessionId })
        closeSession(active)
    }, [closeSession, post])

    const registerDictationField = React.useCallback(() => {
        setFieldCount((count) => count + 1)
        return () => setFieldCount((count) => count - 1)
    }, [])

    const value = React.useMemo<VoiceContextValue>(
        () => ({
            status,
            isOwnSession: status.session?.clientId === clientId,
            micLevel: () => session.current?.mic?.level() ?? 0,
            download: () => post({ type: 'download' }),
            cancelDownload: () => post({ type: 'cancel-download' }),
            removeModel: () => post({ type: 'remove-model' }),
            prepare: () => post({ type: 'prepare' }),
            startDictation,
            endDictation,
            cancelDictation,
            hasDictationField: fieldCount > 0,
            registerDictationField,
        }),
        [
            status,
            clientId,
            post,
            startDictation,
            endDictation,
            cancelDictation,
            fieldCount,
            registerDictationField,
        ],
    )

    return <VoiceContext.Provider value={value}>{children}</VoiceContext.Provider>
}
