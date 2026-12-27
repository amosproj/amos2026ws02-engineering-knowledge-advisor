/** One voice engine for every tab of the app (Chrome/Edge 124+: WebGPU in a SharedWorker). */
import type { ClientMessage, WorkerMessage } from '../model/voice-protocol'
import { createVoiceEngine } from './create-engine'

type SharedScope = { onconnect: ((event: MessageEvent) => void) | null }

const engine = createVoiceEngine()

;(self as unknown as SharedScope).onconnect = (event) => {
    const port = event.ports[0]
    let clientId: string | undefined
    const send = (out: WorkerMessage) => port.postMessage(out)
    port.onmessage = (message: MessageEvent<ClientMessage>) => {
        const data = message.data
        if (data.type === 'hello' && !clientId) {
            clientId = data.clientId
            engine.addClient(clientId, send)
        }
        if (!clientId) return
        if (data.type === 'bye') {
            // only this port leaves; a newer port of the same tab stays connected
            engine.removeClient(clientId, send)
            port.close()
            return
        }
        void engine.handle(clientId, data)
    }
    port.start()
}
