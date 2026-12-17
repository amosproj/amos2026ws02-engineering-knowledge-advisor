import { afterEach, expect, it, vi } from 'vitest'
import { HttpError } from '@queries/query-errors'
import { streamAnswer, StreamInterruptedError } from '@queries/stream/stream-api'
import type { HarnessEvent } from '@queries/stream/stream-schema'

import { chatReducer, type ChatState } from './chat-model'
import { createChatRunner, type ChatRequest } from './chat-runner'

vi.mock('@queries/stream/stream-api', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@queries/stream/stream-api')>()),
    streamAnswer: vi.fn(),
}))

type Step = HarnessEvent | Error

// Each call to streamAnswer gets a stream fed by `push`, ignoring the abort signal like a slow server.
function controllableStreams() {
    const streams: ((step: Step) => Promise<void>)[] = []
    vi.mocked(streamAnswer).mockImplementation(async function* () {
        const queue: Step[] = []
        let wake = () => {}
        streams.push(async (step) => {
            queue.push(step)
            wake()
            await new Promise((resolve) => setTimeout(resolve))
        })
        while (true) {
            if (queue.length === 0) await new Promise<void>((resolve) => (wake = resolve))
            const step = queue.shift()!
            if (step instanceof Error) throw step
            yield step
            if (step.type === 'done' || step.type === 'error') return
        }
    })
    return streams
}

function createChat() {
    let state: ChatState = {}
    const runner = createChatRunner((action) => {
        state = chatReducer(state, action)
    })
    return { ...runner, getState: () => state }
}

const request = (question: string): ChatRequest => ({
    question,
    model: { provider: 'example', model: 'test' },
    body: { message: question, provider: 'example', model: 'test' },
})
const text = (content: string): HarnessEvent => ({ type: 'text', content })
const done: HarnessEvent = { type: 'done', provider: 'example', model: 'test' }

afterEach(() => {
    vi.mocked(streamAnswer).mockReset()
})

it('ignores late events after a cancel and keeps them out of the retried turn', async () => {
    const streams = controllableStreams()
    const chat = createChat()
    chat.start('a', request('Why?'), false)
    await streams[0](text('Partial'))
    chat.cancel('a')
    expect(chat.getState().a.turns[0]).toMatchObject({ status: 'cancelled', answer: 'Partial' })

    expect(chat.start('a', request('Why?'), true)).toBe(true)
    await streams[0](text(' late'))
    await streams[0](done)
    await streams[1](text('Fresh'))
    await streams[1](done)
    expect(chat.getState().a.turns).toHaveLength(1)
    expect(chat.getState().a.turns[0]).toMatchObject({ status: 'completed', answer: 'Fresh' })
})

it('runs conversations in parallel without mixing them and one generation at a time each', async () => {
    const streams = controllableStreams()
    const chat = createChat()
    chat.start('a', request('A'), false)
    chat.start('b', request('B'), false)
    expect(chat.start('a', request('Again'), false)).toBe(false)

    await streams[1](text('Answer B'))
    await streams[1](done)
    await streams[0](text('Answer A'))
    await streams[0](done)
    expect(chat.getState().a.turns.map((turn) => turn.answer)).toEqual(['Answer A'])
    expect(chat.getState().b.turns.map((turn) => turn.answer)).toEqual(['Answer B'])
    expect(chat.start('a', request('Again'), false)).toBe(true)
})

it('distinguishes an interruption from a failed request and keeps the partial answer', async () => {
    const streams = controllableStreams()
    const chat = createChat()
    chat.start('a', request('A'), false)
    chat.start('b', request('B'), false)

    await streams[0](text('Partial'))
    await streams[0](new StreamInterruptedError('Stream interrupted'))
    await streams[1](new HttpError('ServerError', 503, 'Provider unavailable'))
    expect(chat.getState().a.turns[0]).toMatchObject({ status: 'interrupted', answer: 'Partial' })
    expect(chat.getState().b.turns[0]).toMatchObject({
        status: 'failed',
        error: { code: 'ServerError', message: 'Provider unavailable' },
    })
})
