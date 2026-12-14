import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'

import { Chat } from './chat'

it('renders Markdown only in assistant messages', () => {
    const html = renderToStaticMarkup(
        <Chat
            label="Chat"
            messages={[
                { id: '1', role: 'user', content: '**Question**' },
                { id: '2', role: 'assistant', content: '**Answer**' },
            ]}
            onSend={() => {}}
        />,
    )

    expect(html.match(/data-slot="bubble"/g)).toHaveLength(1)
    expect(html).toContain('data-align="end"')
    expect(html).toContain('**Question**')
    expect(html).toContain('<strong>Answer</strong>')
})
