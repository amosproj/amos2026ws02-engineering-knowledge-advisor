import { afterEach, expect, it, vi } from 'vitest'
import { DecodeError } from '@queries/query-errors'
import { streamAnswer, StreamInterruptedError } from './stream-api'

const body = { message: 'What broke?', provider: 'example', model: 'test' }
const headers = { 'Content-Type': 'text/event-stream; charset=utf-8' }
const text = 'event: text\ndata: {"type":"text","content":"Arrêt"}\n\n'
const done = 'event: done\ndata: {"type":"done","provider":"example","model":"test"}\n\n'

function respond(data: string | ReadableStream<Uint8Array>) {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(data, { headers })))
}

afterEach(() => {
    vi.unstubAllGlobals()
})

it('preserves split UTF-8 and event order across an unknown event and a failed tool', async () => {
    const tool = { type: 'tool_result', call_id: '1', content: 'Missing', is_error: true }
    const bytes = new TextEncoder().encode(
        `event: tool_result\ndata: ${JSON.stringify(tool)}\n\n` +
            'event: ping\ndata: alive\n\n' +
            text +
            done,
    )
    const split = bytes.indexOf(0xc3) + 1
    respond(
        new ReadableStream({
            start(controller) {
                controller.enqueue(bytes.slice(0, split))
                controller.enqueue(bytes.slice(split))
                controller.close()
            },
        }),
    )

    const answer = streamAnswer({ body })
    expect((await answer.next()).value).toEqual(tool)
    expect((await answer.next()).value).toEqual({ type: 'text', content: 'Arrêt' })
    expect((await answer.next()).value).toMatchObject({ type: 'done' })
    expect((await answer.next()).done).toBe(true)
})

it('reports an interruption even if the answer text was already received', async () => {
    respond(text)
    const answer = streamAnswer({ body })
    await answer.next()
    await expect(answer.next()).rejects.toBeInstanceOf(StreamInterruptedError)
})

it('distinguishes a dropped connection during a response from a failed request', async () => {
    let source!: ReadableStreamDefaultController<Uint8Array>
    respond(
        new ReadableStream({
            start(controller) {
                source = controller
                controller.enqueue(new TextEncoder().encode(text))
            },
        }),
    )
    const answer = streamAnswer({ body })
    await answer.next()
    source.error(new TypeError('Connection reset'))
    await expect(answer.next()).rejects.toBeInstanceOf(StreamInterruptedError)
})

it('delivers a harness error as the final event without waiting for done or EOF', async () => {
    const cancel = vi.fn()
    const error = { type: 'error', code: 'harness_failed', detail: 'Failed' }
    respond(
        new ReadableStream({
            start(controller) {
                controller.enqueue(
                    new TextEncoder().encode(`event: error\ndata: ${JSON.stringify(error)}\n\n`),
                )
            },
            cancel,
        }),
    )
    const answer = streamAnswer({ body })
    expect((await answer.next()).value).toEqual(error)
    expect((await answer.next()).done).toBe(true)
    await vi.waitFor(() => expect(cancel).toHaveBeenCalled())
})

it.each(['{"type":"text"}', '{"type":"future"}', '{'])(
    'rejects invalid text payload %s',
    async (data) => {
        respond(`event: text\ndata: ${data}\n\n` + done)
        await expect(streamAnswer({ body }).next()).rejects.toBeInstanceOf(DecodeError)
    },
)

it('does not deliver buffered events after cancellation', async () => {
    respond(text + done)
    const controller = new AbortController()
    const answer = streamAnswer({ body, signal: controller.signal })
    await answer.next()
    controller.abort()
    await expect(answer.next()).rejects.toBe(controller.signal.reason)
})

it('maps HTTP failures before attempting SSE decoding', async () => {
    vi.stubGlobal(
        'fetch',
        vi.fn().mockResolvedValue(Response.json({ detail: 'Provider disabled' }, { status: 503 })),
    )
    await expect(streamAnswer({ body }).next()).rejects.toMatchObject({
        _tag: 'ServerError',
        status: 503,
        message: 'Provider disabled',
    })
})
