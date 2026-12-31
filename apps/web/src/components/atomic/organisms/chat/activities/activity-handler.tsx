import type { ReactNode } from 'react'
import { ArrowDown01Icon, Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { cn } from 'cn'
import type { z } from 'zod'

import type { ToolContext } from '@queries/stream/stream-schema'
import type { ChatActivity, ChatTurn, ToolActivity, TurnStatus } from '../chat-model'

export type ActivityStatus = 'running' | 'success' | 'error' | 'interrupted'

export const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`

export function parseJson(text: string): unknown {
    try {
        return JSON.parse(text)
    } catch {
        return undefined
    }
}

const formatValue = (value: unknown) =>
    typeof value === 'string' ? value : JSON.stringify(value, null, 2)

export function Chevron() {
    return (
        <HugeiconsIcon
            icon={ArrowDown01Icon}
            strokeWidth={2}
            aria-hidden
            className="size-3.5 shrink-0 -rotate-90 transition-transform group-data-panel-open:rotate-0"
        />
    )
}

export function DetailList({ entries }: { entries: [string, unknown][] }) {
    return (
        <dl className="@container grid min-w-0 gap-1">
            {entries.map(([key, value]) => (
                <div key={key} className="grid min-w-0 gap-x-2 @xs:grid-cols-[minmax(0,8rem)_1fr]">
                    <dt className="text-foreground/80 font-medium wrap-anywhere">{key}</dt>
                    <dd className="min-w-0 wrap-anywhere whitespace-pre-wrap">
                        {formatValue(value)}
                    </dd>
                </div>
            ))}
        </dl>
    )
}

export function CodeBlock({ children }: { children: string }) {
    return (
        <pre
            className={cn(
                'max-h-60 min-w-0 overflow-auto',
                'bg-muted rounded-md p-2',
                'font-mono text-[11px] leading-relaxed',
            )}
        >
            {children}
        </pre>
    )
}

export function DetailSection({ title, children }: { title: string; children: ReactNode }) {
    return (
        <section className="grid min-w-0 gap-1">
            <h4 className="text-foreground/80 font-medium">{title}</h4>
            {children}
        </section>
    )
}

export abstract class ActivityHandler<A extends ChatActivity> {
    readonly doneIcon = { icon: Tick02Icon, label: 'Done' }

    abstract status(activity: A, turnStatus: TurnStatus): ActivityStatus
    abstract label(activity: A, status: ActivityStatus): string
    abstract activeLabel(activity: A): string
    abstract renderDetails(activity: A): ReactNode
    abstract visible(activity: A): boolean
    abstract summary(count: number): string | undefined
    abstract error(activity: A): string | undefined
}

export class ToolHandler<Args = unknown, Result = unknown> extends ActivityHandler<ToolActivity> {
    readonly name: string | undefined = undefined
    protected readonly argsSchema: z.ZodType<Args> | undefined = undefined
    protected readonly resultSchema: z.ZodType<Result> | undefined = undefined

    args(activity: ToolActivity) {
        const parsed = this.argsSchema?.safeParse(activity.arguments)
        return parsed?.success ? parsed.data : undefined
    }

    private readonly parsed = new WeakMap<ToolActivity, Result | undefined>()

    result(activity: ToolActivity) {
        if (!activity.result || activity.result.isError) return undefined
        if (this.parsed.has(activity)) return this.parsed.get(activity)
        const parsed = this.resultSchema?.safeParse(parseJson(activity.result.content))
        const data = parsed?.success ? parsed.data : undefined
        this.parsed.set(activity, data)
        return data
    }

    toHistory?(activity: ToolActivity, turn: ChatTurn): ToolContext['data'] | undefined

    sourceIds?(activity: ToolActivity): string[]

    visible() {
        return true
    }

    status(activity: ToolActivity, turnStatus: TurnStatus): ActivityStatus {
        if (activity.result) return activity.result.isError ? 'error' : 'success'
        return turnStatus === 'pending' ? 'running' : 'interrupted'
    }

    activeLabel(activity: ToolActivity) {
        return activity.name ? `Running ${activity.name}` : 'Running a tool'
    }

    doneLabel(activity: ToolActivity) {
        return activity.name ? `Ran ${activity.name}` : 'Ran a tool'
    }

    label(activity: ToolActivity, status: ActivityStatus) {
        return status === 'success' || status === 'error'
            ? this.doneLabel(activity)
            : this.activeLabel(activity)
    }

    summary(count: number) {
        return `Ran ${plural(count, 'tool')}`
    }

    error(activity: ToolActivity) {
        if (!activity.result?.isError) return undefined
        const content = activity.result.content.trim()
        if (content.startsWith('Unknown tool: ')) return 'Unknown tool'
        const prefix = `Tool ${activity.name} failed: `
        return (content.startsWith(prefix) ? content.slice(prefix.length) : content) || undefined
    }

    renderArgs(activity: ToolActivity): ReactNode {
        const entries = Object.entries(activity.arguments ?? {})
        if (entries.length === 0) return null
        return (
            <DetailSection title="Arguments">
                <DetailList entries={entries} />
            </DetailSection>
        )
    }

    renderResult(activity: ToolActivity): ReactNode {
        const content = activity.result?.content ?? ''
        const json = parseJson(content)
        return (
            <DetailSection title="Result">
                {json === undefined ? (
                    <p className="min-w-0 wrap-anywhere whitespace-pre-wrap">{content}</p>
                ) : (
                    <CodeBlock>{JSON.stringify(json, null, 2)}</CodeBlock>
                )}
            </DetailSection>
        )
    }

    renderDetails(activity: ToolActivity) {
        const args = this.renderArgs(activity)
        const result =
            activity.result && !activity.result.isError ? this.renderResult(activity) : null
        if (!args && !result) return <p>No details.</p>
        return (
            <>
                {args}
                {result}
            </>
        )
    }
}

export function toolResults<Args, Result>(
    activities: readonly ChatActivity[],
    handler: ToolHandler<Args, Result>,
): Result[] {
    const results: Result[] = []
    for (const activity of activities) {
        if (activity.type !== 'tool' || activity.name !== handler.name) continue
        const result = handler.result(activity)
        if (result !== undefined) results.push(result)
    }
    return results
}
