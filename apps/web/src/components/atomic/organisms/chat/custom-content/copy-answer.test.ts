import { describe, expect, it } from 'vitest'

import type { ChatActivity } from '../chat-model'
import { answerToCopy } from './copy-answer'

const machines: ChatActivity[] = [
    {
        type: 'tool',
        callId: '1',
        name: 'get_machines',
        arguments: {},
        result: {
            content: JSON.stringify({ machines: [{ id: 'M1', name: 'Press' }, { id: 'M2' }] }),
            isError: false,
        },
    },
]

describe('answerToCopy', () => {
    it('removes citations and keeps part labels', () => {
        expect(
            answerToCopy(
                'The [**Gripper** jaw <fact-cite>1</fact-cite>](part:A-1) and [Jaw [A]](part:J) hold < 5 kg <fact-cite>12</fact-cite>.\n\n| a |\n| --- |\n| x \\| y & z <fact-cite>2</fact-cite> |',
                [],
            ),
        ).toBe('The **Gripper** jaw and Jaw [A] hold < 5 kg.\n\n| a |\n| --- |\n| x \\| y & z |')
    })

    it('replaces machine cards by name and summary, or removes them', () => {
        const answer = [
            '```machine-card\n{"id": "M1", "summary": "Deep drawing"}\n```',
            '- ~~~machine-card\n  {"id": "M2", "summary": "Bending"}\n  ~~~\n- Item',
            '> ```machine-card\r\n> {"id": "M3"}\r\n> ```',
            '```machine-card\nnot json\n```\nEnd',
            '```machine-card\n{"id": "M1"}',
        ].join('\n\n')
        expect(answerToCopy(answer, machines)).toBe(
            '**Press**: Deep drawing\n\n- Bending\n- Item\n\nEnd\n\n**Press**',
        )
    })

    it('copies code content verbatim', () => {
        const answer =
            '`a<b` ``x`<fact-cite>1</fact-cite>``\n\n```js\n<fact-cite>2</fact-cite>\n\n\n[x](part:1)\n```\n\n    <fact-cite>3</fact-cite>\n\n```\n```\n[x](part:y)'
        expect(answerToCopy(answer, [])).toBe(
            '`a<b` ``x`<fact-cite>1</fact-cite>``\n\n```js\n<fact-cite>2</fact-cite>\n\n\n[x](part:1)\n```\n\n```\n<fact-cite>3</fact-cite>\n```\n\n```\n\n```\n\nx',
        )
    })
})
