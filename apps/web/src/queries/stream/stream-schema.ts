import { z } from 'zod'

const message = z.string().min(1).max(32_000)

export const requestSchema = z.object({
    message,
    provider: z.string().min(1).max(40),
    model: z.string().min(1).max(200),
    history: z
        .array(z.object({ role: z.enum(['user', 'assistant']), content: message }))
        .max(40)
        .optional(),
})

export const usageSchema = z.object({
    prompt_tokens: z.int().nullish(),
    completion_tokens: z.int().nullish(),
    total_tokens: z.int().nullish(),
})

export const eventSchema = z.discriminatedUnion('type', [
    z.object({ type: z.literal('text'), content: z.string() }),
    z.object({ type: z.literal('harness_reasoning'), content: z.string() }),
    z.object({
        type: z.literal('tool_call'),
        call_id: z.string(),
        name: z.string(),
        arguments: z.record(z.string(), z.json()),
    }),
    z.object({
        type: z.literal('tool_result'),
        call_id: z.string(),
        content: z.string(),
        is_error: z.boolean().default(false),
    }),
    z.object({
        type: z.literal('done'),
        provider: z.string(),
        model: z.string(),
        finish_reason: z.string().nullish(),
        usage: usageSchema.nullish(),
    }),
    z.object({ type: z.literal('error'), code: z.string(), detail: z.string() }),
])

export type HarnessRequest = z.input<typeof requestSchema>
export type HarnessEvent = z.output<typeof eventSchema>
