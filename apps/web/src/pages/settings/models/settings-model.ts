import { z } from 'zod'

import { MOUSE_PROFILE_IDS } from '@pages/machines/models/mouse-profile-model'

export const THEMES = ['system', 'light', 'dark'] as const
export type Theme = (typeof THEMES)[number]

export const NAVIGATION_SPEEDS = ['slow', 'normal', 'fast'] as const
export type NavigationSpeed = (typeof NAVIGATION_SPEEDS)[number]

export const SELECTION_STYLES = ['opaque', 'sketch'] as const
export type SelectionStyle = (typeof SELECTION_STYLES)[number]

export const VOICE_LANGUAGES = ['auto', 'de', 'en'] as const
export type VoiceLanguage = (typeof VOICE_LANGUAGES)[number]

const settingsSchema = z.object({
    theme: z.enum(THEMES).catch('system'),
    sidebarOpen: z.boolean().catch(false),
    mouseProfile: z.enum(MOUSE_PROFILE_IDS).catch('default'),
    navigationSpeed: z.enum(NAVIGATION_SPEEDS).catch('normal'),
    invertZoom: z.boolean().catch(false),
    zoomToCursor: z.boolean().catch(true),
    showViewCube: z.boolean().catch(true),
    focusOnSelect: z.boolean().catch(true),
    selectionStyle: z.enum(SELECTION_STYLES).catch('sketch'),
    userName: z.string().catch(''),
    userEmail: z.string().catch(''),
    voiceAutoDownload: z.boolean().catch(true),
    voiceLanguage: z.enum(VOICE_LANGUAGES).catch('auto'),
})

export type Settings = z.output<typeof settingsSchema>

export const DEFAULT_SETTINGS: Settings = settingsSchema.parse({})

export function parseStoredSettings(raw: string | null): Settings {
    if (raw === null) return DEFAULT_SETTINGS
    try {
        const result = settingsSchema.safeParse(JSON.parse(raw))
        return result.success ? result.data : DEFAULT_SETTINGS
    } catch {
        return DEFAULT_SETTINGS
    }
}

export const SETTINGS_SECTIONS = [
    { id: 'general', label: 'General' },
    { id: 'user', label: 'User' },
    { id: 'viewer', label: '3D Viewer' },
    { id: 'voice', label: 'Voice input' },
] as const

export const settingsSearchSchema = z.object({
    section: z.enum(['general', 'user', 'viewer', 'voice']).optional().catch(undefined),
})

export const userIdentitySchema = z.object({
    name: z
        .string()
        .trim()
        .min(1, 'Enter your name.')
        .max(100, 'The name must be 100 characters or fewer.'),
    email: z
        .string()
        .trim()
        .max(254, 'The email must be 254 characters or fewer.')
        .refine(
            (email) => email === '' || z.email().safeParse(email).success,
            'Enter a valid email address.',
        ),
})

export type UserIdentity = z.output<typeof userIdentitySchema>
