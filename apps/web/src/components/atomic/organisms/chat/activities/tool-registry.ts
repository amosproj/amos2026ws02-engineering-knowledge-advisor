import { z } from 'zod'
import type { ToolActivity } from '../chat-model'
import { ToolHandler } from './activity-handler'
import { getMachinesHandler } from './get-machines-handler'
import { GetRecordHandler } from './get-record-handler'

const knowledgeSchema = z.object({
    records: z.array(
        z.object({
            record_id: z.string(),
            items: z.array(z.object({ id: z.string() })),
        }),
    ),
})

class GetKnowledgeHandler extends ToolHandler<unknown, z.output<typeof knowledgeSchema>> {
    override readonly name = 'get_knowledge'
    protected override readonly resultSchema = knowledgeSchema

    override sourceIds(activity: ToolActivity) {
        return (
            this.result(activity)?.records.flatMap((record) => [
                record.record_id,
                ...record.items.map((item) => item.id),
            ]) ?? []
        )
    }
}

const factsSchema = z.object({ facts: z.array(z.object({ record_id: z.string() })) })

class RetrieveFactsHandler extends ToolHandler<unknown, z.output<typeof factsSchema>> {
    override readonly name = 'retrieve_facts'
    protected override readonly resultSchema = factsSchema

    override sourceIds(activity: ToolActivity) {
        return this.result(activity)?.facts.map((fact) => fact.record_id) ?? []
    }
}

export const fallback = new ToolHandler()
const handlers: ToolHandler[] = [
    new GetRecordHandler(),
    getMachinesHandler,
    new GetKnowledgeHandler(),
    new RetrieveFactsHandler(),
]
const tools = new Map(handlers.map((handler) => [handler.name, handler]))

export function toolHandlerFor(activity: ToolActivity) {
    return tools.get(activity.name) ?? fallback
}
