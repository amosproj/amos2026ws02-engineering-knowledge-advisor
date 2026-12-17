import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { Markdown } from './markdown'

function render(content: string) {
    return renderToStaticMarkup(<Markdown>{content}</Markdown>)
}

describe('Markdown', () => {
    it('keeps headings and footnotes local to each message', () => {
        const source = '## Pump\n\nPressure[^1]\n\n[^1]: Manual'
        const html = renderToStaticMarkup(
            <>
                <Markdown>{source}</Markdown>
                <Markdown>{source}</Markdown>
            </>,
        )
        const ids = [...html.matchAll(/ id="([^"]+)"/g)].map((match) => match[1])
        expect(new Set(ids).size).toBe(ids.length)
    })

    it('leaves markup inert in text and code', () => {
        const html = render('<b>note</b>\n\n```\n<strong>example</strong>\n```')
        expect(html).toContain('&lt;b&gt;note&lt;/b&gt;')
        expect(html).toContain('&lt;strong&gt;example&lt;/strong&gt;')
    })

    it('keeps only image descriptions without preloading remote content', () => {
        const html = render('![Pump](https://example.org/pump.png)\n\n<img src="x">')
        expect(html).toContain('Pump')
        expect(html).not.toContain('example.org')
        expect(html).not.toContain('<img')
    })

    it.each(['https://example.org', 'http://example.org'])('opens %s safely', (url) => {
        const html = render(`[Manual](${url})`)
        expect(html).toContain(`href="${url}"`)
        expect(html).toContain('target="_blank"')
        expect(html).toContain('rel="noopener noreferrer"')
    })

    it.each([
        'javascript:alert(1)',
        'data:text/plain,abc',
        'mailto:a@b.com',
        '//example.org',
        '/local',
        'https://',
    ])('keeps the label without linking to %s', (url) => {
        const html = render(`[Manual](${url})`)
        expect(html).toContain('Manual')
        expect(html).not.toContain('<a ')
    })
})
