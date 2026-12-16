import { afterEach, describe, expect, it, vi } from 'vitest'

async function loadEnv(apiUrl: string) {
    vi.stubEnv('VITE_API_URL', apiUrl)
    vi.resetModules()
    return (await import('./env')).env
}

describe('env', () => {
    afterEach(() => {
        vi.unstubAllEnvs()
        vi.unstubAllGlobals()
    })

    it('defaults VITE_API_URL to the same-origin proxy when empty', async () => {
        expect((await loadEnv('')).VITE_API_URL).toBe('/api')
    })

    it('keeps VITE_API_URL when set', async () => {
        expect((await loadEnv('https://api.example.com')).VITE_API_URL).toBe(
            'https://api.example.com',
        )
    })

    it('uses the runtime upload-size limit', async () => {
        vi.stubGlobal('window', { __APP_CONFIG__: { maxUploadSizeBytes: 1024 } })
        vi.resetModules()
        expect((await import('./env')).env.MAX_UPLOAD_SIZE_BYTES).toBe(1024)
    })
})
