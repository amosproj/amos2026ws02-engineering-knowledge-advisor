/** AudioWorklet: hands every 128-sample block of the mic (already at the context's 16 kHz) to the tab. */
declare class AudioWorkletProcessor {
    readonly port: MessagePort
}
declare function registerProcessor(name: string, processor: typeof AudioWorkletProcessor): void

class PcmCapture extends AudioWorkletProcessor {
    process(inputs: Float32Array[][]) {
        const channel = inputs[0]?.[0]
        if (channel) this.port.postMessage(channel.slice(0))
        return true
    }
}

registerProcessor('pcm-capture', PcmCapture)
