import { useEffect, useRef, useState } from 'react'
import { Alert02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

import {
    Alert,
    AlertDescription,
    AlertTitle,
    Button,
    ConfirmationPopup,
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
    DialogTrigger,
} from '@components'
import { SubscribeForm } from '@components/forms/subscribe-form'
import { cn } from 'cn'

export type FormDialogControls = {
    close: () => void
    cancel: () => void
    // While busy, the dialog cannot be closed
    setBusy: (busy: boolean) => void
    setUnsaved: (unsaved: boolean) => void
}

type FormDialogProps = {
    title: string
    description: string
    trigger?: React.ReactElement
    open?: boolean
    onOpenChange?: (open: boolean) => void
    wide?: boolean
    children: (dialog: FormDialogControls) => React.ReactNode
}

export function FormDialog({
    title,
    description,
    trigger,
    open: controlledOpen,
    onOpenChange,
    wide = false,
    children,
}: FormDialogProps) {
    const [ownOpen, setOwnOpen] = useState(false)
    const [busy, setBusy] = useState(false)
    const [unsaved, setUnsaved] = useState(false)
    const [confirmingDiscard, setConfirmingDiscard] = useState(false)
    const open = controlledOpen ?? ownOpen

    const setOpen = (nextOpen: boolean) => {
        if (!nextOpen) setUnsaved(false)
        setOwnOpen(nextOpen)
        onOpenChange?.(nextOpen)
    }

    const cancel = () => (unsaved ? setConfirmingDiscard(true) : setOpen(false))

    // The browser's own prompt on reload, closing the tab or leaving the app
    useEffect(() => {
        if (!open || !unsaved) return
        const warn = (event: BeforeUnloadEvent) => event.preventDefault()
        window.addEventListener('beforeunload', warn)
        return () => window.removeEventListener('beforeunload', warn)
    }, [open, unsaved])

    return (
        <Dialog
            open={open}
            onOpenChange={(nextOpen) => {
                if (busy) return
                if (nextOpen) setOpen(true)
                else cancel()
            }}
        >
            {trigger ? <DialogTrigger render={trigger} /> : null}
            <DialogContent
                showCloseButton={!busy}
                className={cn(
                    'flex max-h-[calc(100dvh-2rem)] flex-col overflow-hidden sm:max-w-lg',
                    wide && 'md:max-w-[min(48rem,calc(100%-2rem))]',
                )}
            >
                <DialogHeader>
                    <DialogTitle>{title}</DialogTitle>
                    <DialogDescription>{description}</DialogDescription>
                </DialogHeader>

                <div className="flex min-h-0 flex-col">
                    {children({ close: () => setOpen(false), cancel, setBusy, setUnsaved })}
                </div>
            </DialogContent>
            <ConfirmationPopup
                open={confirmingDiscard}
                onOpenChange={setConfirmingDiscard}
                title="Discard your changes?"
                description="What you entered is not saved yet."
                confirmLabel="Discard changes"
                cancelLabel="Keep editing"
                onConfirm={() => setOpen(false)}
            />
        </Dialog>
    )
}

type DialogFormProps = {
    onSubmit: () => Promise<unknown>
    submitting: boolean
    footer: React.ReactNode
    children: React.ReactNode
}

export function DialogForm({ onSubmit, submitting, footer, children }: DialogFormProps) {
    const formRef = useRef<HTMLFormElement>(null)

    return (
        <form
            ref={formRef}
            noValidate
            className="flex min-h-0 flex-col gap-6"
            onSubmit={async (event) => {
                event.preventDefault()
                await onSubmit()
                requestAnimationFrame(() => {
                    const invalid =
                        formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')
                    if (!invalid) return
                    invalid.focus({ preventScroll: true })
                    invalid.closest('[data-slot=field]')?.scrollIntoView({ block: 'nearest' })
                })
            }}
        >
            <fieldset disabled={submitting} className="contents">
                <div className="-mx-2 flex min-h-0 flex-col gap-6 overflow-y-auto px-2 py-1">
                    {children}
                </div>
                {footer}
            </fieldset>
        </form>
    )
}

type FormDialogFooterProps = {
    error: string | null
    submitLabel: string
    onCancel: () => void
}

export function FormDialogFooter({ error, submitLabel, onCancel }: FormDialogFooterProps) {
    return (
        <>
            {error ? (
                <Alert variant="destructive">
                    <HugeiconsIcon icon={Alert02Icon} strokeWidth={2} />
                    <AlertTitle>That did not work</AlertTitle>
                    <AlertDescription>{error}</AlertDescription>
                </Alert>
            ) : null}
            <DialogFooter>
                <Button type="button" variant="outline" onClick={onCancel}>
                    Cancel
                </Button>
                <SubscribeForm>{submitLabel}</SubscribeForm>
            </DialogFooter>
        </>
    )
}
