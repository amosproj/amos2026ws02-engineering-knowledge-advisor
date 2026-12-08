import type { UseQueryResult } from '@tanstack/react-query'

import { Button, Skeleton, Spinner } from '@components'

import type { AssemblyIndex, AssemblyNode } from '../models/assembly-tree-model'
import type { MachineView as MachineData } from '../query/machine-api'
import { AssemblyTree, type AssemblyTreeHandle, type TreeAction } from './assembly-tree'
import type { ImportItem } from './cad-file-import-context'

type TreeAreaProps = {
    ref: React.Ref<AssemblyTreeHandle>
    machine: MachineData
    tree: UseQueryResult<AssemblyIndex | null>
    importItem: ImportItem | undefined
    selectedId: string | undefined
    hidden: ReadonlySet<string>
    isolatedId: string | undefined
    visible: boolean
    onSelect: (node: AssemblyNode) => void
    onOpen: (node: AssemblyNode) => void
    onAction: (node: AssemblyNode, action: TreeAction) => void
}

export function AssemblyTreeArea({ machine, tree, importItem, ...treeProps }: TreeAreaProps) {
    switch (machine.status) {
        case 'empty':
            return <Message title="No CAD file">Import a STEP file from the machine list.</Message>
        case 'uploading':
            return importItem ? (
                <Message title="Uploading the CAD file" busy />
            ) : (
                <Message title="Upload interrupted">
                    Import the STEP file again from the machine list.
                </Message>
            )
        case 'processing':
            return <Message title="Importing the assembly tree" busy />
        case 'queued':
            return (
                <Message title="Queued for CAD processing">
                    {machine.queuePosition
                        ? `Waiting in the CAD queue (position ${machine.queuePosition}).`
                        : 'Waiting in the CAD queue.'}
                </Message>
            )
        case 'failed':
            return (
                <Message title="Import failed">
                    See the machine list for the reason and retry.
                </Message>
            )
    }

    if (tree.isPending) {
        return (
            <div className="grid gap-2 p-1">
                {Array.from({ length: 6 }, (_, index) => (
                    <Skeleton key={index} className="h-5" style={{ width: `${90 - index * 8}%` }} />
                ))}
            </div>
        )
    }
    if (tree.isError) {
        return (
            <Message title="The assembly tree could not be loaded">
                <Button
                    variant="outline"
                    size="sm"
                    className="mt-2"
                    onClick={() => void tree.refetch()}
                >
                    Try again
                </Button>
            </Message>
        )
    }
    if (!tree.data) {
        return <Message title="No assembly tree">The CAD file contains no assembly.</Message>
    }
    return <AssemblyTree tree={tree.data} {...treeProps} />
}

function Message({
    title,
    busy,
    children,
}: {
    title: string
    busy?: boolean
    children?: React.ReactNode
}) {
    return (
        <div className="flex flex-col items-center gap-1 px-4 py-10 text-center text-sm">
            {busy ? <Spinner className="mb-2" /> : null}
            <p className="font-medium">{title}</p>
            {children ? <div className="text-muted-foreground">{children}</div> : null}
        </div>
    )
}
