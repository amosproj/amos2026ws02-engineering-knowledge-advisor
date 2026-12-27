import workletUrl from './pcm-worklet.ts?worker&url'
import { FRAME_SAMPLES, SAMPLE_RATE } from './model/voice-protocol'

export interface MicCapture {
    stop(): void
    /** RMS of the latest 100 ms, 0..1. */
    level(): number
}

/** Opens the mic and calls `onFrame` with 100 ms frames of 16 kHz mono audio. Throws `NotAllowedError` if denied. */
export async function startMicCapture(onFrame: (frame: Float32Array) => void): Promise<MicCapture> {
    const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
            channelCount: 1,
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
        },
    })
    const context = new AudioContext({ sampleRate: SAMPLE_RATE })
    try {
        await context.audioWorklet.addModule(workletUrl)
    } catch (error) {
        stream.getTracks().forEach((track) => track.stop())
        void context.close()
        throw error
    }
    const source = context.createMediaStreamSource(stream)
    const node = new AudioWorkletNode(context, 'pcm-capture')
    let frame = new Float32Array(FRAME_SAMPLES)
    let filled = 0
    let level = 0
    node.port.onmessage = (event: MessageEvent<Float32Array>) => {
        let block = event.data
        while (block.length > 0) {
            const take = Math.min(block.length, FRAME_SAMPLES - filled)
            frame.set(block.subarray(0, take), filled)
            filled += take
            block = block.subarray(take)
            if (filled === FRAME_SAMPLES) {
                let sum = 0
                for (const sample of frame) sum += sample * sample
                level = Math.sqrt(sum / FRAME_SAMPLES)
                onFrame(frame)
                frame = new Float32Array(FRAME_SAMPLES)
                filled = 0
            }
        }
    }
    source.connect(node)
    // keep the graph running without playing the mic back on the speakers
    const mute = context.createGain()
    mute.gain.value = 0
    node.connect(mute).connect(context.destination)

    return {
        stop() {
            node.port.onmessage = null
            source.disconnect()
            node.disconnect()
            stream.getTracks().forEach((track) => track.stop())
            void context.close()
        },
        level: () => level,
    }
}
