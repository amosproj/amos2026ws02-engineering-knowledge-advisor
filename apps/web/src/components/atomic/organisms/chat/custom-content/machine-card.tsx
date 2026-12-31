import type { ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useParams } from '@tanstack/react-router'
import { cn } from 'cn'
import { z } from 'zod'

import { MachinePreview } from '@pages/machines/components/machine-preview'
import { findCadFile } from '@pages/machines/models/machine-model'
import { machineQuery, type MachineView } from '@pages/machines/query/machine-api'
import { DecodeError, HttpError } from '@queries/query-errors'

import { Badge } from '../../../atoms/badge'
import { Button } from '../../../atoms/button'
import { Skeleton } from '../../../atoms/skeleton'
import type { ChatActivity } from '../chat-model'
import { getMachinesHandler } from '../activities/get-machines-handler'
import { parseJson, toolResults } from '../activities/activity-handler'

const machineCardSchema = z.object({
    id: z.string().trim().min(1),
    summary: z.string().trim().optional(),
})

type MachineCard = z.infer<typeof machineCardSchema>

export function parseMachineCard(code: string) {
    const parsed = machineCardSchema.safeParse(parseJson(code))
    return parsed.success ? parsed.data : undefined
}

export function copyMachineCard(code: string, activities: ChatActivity[]) {
    const card = parseMachineCard(code)
    if (!card) return ''
    let name: string | undefined
    for (const result of toolResults(activities, getMachinesHandler)) {
        for (const machine of result.machines) {
            if (machine.id === card.id && machine.name) name = machine.name
        }
    }
    return [name && `**${name}**`, card.summary].filter(Boolean).join(': ')
}

export function MachineCardBlock({ code }: { code: string }) {
    const card = parseMachineCard(code)
    if (!card) {
        return (
            <p className="text-muted-foreground text-xs">This machine card can't be displayed.</p>
        )
    }
    return <MachineCardView card={card} />
}

const PREVIEW = cn('w-24 @md:row-span-2 @md:w-32')

function MachineCardView({ card }: { card: MachineCard }) {
    const machine = useQuery(machineQuery(card.id))
    const { machineId } = useParams({ strict: false })
    const summary = card.summary ? (
        <p className={cn(TEXT, '@md:line-clamp-2')}>{card.summary}</p>
    ) : null

    if (machine.isPending) {
        return (
            <MachineCardSkeleton>
                {summary ?? <Skeleton className={cn(TEXT, 'h-4 rounded-md')} />}
            </MachineCardSkeleton>
        )
    }

    const notFound =
        machine.error instanceof DecodeError ||
        (machine.error instanceof HttpError && machine.error.status === 404) ||
        (machine.data && machine.data.record['@type'] !== 'Machine')
    if (notFound || !machine.data) {
        return (
            <CardFrame className={cn(notFound && 'opacity-60')}>
                <MachinePreview cadFileId={undefined} className={PREVIEW} />
                <div className="grid min-w-0 content-center justify-items-start gap-1.5">
                    <p className="text-muted-foreground">
                        {notFound
                            ? 'This machine is no longer available.'
                            : "This machine couldn't be loaded."}
                    </p>
                    {notFound ? null : (
                        <Button variant="outline" size="xs" onClick={() => void machine.refetch()}>
                            Try again
                        </Button>
                    )}
                </div>
                {summary}
            </CardFrame>
        )
    }

    const { record } = machine.data
    const isCurrent = record['@id'] === machineId

    return (
        <MachineOverview
            machine={machine.data}
            description={card.summary || record.description}
            className={cn(
                !isCurrent &&
                    'hover:bg-muted has-[a:focus-visible]:ring-ring/50 relative transition-colors has-[a:focus-visible]:ring-3',
                'overflow-hidden',
            )}
            name={
                isCurrent ? (
                    <div className="flex items-start justify-between gap-2">
                        <MachineName name={record.name} />
                        <Badge variant="secondary">Current machine</Badge>
                    </div>
                ) : (
                    <Link
                        to="/machines/$machineId"
                        params={{ machineId: record['@id'] }}
                        className="block truncate font-medium outline-none after:absolute after:inset-0 after:rounded-[inherit]"
                    >
                        {record.name}
                    </Link>
                )
            }
        >
            {summary ??
                (record.description ? (
                    <p className={cn(TEXT, 'text-muted-foreground line-clamp-2')}>
                        {record.description}
                    </p>
                ) : null)}
        </MachineOverview>
    )
}

export function MachineCardSkeleton({ children }: { children?: ReactNode }) {
    return (
        <CardFrame>
            <Skeleton className={cn(PREVIEW, 'aspect-4/3 rounded-lg')} />
            <div className="grid min-w-0 content-center gap-1.5">
                <Skeleton className="h-4 w-full max-w-40 rounded-md" />
                <Skeleton className="h-3.5 w-full max-w-28 rounded-md" />
            </div>
            {children}
        </CardFrame>
    )
}

function MachineName({ name }: { name: string }) {
    return <p className="truncate font-medium">{name}</p>
}

export function MachineOverview({
    machine,
    name,
    description,
    className,
    children,
}: {
    machine: MachineView
    name?: ReactNode
    description?: string | null
    className?: string
    children?: ReactNode
}) {
    const { record, status } = machine
    const cadFile = findCadFile(machine)
    const details = [record.identifier, record.customer].filter(Boolean).join(' · ')
    const title = [
        record.name,
        record.identifier && `Identifier: ${record.identifier}`,
        record.customer && `Customer: ${record.customer}`,
        description,
    ]
        .filter(Boolean)
        .join('\n')

    return (
        <CardFrame className={className} title={title}>
            <MachinePreview
                key={cadFile?.['@id']}
                cadFileId={status === 'ready' ? cadFile?.['@id'] : undefined}
                className={PREVIEW}
            />
            <div className="min-w-0 self-center @md:self-start">
                {name ?? <MachineName name={record.name} />}
                {details ? (
                    <p className="text-muted-foreground truncate text-xs">{details}</p>
                ) : null}
            </div>
            {children}
        </CardFrame>
    )
}

const TEXT = cn('col-span-2 min-w-0 self-start @md:col-span-1 @md:col-start-2')

function CardFrame({
    className,
    title,
    children,
}: {
    className?: string
    title?: string
    children: ReactNode
}) {
    return (
        <div className="@container w-full max-w-160 in-[li]:mt-2">
            <div
                title={title}
                className={cn(
                    'grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-2 rounded-2xl border p-2 @md:grid-rows-[auto_1fr]',
                    className,
                )}
            >
                {children}
            </div>
        </div>
    )
}
