import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'

import { Chat } from './chat'
import type { ChatTurn } from './chat-model'
import type { UseChatResult } from './use-chat'

const turn = (status: ChatTurn['status'], answer: string): ChatTurn => ({
    id: status,
    question: 'Question',
    answer,
    activities: [],
    status,
    model: { provider: 'example', model: 'test' },
})

function render(turns: ChatTurn[]) {
    const chat = {
        conversation: { id: 'assistant', turns, draft: '', model: undefined },
        providers: { data: [] },
        isPending: false,
        canSend: false,
        canRetry: true,
        maxLength: 32_000,
    } as unknown as UseChatResult
    return renderToStaticMarkup(<Chat label="Chat" chat={chat} />)
}

it('keeps the partial answer of a failed turn and offers a retry', () => {
    const failed = { ...turn('failed', 'Partial'), error: { code: 'x', message: 'Harness failed' } }
    const html = render([failed])

    expect(html).toContain('Partial')
    expect(html).toContain('Harness failed')
    expect(html).toContain('Retry')
})
