import * as React from 'react'
import { Mic01Icon, MicOff01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

import { Button } from '../atomic/atoms/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '../atomic/molecules/tooltip'
import type { Dictation } from './use-dictation'

/** Kept in the button, so that only the button re-renders on every animation frame. */
function useMicLevel(read: () => number, active: boolean) {
    const [level, setLevel] = React.useState(0)
    React.useEffect(() => {
        if (!active) return
        let frame = requestAnimationFrame(function tick() {
            setLevel(read())
            frame = requestAnimationFrame(tick)
        })
        return () => cancelAnimationFrame(frame)
    }, [read, active])
    return level
}

/** Mic toggle with the reason in a tooltip when it cannot be used. */
export function DictationMicButton({
    dictation,
    className,
}: {
    dictation: Dictation
    className?: string
}) {
    const { mic } = dictation
    const listening = mic.active && !mic.finishing
    const level = useMicLevel(mic.level, listening)
    return (
        <Tooltip>
            {/* a disabled button gets no pointer events, so the tooltip sits on a wrapper */}
            <TooltipTrigger render={<span className="inline-flex rounded-full" />}>
                <Button
                    type="button"
                    size="icon-sm"
                    variant={mic.active ? 'secondary' : 'ghost'}
                    className={className}
                    disabled={mic.disabled}
                    aria-label={mic.active ? 'Stop dictation' : 'Start dictation'}
                    aria-pressed={mic.active}
                    onPointerEnter={mic.onPointerEnter}
                    onClick={mic.onClick}
                    style={
                        listening
                            ? {
                                  boxShadow: `0 0 0 ${1 + Math.min(level * 40, 5)}px var(--color-primary)`,
                              }
                            : undefined
                    }
                >
                    <HugeiconsIcon icon={mic.active ? MicOff01Icon : Mic01Icon} strokeWidth={2} />
                </Button>
            </TooltipTrigger>
            <TooltipContent>{mic.tooltip}</TooltipContent>
        </Tooltip>
    )
}

const MIRRORED = [
    'paddingTop',
    'paddingRight',
    'paddingBottom',
    'paddingLeft',
    'borderTopWidth',
    'borderRightWidth',
    'borderBottomWidth',
    'borderLeftWidth',
    'fontFamily',
    'fontSize',
    'fontWeight',
    'lineHeight',
    'letterSpacing',
] as const

/**
 * Shows the live text over the textarea (whose own text is transparent while dictating), with the
 * not yet final part muted. Place it next to the textarea inside a positioned parent.
 */
export function DictationOverlay({
    dictation,
    textareaRef,
}: {
    dictation: Dictation
    textareaRef: React.RefObject<HTMLTextAreaElement | null>
}) {
    const overlayRef = React.useRef<HTMLDivElement>(null)
    const { dictating, parts } = dictation

    // mirror the textarea's box and font, and keep the newest text in view
    React.useLayoutEffect(() => {
        const textarea = textareaRef.current
        const overlay = overlayRef.current
        if (!textarea || !overlay) return
        const style = getComputedStyle(textarea)
        for (const key of MIRRORED) overlay.style[key] = style[key]
        overlay.style.top = `${textarea.offsetTop}px`
        overlay.style.left = `${textarea.offsetLeft}px`
        overlay.style.width = `${textarea.offsetWidth}px`
        overlay.style.height = `${textarea.offsetHeight}px`
        textarea.scrollTop = textarea.scrollHeight
        overlay.scrollTop = textarea.scrollTop
    })

    if (!dictating) return null
    return (
        <div
            ref={overlayRef}
            aria-hidden="true"
            className="pointer-events-none absolute overflow-hidden border-solid border-transparent break-words whitespace-pre-wrap"
        >
            {parts.before}
            {parts.committed}
            <span className="text-muted-foreground">{parts.tentative}</span>
            {parts.after}
        </div>
    )
}
