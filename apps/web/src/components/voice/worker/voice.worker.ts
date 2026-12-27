/** Fallback when SharedWorker is missing: the same engine for this tab only. */
import type { ClientMessage } from '../model/voice-protocol'
import { createVoiceEngine } from './create-engine'

type DedicatedScope = {
    onmessage: ((event: MessageEvent<ClientMessage>) => void) | null
    postMessage(message: unknown): void
}

const scope = self as unknown as DedicatedScope
const engine = createVoiceEngine()
let clientId: string | undefined

scope.onmessage = (event) => {
    const data = event.data
    if (data.type === 'hello' && !clientId) {
        clientId = data.clientId
        engine.addClient(clientId, (out) => scope.postMessage(out))
    }
    if (clientId) void engine.handle(clientId, data)
}
