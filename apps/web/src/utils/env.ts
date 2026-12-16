import { z } from 'zod'

// VITE_* values are inlined at build time (see the web build args in compose.yaml).
// Unset build args arrive as empty strings, so treat them like missing values.
const envSchema = z.object({
    VITE_API_URL: z
        .string()
        .optional()
        .transform((value) => value || '/api'),
})

declare global {
    interface Window {
        __APP_CONFIG__?: {
            maxUploadSizeBytes?: number
        }
    }
}

const parsed = envSchema.safeParse(import.meta.env)

if (!parsed.success) {
    throw new Error(`Invalid frontend environment:\n${z.prettifyError(parsed.error)}`)
}

export const env = {
    ...parsed.data,
    MAX_UPLOAD_SIZE_BYTES: z
        .number()
        .int()
        .positive()
        .max(5 * 1024 * 1024 * 1024)
        .parse(
            typeof window === 'undefined'
                ? 5 * 1024 * 1024 * 1024
                : window.__APP_CONFIG__?.maxUploadSizeBytes,
        ),
}
