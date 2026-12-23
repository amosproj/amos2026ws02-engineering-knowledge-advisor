import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { Markdown, type MarkdownComponents } from './markdown'

function render(content: string, components?: MarkdownComponents) {
    return renderToStaticMarkup(<Markdown components={components}>{content}</Markdown>)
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

    describe('custom components', () => {
        const components: MarkdownComponents = {
            blocks: { card: (code) => <mark>{code.trim()}</mark> },
            tags: { cite: (content) => <sup>{content}</sup> },
            links: { part: (id, label) => <button data-id={id}>{label}</button> },
        }

        it('renders tags in formatting, lists and tables', () => {
            const html = render(
                '**a <cite>1</cite>** b<cite>2</cite>\n\n- x <cite>3</cite>\n\n| h |\n| - |\n| <cite>4</cite> |',
                components,
            )
            expect(html.match(/<sup>\d<\/sup>/g)).toEqual([
                '<sup>1</sup>',
                '<sup>2</sup>',
                '<sup>3</sup>',
                '<sup>4</sup>',
            ])
            expect(html).not.toContain('&lt;cite')
        })

        it('renders blocks by language, also nested or unclosed', () => {
            const html = render('- item\n\n  ~~~card\n  A\n  ~~~\n\n```card\nB', components)
            expect(html).toContain('<mark>A</mark>')
            expect(html).toContain('<mark>B</mark>')
            expect(html).not.toContain('<pre')
        })

        it('leaves code, other tags and unknown languages untouched', () => {
            const html = render(
                '`<cite>1</cite>` <other>2</other> <cite>3</cite>\n\n```js\n<cite>4</cite>\n```\n\n```constructor\nx\n```',
                components,
            )
            expect(html).toContain('<code>&lt;cite&gt;1&lt;/cite&gt;</code>')
            expect(html).toContain('&lt;other&gt;2&lt;/other&gt;')
            expect(html).toContain('<sup>3</sup>')
            expect(html).toContain('&lt;cite&gt;4&lt;/cite&gt;')
            expect(html).toContain('x</code></pre>')
        })

        it('renders links by scheme and keeps other links as before', () => {
            const html = render(
                '[**Jaw** A](part:J1) [Manual](https://example.org) [x](other:1) [y](part)',
                components,
            )
            expect(html).toContain('<button data-id="J1"><strong>Jaw</strong> A</button>')
            expect(html).toContain('href="https://example.org"')
            expect(html).toContain(' x ')
            expect(html.match(/<button/g)).toHaveLength(1)
        })
    })
})
