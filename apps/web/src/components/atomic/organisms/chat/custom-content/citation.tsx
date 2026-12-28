import { createContext, use, useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { cn } from 'cn'

import { recordAncestorsQuery, type AncestorRecord } from '@pages/machines/query/machine-api'
import { HttpError } from '@queries/query-errors'

import { Button } from '../../../atoms/button'
import { Skeleton } from '../../../atoms/skeleton'
import { Popover, PopoverContent, PopoverTrigger } from '../../../molecules/popover'
import { citationIds, describeSource } from './citations'
import { OpenMachineContext, PartButton, PartLinkDialog } from './part-link'

export const CitationContext = createContext<ReadonlyMap<string, number>>(new Map())

type Part = { id: string; label: string }

const nameOf = (record: AncestorRecord) => record.name ?? record['@id']

export function Citations({ content }: { content: string }) {
    const numbers = use(CitationContext)
    return [...new Set(citationIds(content))].flatMap((id) => {
        const number = numbers.get(id)
        return number ? [<Citation key={id} id={id} number={number} />] : []
    })
}

function Citation({ id, number }: { id: string; number: number }) {
    const [open, setOpen] = useState(false)
    const [part, setPart] = useState<Part>()
    const [partOpen, setPartOpen] = useState(false)

    return (
        <>
            <Popover open={open} onOpenChange={setOpen}>
                <PopoverTrigger
                    openOnHover
                    delay={200}
                    closeDelay={200}
                    aria-label={`Source ${number}`}
                    className={cn(
                        'relative top-[-0.45em] mx-px inline-flex h-[1.5em] min-w-[1.5em] items-center justify-center rounded-full px-1 align-baseline',
                        'text-[0.7em] leading-none font-medium tabular-nums',
                        'bg-muted text-muted-foreground cursor-pointer',
                        'hover:bg-primary hover:text-primary-foreground',
                        'data-popup-open:bg-primary data-popup-open:text-primary-foreground',
                        'focus-visible:ring-ring/50 outline-none focus-visible:ring-3',
                        'after:absolute after:-inset-1',
                    )}
                >
                    {number}
                </PopoverTrigger>
                <PopoverContent className="max-h-(--available-height) w-80 max-w-[calc(100vw-2rem)] gap-2 overflow-y-auto p-3 wrap-anywhere">
                    <SourceDetails
                        id={id}
                        onClose={() => setOpen(false)}
                        onPartMissing={(missing) => {
                            setOpen(false)
                            setPart(missing)
                            setPartOpen(true)
                        }}
                    />
                </PopoverContent>
            </Popover>
            {part ? (
                <PartLinkDialog
                    id={part.id}
                    label={part.label}
                    open={partOpen}
                    onOpenChange={setPartOpen}
                />
            ) : null}
        </>
    )
}

function SourceDetails({
    id,
    onClose,
    onPartMissing,
}: {
    id: string
    onClose: () => void
    onPartMissing: (part: Part) => void
}) {
    const ancestors = useQuery(recordAncestorsQuery(id))
    const openMachine = use(OpenMachineContext)

    if (ancestors.isPending) {
        return (
            <div className="grid gap-2" aria-busy="true">
                <Skeleton className="h-4 w-full rounded-md" />
                <Skeleton className="h-4 w-4/5 rounded-md" />
                <Skeleton className="h-3 w-1/2 rounded-md" />
            </div>
        )
    }
    if (ancestors.isError) {
        if (ancestors.error instanceof HttpError && ancestors.error.status === 404) {
            return <p className="text-muted-foreground">This source is no longer available.</p>
        }
        return (
            <div className="grid justify-items-start gap-2">
                <p className="text-muted-foreground">This source couldn't be loaded.</p>
                <Button variant="outline" size="xs" onClick={() => void ancestors.refetch()}>
                    Try again
                </Button>
            </div>
        )
    }

    const { record, machines, parts } = describeSource(ancestors.data)
    const type = record['@type']
    const partButton = (part: AncestorRecord) => (
        <PartButton
            key={part['@id']}
            id={part['@id']}
            edge={10}
            onShown={onClose}
            onMissing={() => onPartMissing({ id: part['@id'], label: nameOf(part) })}
        >
            {nameOf(part)}
        </PartButton>
    )
    const machineLink = (target: AncestorRecord) =>
        target['@id'] === openMachine?.machineId ? (
            nameOf(target)
        ) : (
            <Link
                to="/machines/$machineId"
                params={{ machineId: target['@id'] }}
                className="text-primary underline underline-offset-2"
                onClick={onClose}
            >
                {nameOf(target)}
            </Link>
        )

    if (type === 'KnowledgeItem') {
        return (
            <>
                <p className="whitespace-pre-wrap">{record.statement}</p>
                <Details
                    rows={[
                        ['Source', record.source],
                        ['Reference', record.reference],
                        [
                            machines.length === 1 ? 'Machine' : 'Machines',
                            machines.length > 0 && (
                                <span className="inline-flex flex-wrap gap-x-2">
                                    {machines.map(({ machine, isTarget }) => (
                                        <span key={machine['@id']}>
                                            {isTarget ? machineLink(machine) : nameOf(machine)}
                                        </span>
                                    ))}
                                </span>
                            ),
                        ],
                        [
                            parts.length === 1 ? 'Part' : 'Parts',
                            parts.length > 0 && (
                                <span className="inline-flex flex-wrap gap-x-2">
                                    {parts.map(partButton)}
                                </span>
                            ),
                        ],
                    ]}
                />
            </>
        )
    }
    return (
        <>
            <p className="font-medium">
                {type === 'Machine'
                    ? machineLink(record)
                    : type === 'AssemblyGroup' || type === 'AssemblyInstance'
                      ? partButton(record)
                      : nameOf(record)}
            </p>
            {record.description ? (
                <p className="text-muted-foreground line-clamp-4">{record.description}</p>
            ) : null}
            <Details
                rows={[
                    ['Identifier', record.identifier],
                    ['Machine', type !== 'Machine' && machines[0] && nameOf(machines[0].machine)],
                ]}
            />
        </>
    )
}

function Details({ rows }: { rows: [string, ReactNode][] }) {
    const shown = rows.filter(([, value]) => value)
    if (shown.length === 0) return null
    return (
        <dl className="text-muted-foreground grid gap-0.5 text-xs">
            {shown.map(([label, value]) => (
                <div key={label}>
                    <dt className="inline">{label}: </dt>
                    <dd className="inline">{value}</dd>
                </div>
            ))}
        </dl>
    )
}
