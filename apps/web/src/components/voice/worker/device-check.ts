import type { DeviceInfo } from '../model/voice-engine'

export const UNSUPPORTED_MESSAGE = 'Voice input needs Chrome or Edge with a WebGPU graphics card'

const MIN_BINDING_BYTES = 256 * 2 ** 20

/** Runs in the worker: the adapter checked here is the one the model will use. */
export async function checkDevice(): Promise<DeviceInfo> {
    const nav = navigator as Navigator & { deviceMemory?: number }
    const slow = nav.deviceMemory !== undefined && nav.deviceMemory < 8
    const unsupported = (reason: string): DeviceInfo => ({
        supported: false,
        reason: `${UNSUPPORTED_MESSAGE} (${reason})`,
        slow,
    })
    if (!isSecureContext) return unsupported('the app must be opened over HTTPS')
    if (!nav.gpu) return unsupported('WebGPU is not available')
    const adapter = await nav.gpu.requestAdapter({ powerPreference: 'high-performance' })
    if (!adapter) return unsupported('no graphics adapter')
    if (!adapter.features.has('shader-f16'))
        return unsupported('the graphics card lacks shader-f16')
    if (adapter.limits.maxStorageBufferBindingSize < MIN_BINDING_BYTES) {
        return unsupported('the graphics card memory limits are too small')
    }
    return { supported: true, slow }
}
