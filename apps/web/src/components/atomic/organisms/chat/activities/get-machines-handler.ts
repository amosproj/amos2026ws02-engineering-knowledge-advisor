import { z } from 'zod'
import type { ToolActivity } from '../chat-model'
import { ToolHandler } from './activity-handler'

const resultSchema = z.object({
    machines: z.array(
        z.object({
            id: z.string(),
            name: z.string().optional(),
            root_assembly_group_id: z.string().optional(),
        }),
    ),
})

class GetMachinesHandler extends ToolHandler<unknown, z.output<typeof resultSchema>> {
    override readonly name = 'get_machines'
    protected override readonly resultSchema = resultSchema

    override sourceIds(activity: ToolActivity) {
        return (
            this.result(activity)?.machines.flatMap(({ id, root_assembly_group_id: root }) =>
                root ? [id, root] : [id],
            ) ?? []
        )
    }
}

export const getMachinesHandler = new GetMachinesHandler()
