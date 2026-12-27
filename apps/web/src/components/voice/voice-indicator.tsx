import * as React from 'react'
import {
    AlertCircleIcon,
    Cancel01Icon,
    CheckmarkCircle02Icon,
    Download04Icon,
    Mic01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { cn } from 'cn'

import { Button } from '../atomic/atoms/button'
import { Progress } from '../atomic/atoms/progress'
import {
    Popover,
    PopoverContent,
    PopoverDescription,
    PopoverHeader,
    PopoverTitle,
    PopoverTrigger,
} from '../atomic/molecules/popover'
import { downloadPercent } from './model/voice-protocol'
import { useVoice } from './voice-context'

const READY_VISIBLE_MS = 3000
const SLOW_NOTE = 'Text may appear with a delay on this computer'

const megabytes = (bytes: number) => `${Math.round(bytes / 1e6)} MB`

/** Header chip next to the CAD upload chip: download, loading, ready and errors of the voice model. */
export function VoiceIndicator() {
    const { status, hasDictationField, download, cancelDownload, prepare } = useVoice()
    const [showReady, setShowReady] = React.useState(false)
    const previous = React.useRef(status.state)

    React.useEffect(() => {
        const was = previous.current
        previous.current = status.state
        if (status.state !== 'ready' || was === 'ready') return
        setShowReady(true)
        const timer = setTimeout(() => setShowReady(false), READY_VISIBLE_MS)
        return () => clearTimeout(timer)
    }, [status.state])

    const { state } = status
    const percent = downloadPercent(status)
    let label: string
    let fill = 0
    let icon = Mic01Icon
    let destructive = false
    switch (state) {
        case 'not-downloaded':
            if (!hasDictationField) return null
            label = 'Voice model'
            icon = Download04Icon
            break
        case 'downloading':
            label = `Voice model · ${percent} %`
            fill = percent
            icon = Download04Icon
            break
        case 'loading':
        case 'warming-up':
            label = 'Voice model · loading'
            fill = 100
            break
        case 'ready':
            if (!showReady) return null
            label = 'Voice ready'
            fill = 100
            icon = CheckmarkCircle02Icon
            break
        case 'error':
            label = 'Voice model failed'
            icon = AlertCircleIcon
            destructive = true
            break
        default:
            return null
    }

    return (
        <Popover>
            <PopoverTrigger
                render={
                    <Button
                        variant={destructive ? 'destructive' : 'secondary'}
                        className="relative min-w-36 overflow-hidden"
                    />
                }
            >
                <span
                    aria-hidden="true"
                    className={cn(
                        'bg-primary/25 absolute inset-y-0 left-0 transition-[width]',
                        (state === 'loading' || state === 'warming-up') && 'animate-pulse',
                    )}
                    style={{ width: `${fill}%` }}
                />
                <HugeiconsIcon icon={icon} strokeWidth={2} data-icon="inline-start" />
                <span className="relative tabular-nums">{label}</span>
            </PopoverTrigger>
            <PopoverContent align="end" className="w-80 max-w-(--available-width)">
                <PopoverHeader>
                    <PopoverTitle>Voice input</PopoverTitle>
                    <PopoverDescription>
                        Speech is turned into text on this computer. No audio leaves it.
                    </PopoverDescription>
                </PopoverHeader>
                <div className="flex flex-col gap-3 text-sm">
                    {state === 'not-downloaded' ? (
                        <>
                            <p className="text-muted-foreground">
                                Download the voice model (about 566 MB, once per browser) to dictate
                                text.
                            </p>
                            <Button size="sm" onClick={download}>
                                <HugeiconsIcon
                                    icon={Download04Icon}
                                    strokeWidth={2}
                                    data-icon="inline-start"
                                />
                                Download
                            </Button>
                        </>
                    ) : null}
                    {state === 'downloading' ? (
                        <div className="flex items-start gap-2">
                            <Progress
                                className="flex-1"
                                value={percent}
                                aria-label="Voice model download"
                            >
                                <span className="text-muted-foreground text-xs tabular-nums">
                                    {megabytes(status.downloadedBytes)} /{' '}
                                    {megabytes(status.totalBytes)}
                                </span>
                            </Progress>
                            <Button
                                variant="ghost"
                                size="icon-sm"
                                aria-label="Cancel the voice model download"
                                onClick={cancelDownload}
                            >
                                <HugeiconsIcon icon={Cancel01Icon} strokeWidth={2} />
                            </Button>
                        </div>
                    ) : null}
                    {state === 'loading' || state === 'warming-up' ? (
                        <p className="text-muted-foreground">
                            Loading the voice model onto the graphics card.
                        </p>
                    ) : null}
                    {state === 'error' ? (
                        <>
                            <p className="text-destructive">{status.error}</p>
                            <Button size="sm" variant="secondary" onClick={prepare}>
                                Retry
                            </Button>
                        </>
                    ) : null}
                    {status.slow ? <p className="text-muted-foreground">{SLOW_NOTE}</p> : null}
                </div>
            </PopoverContent>
        </Popover>
    )
}
