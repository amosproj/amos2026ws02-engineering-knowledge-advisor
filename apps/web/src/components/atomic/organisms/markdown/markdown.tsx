import { Fragment, memo, useId, useMemo, type ComponentProps, type ReactNode } from 'react'
import { cn } from 'cn'
import { compiler, RuleType, type MarkdownToJSX } from 'markdown-to-jsx/react'

import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '../table'

function MarkdownLink({ href, children }: ComponentProps<'a'>) {
    if (!href || !/^https?:\/\//i.test(href) || !URL.canParse(href)) return children

    return (
        <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="text-primary underline underline-offset-2"
        >
            {children}
        </a>
    )
}

function MarkdownContainer({ children }: ComponentProps<'div'>) {
    return <div>{children}</div>
}

const options: MarkdownToJSX.Options = {
    disableParsingRawHTML: true,
    forceBlock: true,
    wrapper: null,
    overrides: {
        a: MarkdownLink,
        img: ({ alt }: ComponentProps<'img'>) => alt ?? null,
        footer: MarkdownContainer,
        div: MarkdownContainer,
        input: ({ checked }: ComponentProps<'input'>) => (
            <input type="checkbox" checked={checked} disabled aria-label="Task status" />
        ),
        table: Table,
        thead: TableHeader,
        tbody: TableBody,
        tr: TableRow,
        th: TableHead,
        td: TableCell,
    },
}

export type MarkdownComponents = {
    blocks?: Record<string, (code: string) => ReactNode>
    tags?: Record<string, (content: string) => ReactNode>
    links?: Record<string, (target: string, label: ReactNode) => ReactNode>
}

function customRenderer({ blocks = {}, tags = {}, links = {} }: MarkdownComponents) {
    const names = Object.keys(tags)
    const tagPattern = names.length > 0 ? new RegExp(`<(${names.join('|')})>([^<]*)</\\1>`) : null

    const renderRule: MarkdownToJSX.Options['renderRule'] = (next, node, children, state) => {
        if (node.type === RuleType.link && node.target) {
            const colon = node.target.indexOf(':')
            const scheme = node.target.slice(0, colon)
            if (colon > 0 && Object.hasOwn(links, scheme)) {
                return (
                    <Fragment key={state.key}>
                        {links[scheme](
                            node.target.slice(colon + 1),
                            children(node.children, state),
                        )}
                    </Fragment>
                )
            }
        }
        if (node.type === RuleType.codeBlock && node.lang && Object.hasOwn(blocks, node.lang)) {
            return <Fragment key={state.key}>{blocks[node.lang](node.text)}</Fragment>
        }
        if (node.type !== RuleType.text || !tagPattern?.test(node.text)) return next()
        const parts = node.text.split(tagPattern)
        return (
            <Fragment key={state.key}>
                {parts.map((part, index) => {
                    if (index % 3 === 0) return part
                    if (index % 3 === 2) return null
                    return <Fragment key={index}>{tags[part](parts[index + 1])}</Fragment>
                })}
            </Fragment>
        )
    }
    return renderRule
}

type MarkdownProps = {
    children: string
    className?: string
    components?: MarkdownComponents
}

export const Markdown = memo(function Markdown({ children, className, components }: MarkdownProps) {
    const id = useId()
    const renderRule = useMemo(() => components && customRenderer(components), [components])
    return (
        <div
            className={cn(
                'min-w-0 space-y-3 leading-relaxed wrap-anywhere [&_p:empty]:hidden',
                '[&_:is(h1,h2,h3,h4,h5,h6)]:font-semibold [&_h1]:text-xl [&_h2]:text-lg [&_h3]:text-base',
                '[&_:is(ul,ol)]:pl-5 [&_li+li]:mt-1 [&_ol]:list-decimal [&_ul]:list-disc',
                '[&_blockquote]:text-muted-foreground [&_blockquote]:border-l-2 [&_blockquote]:pl-3',
                '[&_code]:bg-background [&_code]:rounded [&_code]:border [&_code]:px-1 [&_code]:font-mono',
                '[&_pre]:bg-background [&_pre]:overflow-x-auto [&_pre]:rounded-md [&_pre]:border [&_pre]:p-3 [&_pre_code]:border-0 [&_pre_code]:p-0',
                className,
            )}
        >
            {compiler(children, {
                ...options,
                renderRule,
                slugify: (text, slugify) => `${id}-${slugify(text)}`,
            })}
        </div>
    )
})
