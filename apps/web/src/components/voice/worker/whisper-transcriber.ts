import {
    AutoProcessor,
    AutoTokenizer,
    env,
    type PreTrainedTokenizer,
    type Processor,
    WhisperForConditionalGeneration,
} from '@huggingface/transformers'
import runtimeMjsUrl from 'onnxruntime-web/ort-wasm-simd-threaded.asyncify.mjs?url'
import runtimeWasmUrl from 'onnxruntime-web/ort-wasm-simd-threaded.asyncify.wasm?url'

import type { Transcriber } from '../model/voice-engine'
import { SAMPLE_RATE, type SpokenLanguage, type VoiceLanguage } from '../model/voice-protocol'

const REPO = 'onnx-community/whisper-large-v3-turbo'
const DTYPE = { encoder_model: 'q4f16', decoder_model_merged: 'q4f16' } as const
/** transformers.js reads its downloads from this browser cache, keyed by the full URL. */
const CACHE_NAME = 'transformers-cache'
const BASE_URL = `https://huggingface.co/${REPO}/resolve/main/`
/** Files the model needs, with their size, so the download % is right from the start. */
const FILES: readonly { file: string; bytes: number }[] = [
    { file: 'config.json', bytes: 1332 },
    { file: 'generation_config.json', bytes: 3897 },
    { file: 'preprocessor_config.json', bytes: 340 },
    { file: 'tokenizer.json', bytes: 2480617 },
    { file: 'tokenizer_config.json', bytes: 282843 },
    { file: 'onnx/encoder_model_q4f16.onnx', bytes: 369974078 },
    { file: 'onnx/decoder_model_merged_q4f16.onnx', bytes: 193505017 },
]
const MIN_FREE_BYTES = 2 ** 30
const WARM_UP_SECONDS = 5
/** Report download progress at most once per MB. */
const PROGRESS_STEP_BYTES = 2 ** 20

// WebGPU only: the runtime file below only hosts the WebGPU backend, nothing runs on the CPU.
env.allowLocalModels = false
env.useBrowserCache = true
if (env.backends.onnx.wasm) {
    env.backends.onnx.wasm.wasmPaths = { mjs: runtimeMjsUrl, wasm: runtimeWasmUrl }
}

interface Loaded {
    processor: Processor
    tokenizer: PreTrainedTokenizer
    model: WhisperForConditionalGeneration
}

export function createWhisperTranscriber(): Transcriber {
    let loaded: Loaded | undefined

    const decode = async (features: unknown, prefix: string, maxNewTokens: number) => {
        const { model, tokenizer } = loaded!
        const ids = tokenizer.encode(prefix, { add_special_tokens: false }).map(Number)
        const output = await model.generate({
            inputs: features,
            decoder_input_ids: ids,
            max_new_tokens: Math.min(maxNewTokens, 440 - ids.length),
        } as Parameters<WhisperForConditionalGeneration['generate']>[0])
        const tokens = (output as { tolist(): bigint[][] })
            .tolist()[0]
            .map(Number)
            .slice(ids.length)
        return { tokens, tokenizer }
    }

    const detectLanguage = async (features: unknown): Promise<SpokenLanguage> => {
        const { tokens, tokenizer } = await decode(features, '<|startoftranscript|>', 1)
        const token = tokenizer.decode(tokens, { skip_special_tokens: false })
        return token.includes('<|en|>') ? 'en' : 'de'
    }

    return {
        async isCached() {
            const cache = await caches.open(CACHE_NAME)
            const hits = await Promise.all(FILES.map(({ file }) => cache.match(BASE_URL + file)))
            return hits.every(Boolean)
        },

        async download(onProgress, signal) {
            const { quota = 0, usage = 0 } = await navigator.storage.estimate()
            const total = FILES.reduce((sum, { bytes }) => sum + bytes, 0)
            if (quota - usage < Math.max(MIN_FREE_BYTES, total)) {
                throw new Error(
                    'Not enough free browser storage for the voice model (about 1 GB needed)',
                )
            }
            await navigator.storage.persist?.()
            const cache = await caches.open(CACHE_NAME)
            let done = 0
            onProgress(0, total)
            for (const { file, bytes } of FILES) {
                const url = BASE_URL + file
                if (await cache.match(url)) {
                    done += bytes
                    onProgress(done, total)
                    continue
                }
                const response = await fetch(url, { signal })
                if (!response.ok || !response.body)
                    throw new Error(`Download failed (${response.status})`)
                // stream straight into the cache, counting bytes on the way (no big blob in memory)
                let received = 0
                let reported = 0
                const counted = response.body.pipeThrough(
                    new TransformStream<Uint8Array, Uint8Array>({
                        transform(chunk, controller) {
                            received += chunk.length
                            if (received - reported >= PROGRESS_STEP_BYTES) {
                                reported = received
                                onProgress(done + Math.min(received, bytes), total)
                            }
                            controller.enqueue(chunk)
                        },
                    }),
                )
                await cache.put(url, new Response(counted, { headers: response.headers }))
                done += bytes
                onProgress(done, total)
            }
        },

        async remove() {
            const cache = await caches.open(CACHE_NAME)
            await Promise.all(FILES.map(({ file }) => cache.delete(BASE_URL + file)))
        },

        async load() {
            const [processor, tokenizer, model] = await Promise.all([
                AutoProcessor.from_pretrained(REPO),
                AutoTokenizer.from_pretrained(REPO),
                WhisperForConditionalGeneration.from_pretrained(REPO, {
                    device: 'webgpu',
                    dtype: DTYPE,
                }),
            ])
            loaded = { processor, tokenizer, model: model as WhisperForConditionalGeneration }
        },

        async warmUp() {
            const started = performance.now()
            await this.transcribe(new Float32Array(WARM_UP_SECONDS * SAMPLE_RATE), 'de')
            return (performance.now() - started) / 1000
        },

        async transcribe(audio: Float32Array, language: VoiceLanguage) {
            if (!loaded) throw new Error('The voice model is not loaded')
            const { input_features } = await loaded.processor(audio)
            const spoken = language === 'auto' ? await detectLanguage(input_features) : language
            const prefix = `<|startoftranscript|><|${spoken}|><|transcribe|><|notimestamps|>`
            const { tokens, tokenizer } = await decode(input_features, prefix, 256)
            return {
                text: tokenizer.decode(tokens, { skip_special_tokens: true }).trim(),
                language: spoken,
            }
        },

        async unload() {
            const model = loaded?.model
            loaded = undefined
            await model?.dispose()
        },
    }
}
