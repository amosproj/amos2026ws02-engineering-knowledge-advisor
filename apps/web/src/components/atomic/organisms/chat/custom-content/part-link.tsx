import { createContext, isValidElement, use, useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { CubeIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

import { machineQuery, partLocationQuery } from '@pages/machines/query/machine-api'
import { HttpError } from '@queries/query-errors'

import { Button } from '../../../atoms/button'
import {
    Dialog,
    DialogClose,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from '../../../molecules/dialog'
import { MachineCardSkeleton, MachineOverview } from './machine-card'

const MAX_LABEL_LENGTH = 10
const LABEL_EDGE = 4

export type OpenMachine = {
    machineId: string
    showPart: (id: string) => boolean
}

export const OpenMachineContext = createContext<OpenMachine | undefined>(undefined)

function textOf(node: ReactNode): string {
    if (Array.isArray(node)) return node.map(textOf).join('')
    if (isValidElement<{ children?: ReactNode }>(node)) return textOf(node.props.children)
    return typeof node === 'string' || typeof node === 'number' ? String(node) : ''
}

function shorten(label: string) {
    const characters = [...label]
    if (characters.length <= MAX_LABEL_LENGTH) return label
    return `${characters.slice(0, LABEL_EDGE).join('')}…${characters.slice(-LABEL_EDGE).join('')}`
}

export function PartLink({ id, children }: { id: string; children: ReactNode }) {
    const openMachine = use(OpenMachineContext)
    const [open, setOpen] = useState(false)
    const label = textOf(children)
    const shortLabel = shorten(label)
    const activate = () => {
        if (!openMachine?.showPart(id)) setOpen(true)
    }

    return (
        <Dialog open={open} onOpenChange={setOpen}>
            <span
                role="button"
                tabIndex={0}
                className="text-primary focus-visible:ring-ring/50 cursor-pointer rounded-sm whitespace-nowrap underline underline-offset-2 outline-none focus-visible:ring-3"
                title={label}
                aria-label={label}
                onClick={activate}
                onKeyDown={(event) => {
                    if (event.key !== 'Enter' && event.key !== ' ') return
                    event.preventDefault()
                    activate()
                }}
            >
                <HugeiconsIcon
                    icon={CubeIcon}
                    strokeWidth={2}
                    aria-hidden
                    className="mr-0.5 inline size-[1em] align-[-0.125em]"
                />
                {shortLabel === label ? children : shortLabel}
            </span>
            <DialogContent>
                <PartDialog id={id} label={children} openMachine={openMachine} />
            </DialogContent>
        </Dialog>
    )
}

const isGone = (error: Error | null) => error instanceof HttpError && error.status === 404

function PartDialog({
    id,
    label,
    openMachine,
}: {
    id: string
    label: ReactNode
    openMachine: OpenMachine | undefined
}) {
    const partLocation = useQuery(partLocationQuery(id))
    const machineId = partLocation.data?.machineId
    const machine = useQuery({ ...machineQuery(machineId ?? ''), enabled: !!machineId })
    const navigate = useNavigate()
    const isCurrent = machineId !== undefined && machineId === openMachine?.machineId
    const gone = isGone(partLocation.error) || partLocation.data === null || isGone(machine.error)
    const failed = !gone && (partLocation.isError || machine.isError)

    return (
        <>
            <DialogHeader>
                <DialogTitle>
                    {isCurrent
                        ? 'Open part?'
                        : openMachine
                          ? 'Open another machine?'
                          : 'Open machine?'}
                </DialogTitle>
                <DialogDescription>
                    {gone ? (
                        'This part is no longer available.'
                    ) : failed ? (
                        "This part couldn't be loaded."
                    ) : (
                        <>
                            <span className="text-foreground font-medium">{label}</span> is in this
                            machine:
                        </>
                    )}
                </DialogDescription>
            </DialogHeader>
            {gone || failed ? null : machine.data ? (
                <MachineOverview machine={machine.data} />
            ) : (
                <MachineCardSkeleton />
            )}
            {gone ? (
                <DialogFooter showCloseButton />
            ) : (
                <DialogFooter>
                    <DialogClose render={<Button variant="outline" />}>Cancel</DialogClose>
                    {failed ? (
                        <Button
                            onClick={() =>
                                void (partLocation.isError
                                    ? partLocation.refetch()
                                    : machine.refetch())
                            }
                        >
                            Try again
                        </Button>
                    ) : (
                        <DialogClose
                            render={<Button disabled={!machine.data} />}
                            onClick={() => {
                                if (!machineId || (isCurrent && openMachine?.showPart(id))) return
                                void navigate({
                                    to: '/machines/$machineId',
                                    params: { machineId },
                                    search: { part: partLocation.data?.partId },
                                })
                            }}
                        >
                            {isCurrent ? 'Open part' : 'Open machine'}
                        </DialogClose>
                    )}
                </DialogFooter>
            )}
        </>
    )
}
