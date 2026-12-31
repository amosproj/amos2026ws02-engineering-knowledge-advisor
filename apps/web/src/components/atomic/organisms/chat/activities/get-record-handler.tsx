import { cn } from 'cn'
import { z } from 'zod'

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '../../../molecules/collapsible'
import type { ToolActivity } from '../chat-model'
import {
    Chevron,
    CodeBlock,
    DetailList,
    DetailSection,
    plural,
    ToolHandler,
} from './activity-handler'

const argsSchema = z.object({ record_id: z.string().trim().min(1) })
const recordSchema = z.record(z.string(), z.unknown())

type GetRecordArgs = z.infer<typeof argsSchema>
type JsonLdNode = z.infer<typeof recordSchema>

const isNode = (value: unknown): value is JsonLdNode => recordSchema.safeParse(value).success

function previewValue(value: unknown): string | undefined {
    if (['string', 'number', 'boolean'].includes(typeof value)) return String(value)
    if (isNode(value) && typeof value['@id'] === 'string') return value['@id']
    if (!Array.isArray(value) || value.length === 0) return undefined
    const items = value.map(previewValue)
    return items.every((item) => item !== undefined) ? items.join(', ') : undefined
}

export function recordPreview(node: JsonLdNode, prefix = ''): [string, string][] {
    return Object.entries(node).flatMap(([key, value]): [string, string][] => {
        const text = previewValue(value)
        if (text !== undefined) return [[prefix + key, text]]
        if (!prefix && isNode(value)) return recordPreview(value, `${key}.`)
        return []
    })
}

export class GetRecordHandler extends ToolHandler<GetRecordArgs, JsonLdNode> {
    override readonly name = 'get_record'
    protected override readonly argsSchema = argsSchema
    protected override readonly resultSchema = recordSchema

    override sourceIds(activity: ToolActivity) {
        const ids: string[] = []
        function collect(node: unknown) {
            if (Array.isArray(node)) node.forEach(collect)
            else if (node && typeof node === 'object') {
                if ('@id' in node && typeof node['@id'] === 'string') ids.push(node['@id'])
                Object.values(node).forEach(collect)
            }
        }
        collect(this.result(activity))
        return ids
    }

    activeLabel(activity: ToolActivity) {
        const id = this.args(activity)?.record_id
        return id ? `Reading record ${id}` : 'Reading a record'
    }

    doneLabel(activity: ToolActivity) {
        const id = this.args(activity)?.record_id
        return id ? `Read record ${id}` : 'Read a record'
    }

    summary(count: number) {
        return `Read ${plural(count, 'record')}`
    }

    renderResult(activity: ToolActivity) {
        const record = this.result(activity)
        if (!record) return super.renderResult(activity)
        return (
            <DetailSection title="Record">
                <DetailList entries={recordPreview(record)} />
                <Collapsible className="min-w-0">
                    <CollapsibleTrigger
                        className={cn(
                            'group flex items-center gap-1',
                            'rounded-sm',
                            'text-foreground/80 font-medium',
                            'hover:text-foreground focus-visible:ring-ring/50 outline-none focus-visible:ring-3',
                        )}
                    >
                        Show JSON
                        <Chevron />
                    </CollapsibleTrigger>
                    <CollapsibleContent>
                        <div className="pt-1">
                            <CodeBlock>{JSON.stringify(record, null, 2)}</CodeBlock>
                        </div>
                    </CollapsibleContent>
                </Collapsible>
            </DetailSection>
        )
    }
}
