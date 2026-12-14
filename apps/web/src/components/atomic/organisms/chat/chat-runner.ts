import { QueryError } from '@queries/query-errors'
import { streamAnswer, StreamInterruptedError } from '@queries/stream/stream-api'
import type { HarnessRequest } from '@queries/stream/stream-schema'

import type { ChatAction, ModelChoice } from './chat-model'

export type ChatRequest = {
    question: string
    model: ModelChoice
    body: HarnessRequest
}

export type ChatRunner = ReturnType<typeof createChatRunner>

export function createChatRunner(dispatch: (action: ChatAction) => void) {
    const idPrefix = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`
    let nextId = 0
    const running = new Map<string, { turnId: string; controller: AbortController }>()

    const run = async (
        key: string,
        turnId: string,
        controller: AbortController,
        body: HarnessRequest,
    ) => {
        const { signal } = controller
        try {
            for await (const event of streamAnswer({ body, signal })) {
                if (signal.aborted) return
                dispatch({ type: 'event', key, turnId, event })
            }
            dispatch({ type: 'stop', key, turnId, status: 'interrupted' })
        } catch (error) {
            if (signal.aborted) return
            dispatch({ type: 'stop', key, turnId, ...toFailure(error) })
        } finally {
            if (running.get(key)?.controller === controller) running.delete(key)
        }
    }

    return {
        start(key: string, { question, model, body }: ChatRequest, retry: boolean) {
            if (running.has(key)) return false
            const turnId = `${idPrefix}-${++nextId}`
            const controller = new AbortController()
            running.set(key, { turnId, controller })
            dispatch({
                type: 'start',
                key,
                retry,
                turn: {
                    id: turnId,
                    question,
                    answer: '',
                    activities: [],
                    status: 'pending',
                    model,
                },
            })
            void run(key, turnId, controller, body)
            return true
        },
        cancel(key: string) {
            const current = running.get(key)
            if (!current) return
            running.delete(key)
            current.controller.abort()
            dispatch({ type: 'stop', key, turnId: current.turnId, status: 'cancelled' })
        },
        cancelAll() {
            running.forEach(({ controller }) => controller.abort())
            running.clear()
        },
    }
}

function toFailure(error: unknown) {
    if (error instanceof StreamInterruptedError) {
        return {
            status: 'interrupted' as const,
            error: { code: error._tag, message: 'The connection was interrupted.' },
        }
    }
    if (error instanceof QueryError) {
        return { status: 'failed' as const, error: { code: error._tag, message: error.message } }
    }
    return {
        status: 'failed' as const,
        error: { code: 'unknown', message: 'Something went wrong.' },
    }
}
