import { cn } from 'cn'

import { CopyButton } from '@components'

type LastEditedByProps = {
    name: string
    email?: string
    className?: string
}

export function LastEditedBy({ name, email, className }: LastEditedByProps) {
    return (
        <div className={cn('group/editor flex min-w-0 items-center', className)}>
            <p
                className="text-muted-foreground min-w-0 truncate text-xs"
                title={`Last edited by ${email ? `${name} <${email}>` : name}`}
            >
                by{' '}
                {email ? (
                    <a
                        href={`mailto:${email}`}
                        className="text-foreground underline-offset-2 hover:underline"
                    >
                        {name}
                    </a>
                ) : (
                    <span className="text-foreground">{name}</span>
                )}
            </p>
            <CopyButton
                key={name}
                value={name}
                label="Copy name"
                copiedLabel="Name copied"
                className="text-muted-foreground size-4 opacity-0 group-hover/editor:opacity-100 focus-visible:opacity-100 pointer-coarse:opacity-100"
            />
        </div>
    )
}
