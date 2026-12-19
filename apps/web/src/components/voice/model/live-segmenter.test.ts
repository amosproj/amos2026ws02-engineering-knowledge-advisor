import { describe, expect, it } from 'vitest'

import { LiveSegmenter } from './live-segmenter'
import { FRAME_SAMPLES } from './voice-protocol'

const speech = (amplitude = 0.3) =>
    Float32Array.from({ length: FRAME_SAMPLES }, (_, i) => amplitude * Math.sin(i / 3))
const silence = () => new Float32Array(FRAME_SAMPLES)

function pushFrames(segmenter: LiveSegmenter, frames: Float32Array[]) {
    for (const frame of frames) segmenter.push(frame)
}
const times = (n: number, make: () => Float32Array) => Array.from({ length: n }, make)

describe('LiveSegmenter', () => {
    it('never emits for silence only', () => {
        const segmenter = new LiveSegmenter()
        pushFrames(segmenter, times(50, silence))
        expect(segmenter.next()).toBeNull()
        expect(segmenter.flush()).toBeNull()
    })

    it('emits tentative text once 0.5 s of speech arrived', () => {
        const segmenter = new LiveSegmenter()
        pushFrames(segmenter, times(5, speech))
        const action = segmenter.next()
        expect(action?.kind).toBe('tentative')
        expect(action?.audio.length).toBe(5 * FRAME_SAMPLES)
        segmenter.push(speech())
        expect(segmenter.next()).toBeNull()
    })

    it('commits at a 0.7 s pause', () => {
        const segmenter = new LiveSegmenter()
        pushFrames(segmenter, [...times(10, speech), ...times(7, silence)])
        expect(segmenter.next()?.kind).toBe('commit')
        expect(segmenter.next()).toBeNull()
    })

    it('cuts in a gap after the soft limit', () => {
        const segmenter = new LiveSegmenter()
        pushFrames(segmenter, [...times(70, speech), ...times(3, silence), ...times(10, speech)])
        const action = segmenter.next()
        expect(action?.kind).toBe('commit')
        expect(action!.audio.length).toBeGreaterThan(70 * FRAME_SAMPLES)
        expect(action!.audio.length).toBeLessThan(73 * FRAME_SAMPLES)
    })

    it('forces a cut at the quietest frame after 25 s', () => {
        const segmenter = new LiveSegmenter()
        const frames = times(260, speech)
        frames[240] = speech(0.1)
        pushFrames(segmenter, frames)
        const action = segmenter.next()
        expect(action?.kind).toBe('commit')
        expect(Math.abs(action!.audio.length - 240.5 * FRAME_SAMPLES)).toBeLessThanOrEqual(
            FRAME_SAMPLES,
        )
    })

    it('keeps the audio after a commit for the next segment', () => {
        const segmenter = new LiveSegmenter()
        pushFrames(segmenter, [...times(10, speech), ...times(7, silence)])
        segmenter.next()
        pushFrames(segmenter, times(5, speech))
        const action = segmenter.flush()
        expect(action?.kind).toBe('commit')
        expect(action!.audio.length).toBe(5 * FRAME_SAMPLES)
    })

    it('never hands out more than 25 s of buffered speech', () => {
        const segmenter = new LiveSegmenter()
        pushFrames(segmenter, [...times(400, speech), ...times(8, silence)])
        const first = segmenter.next()
        expect(first?.kind).toBe('commit')
        expect(first!.audio.length).toBeLessThanOrEqual(25 * 16000)
        const rest = segmenter.flush()
        expect(rest?.kind).toBe('commit')
        expect(first!.audio.length + rest!.audio.length).toBe(408 * FRAME_SAMPLES)
    })

    it('flush drains a long buffer in pieces of at most 25 s', () => {
        const segmenter = new LiveSegmenter()
        pushFrames(segmenter, times(400, speech))
        const pieces: number[] = []
        for (let action = segmenter.flush(); action; action = segmenter.flush()) {
            pieces.push(action.audio.length)
        }
        expect(pieces.length).toBe(2)
        expect(Math.max(...pieces)).toBeLessThanOrEqual(25 * 16000)
        expect(pieces.reduce((a, b) => a + b, 0)).toBe(400 * FRAME_SAMPLES)
    })

    it('flush commits remaining speech', () => {
        const segmenter = new LiveSegmenter()
        pushFrames(segmenter, times(3, speech))
        const action = segmenter.flush()
        expect(action?.kind).toBe('commit')
        expect(action?.audio.length).toBe(3 * FRAME_SAMPLES)
    })

    it('counts trailing silence', () => {
        const segmenter = new LiveSegmenter()
        pushFrames(segmenter, [...times(3, speech), ...times(20, silence)])
        expect(segmenter.silenceSeconds).toBeCloseTo(2, 5)
        segmenter.push(speech())
        expect(segmenter.silenceSeconds).toBe(0)
    })
})
