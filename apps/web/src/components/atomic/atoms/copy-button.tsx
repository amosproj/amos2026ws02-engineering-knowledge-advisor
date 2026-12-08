import { useEffect, useState } from 'react'
import { Copy01Icon, Tick01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

import { Button } from './button'

const COPIED_DURATION = 2000

type CopyButtonProps = {
    value: string
    label: string
    copiedLabel: string
    className?: string
}

export function CopyButton({ value, label, copiedLabel, className }: CopyButtonProps) {
    const [copied, setCopied] = useState(false)

    useEffect(() => {
        if (!copied) return
        const timeout = setTimeout(() => setCopied(false), COPIED_DURATION)
        return () => clearTimeout(timeout)
    }, [copied])

    async function copy() {
        try {
            await navigator.clipboard.writeText(value)
            setCopied(true)
        } catch {
            setCopied(false)
        }
    }

    return (
        <>
            <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                aria-label={label}
                title={copied ? copiedLabel : label}
                className={className}
                onClick={copy}
            >
                <HugeiconsIcon
                    icon={copied ? Tick01Icon : Copy01Icon}
                    strokeWidth={2}
                    aria-hidden="true"
                />
            </Button>
            <span className="sr-only" role="status">
                {copied ? copiedLabel : ''}
            </span>
        </>
    )
}
