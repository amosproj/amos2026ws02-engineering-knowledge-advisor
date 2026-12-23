import { z } from 'zod'

import { parseJson } from '../activities/activity-handler'

const machineCardSchema = z.object({
    id: z.string().trim().min(1),
    summary: z.string().trim().optional(),
})

export function parseMachineCard(code: string) {
    const parsed = machineCardSchema.safeParse(parseJson(code))
    return parsed.success ? parsed.data : undefined
}

export function MachineCardBlock({ code }: { code: string }) {
    const card = parseMachineCard(code)
    if (!card) {
        return (
            <p className="text-muted-foreground text-xs">This machine card can't be displayed.</p>
        )
    }
    return <div className="rounded-md border p-3 wrap-anywhere">{card.summary || card.id}</div>
}
