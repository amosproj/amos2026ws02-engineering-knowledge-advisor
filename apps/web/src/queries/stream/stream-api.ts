import { EventSourceParserStream, type EventSourceMessage } from 'eventsource-parser/stream'
import {
    DecodeError,
    InvalidInputError,
    NetworkError,
    QueryError,
    toResponseError,
} from '@queries/query-errors'
import { env } from '@utils/env'
import { eventSchema, requestSchema, type HarnessEvent, type HarnessRequest } from './stream-schema'

export class StreamInterruptedError extends QueryError {
    readonly _tag = 'StreamInterrupted'
}

function decodeEvent({ event, data }: EventSourceMessage): HarnessEvent | undefined {
    if (!eventSchema.options.some((schema) => schema.shape.type.value === event)) return

    let payload: unknown
    try {
        payload = JSON.parse(data)
    } catch (error) {
        throw new DecodeError(error)
    }
    const parsed = eventSchema.safeParse(payload)
    if (!parsed.success) throw new DecodeError(parsed.error)
    if (parsed.data.type !== event)
        throw new DecodeError('Mismatched SSE event name and payload type')
    return parsed.data
}

export async function* streamAnswer({
    body,
    signal,
}: {
    body: HarnessRequest
    signal?: AbortSignal
}): AsyncGenerator<HarnessEvent> {
    const input = requestSchema.safeParse(body)
    if (!input.success) throw new InvalidInputError('Invalid body', input.error)

    let reader: ReadableStreamDefaultReader<EventSourceMessage> | undefined
    try {
        const response = await fetch(`${env.VITE_API_URL.replace(/\/$/, '')}/v1/llm/answers`, {
            method: 'POST',
            signal,
            headers: {
                Accept: 'text/event-stream, application/problem+json, application/json',
                'Content-Type': 'application/json',
            },
            body: JSON.stringify(input.data),
        })
        if (!response.ok) {
            const problem = await response.json().catch((error) => {
                if (!(error instanceof SyntaxError)) throw error
            })
            throw toResponseError(response.status, problem, [])
        }

        const contentType = response.headers.get('content-type')?.split(';')[0].trim().toLowerCase()
        if (!response.body || contentType !== 'text/event-stream') {
            await response.body?.cancel()
            throw new DecodeError('Expected an SSE response')
        }

        reader = response.body
            .pipeThrough(new TextDecoderStream())
            .pipeThrough(new EventSourceParserStream())
            .getReader()

        while (true) {
            const { done, value } = await reader.read()
            if (done) throw new StreamInterruptedError('Stream ended without a terminal event')
            signal?.throwIfAborted()
            const event = decodeEvent(value)
            if (!event) continue
            yield event
            if (event.type === 'done' || event.type === 'error') return
        }
    } catch (error) {
        signal?.throwIfAborted()
        if (error instanceof QueryError) throw error
        if (reader) throw new StreamInterruptedError('Stream interrupted', { cause: error })
        throw new NetworkError(error)
    } finally {
        await reader?.cancel().catch(() => undefined)
        reader?.releaseLock()
    }
}
