import { useCallback, useId } from 'react'

import { Button } from '@components'

type DiscardAlertProps = {
    onDiscard: () => void
    onKeep: () => void
    description?: string
}

export function DiscardAlert({
    onDiscard,
    onKeep,
    description = 'Entered changes are not yet saved.',
}: DiscardAlertProps) {
    const titleId = useId()
    const descriptionId = useId()
    const focusRef = useCallback((button: HTMLButtonElement | null) => {
        button?.focus({ preventScroll: true })
    }, [])

    return (
        <div
            className="absolute inset-0 z-20 flex items-center justify-center bg-black/20 p-4"
            onKeyDown={(event) => {
                if (event.key === 'Escape') {
                    event.preventDefault()
                    onKeep()
                    return
                }
                if (event.key !== 'Tab') return
                const buttons = event.currentTarget.querySelectorAll('button')
                const first = buttons[0]
                const last = buttons[buttons.length - 1]
                const from = event.shiftKey ? first : last
                if (document.activeElement !== from) return
                event.preventDefault()
                const to = from === first ? last : first
                to.focus()
            }}
        >
            <div
                role="alertdialog"
                aria-modal="true"
                aria-labelledby={titleId}
                aria-describedby={descriptionId}
                className="bg-popover text-popover-foreground ring-foreground/10 grid w-full max-w-xs gap-4 rounded-xl p-4 shadow-lg ring-1"
            >
                <div className="grid gap-1.5">
                    <h2 id={titleId} className="font-medium">
                        Discard your changes?
                    </h2>
                    <p id={descriptionId} className="text-muted-foreground text-sm">
                        {description}
                    </p>
                </div>
                <div className="flex flex-wrap justify-end gap-2">
                    <Button
                        ref={focusRef}
                        variant="outline"
                        size="sm"
                        className="grow"
                        onClick={onKeep}
                    >
                        Keep editing
                    </Button>
                    <Button
                        variant="destructive"
                        size="sm"
                        className="grow"
                        onClick={onDiscard}
                    >
                        Discard changes
                    </Button>
                </div>
            </div>
        </div>
    )
}
