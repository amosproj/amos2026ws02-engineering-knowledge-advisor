import { FRAME_SAMPLES, SAMPLE_RATE } from './voice-protocol'

/**
 * Cuts live mic audio into segments for Whisper (ported from the evaluated playground, ticket #181).
 * - After enough new audio, the open segment is transcribed again: tentative (grey) text.
 * - At a pause after speech the segment is committed (final text) and a new one starts.
 * - After `softSegmentSeconds` it is also committed at a shorter gap between sentences, cut in the
 *   middle of the gap; at `maxSegmentSeconds` at the quietest 100 ms (Whisper's window is 30 s).
 * - Pure silence is never handed out (Whisper invents words on silence).
 */
export interface SegmenterOptions {
    stepSeconds: number
    pauseSeconds: number
    softSegmentSeconds: number
    gapSeconds: number
    maxSegmentSeconds: number
}

export const DEFAULT_SEGMENTER_OPTIONS: SegmenterOptions = {
    stepSeconds: 0.4,
    pauseSeconds: 0.7,
    softSegmentSeconds: 6,
    gapSeconds: 0.25,
    maxSegmentSeconds: 25,
}

export type SegmenterAction = { kind: 'tentative' | 'commit'; audio: Float32Array }

const SR = SAMPLE_RATE
const FRAME = FRAME_SAMPLES
/** A segment needs this much audio before the first run. */
const MIN_RUN_SAMPLES = SR / 2
/** At the end of a session, less than this is not worth transcribing. */
const MIN_FLUSH_SAMPLES = Math.round(0.3 * SR)

function rms(a: Float32Array, from = 0, to = a.length) {
    let sum = 0
    for (let i = from; i < to; i++) sum += a[i] * a[i]
    return Math.sqrt(sum / Math.max(1, to - from))
}

export class LiveSegmenter {
    private readonly options: SegmenterOptions
    private segment = new Float32Array(0)
    private lastRunLength = 0
    /** Noise floor estimate (RMS): drops fast, rises slowly. */
    private floor = 0.003
    private trailingSilence = 0

    constructor(options: Partial<SegmenterOptions> = {}) {
        this.options = { ...DEFAULT_SEGMENTER_OPTIONS, ...options }
    }

    /** Seconds of silence since the last speech frame. */
    get silenceSeconds() {
        return this.trailingSilence
    }

    push(frame: Float32Array) {
        const level = rms(frame)
        this.floor = level < this.floor ? level : Math.min(this.floor + 0.00002, level)
        this.trailingSilence = level > this.threshold ? 0 : this.trailingSilence + frame.length / SR
        const next = new Float32Array(this.segment.length + frame.length)
        next.set(this.segment)
        next.set(frame, this.segment.length)
        this.segment = next
    }

    /** What to transcribe now, if anything. Call only when no transcription is running. */
    next(): SegmenterAction | null {
        const n = this.segment.length
        const { stepSeconds, softSegmentSeconds, maxSegmentSeconds } = this.options
        if (n < MIN_RUN_SAMPLES || n - this.lastRunLength < stepSeconds * SR) return null
        if (!this.hasSpeech(n)) {
            // only silence so far: keep the last 0.5 s, a word may be starting
            if (n > 2 * SR) this.segment = this.segment.slice(n - SR / 2)
            this.lastRunLength = this.segment.length
            return null
        }
        this.lastRunLength = n
        const max = Math.floor(maxSegmentSeconds * SR)
        let cut = -1
        if (this.pausedAtEnd(n)) cut = n
        else if (n >= softSegmentSeconds * SR) cut = this.lastGapCut(n)
        // Whisper reads at most 30 s: a longer piece (audio buffered while the model loaded) is cut
        if ((cut < 0 && n >= max) || cut > max) cut = this.quietestCut(max)
        if (cut < 0) return { kind: 'tentative', audio: this.segment.slice(0, n) }
        return this.commit(cut)
    }

    /**
     * End of session: commit what is left, at most `maxSegmentSeconds` per call; call again until
     * it returns null (nothing left with speech).
     */
    flush(): SegmenterAction | null {
        const n = this.segment.length
        if (n < MIN_FLUSH_SAMPLES || !this.hasSpeech(n)) {
            this.segment = new Float32Array(0)
            this.lastRunLength = 0
            return null
        }
        const max = Math.floor(this.options.maxSegmentSeconds * SR)
        return this.commit(n > max ? this.quietestCut(max) : n)
    }

    private commit(cut: number): SegmenterAction {
        const audio = this.segment.slice(0, cut)
        this.segment = this.segment.slice(cut)
        this.lastRunLength = 0
        return { kind: 'commit', audio }
    }

    private get threshold() {
        return Math.max(0.006, this.floor * 3)
    }

    private hasSpeech(n: number) {
        for (let p = 0; p + FRAME <= n; p += FRAME) {
            if (rms(this.segment, p, p + FRAME) > this.threshold) return true
        }
        return false
    }

    /** Quiet relative to this segment's own speech: 20 % of the 80th-percentile frame RMS. */
    private quietThreshold(n: number) {
        const levels: number[] = []
        for (let p = 0; p + FRAME <= n; p += FRAME) levels.push(rms(this.segment, p, p + FRAME))
        levels.sort((a, b) => a - b)
        const p80 = levels[Math.floor(levels.length * 0.8)] ?? 0
        return Math.max(this.threshold, 0.2 * p80)
    }

    private pausedAtEnd(n: number) {
        const pause = Math.floor(this.options.pauseSeconds * SR)
        if (n <= pause) return false
        const quiet = this.quietThreshold(n)
        for (let p = n - pause; p + FRAME <= n; p += FRAME) {
            if (rms(this.segment, p, p + FRAME) > quiet) return false
        }
        return true
    }

    /** Middle of the latest quiet run of at least `gapSeconds` (50 ms steps) followed by speech. */
    private lastGapCut(n: number) {
        const step = SR / 20
        const minSteps = Math.round(this.options.gapSeconds * 20)
        const quietLevel = this.quietThreshold(n)
        let quiet = 0
        let seenSpeech = false
        for (let p = n - step; p >= 0; p -= step) {
            if (rms(this.segment, p, p + step) <= quietLevel) {
                quiet++
                continue
            }
            if (seenSpeech && quiet >= minSteps) {
                const cut = p + step + Math.floor((quiet * step) / 2)
                return cut >= 2 * SR ? cut : -1
            }
            quiet = 0
            seenSpeech = true
        }
        return -1
    }

    /** Quietest 100 ms frame in the 4 s before `n`. */
    private quietestCut(n: number) {
        let best = n
        let bestLevel = Infinity
        for (let p = Math.max(SR, n - 4 * SR); p + FRAME <= n; p += FRAME) {
            const level = rms(this.segment, p, p + FRAME)
            if (level < bestLevel) {
                bestLevel = level
                best = p + FRAME / 2
            }
        }
        return best
    }
}
