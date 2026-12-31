import { z } from 'zod'
import { ToolHandler } from './activity-handler'

const resultSchema = z.object({
    machines: z.array(z.object({ id: z.string(), name: z.string().optional() })),
})

class GetMachinesHandler extends ToolHandler<unknown, z.output<typeof resultSchema>> {
    override readonly name = 'get_machines'
    protected override readonly resultSchema = resultSchema
}

export const getMachinesHandler = new GetMachinesHandler()
