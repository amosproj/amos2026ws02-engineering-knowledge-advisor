import { useState } from 'react'
import { Copy01Icon, Tick01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useQuery } from '@tanstack/react-query'

import { Button, Skeleton } from '@components'

import { formatDimensions, type AssemblyNode } from '../models/assembly-tree-model'
import { assemblyGroupQuery } from '../query/machine-api'

type PartPropertiesProps = {
    node: AssemblyNode
    path: string
    machineName: string
}

export function PartProperties({ node, path, machineName }: PartPropertiesProps) {
    const group = useQuery({ ...assemblyGroupQuery(node.groupId ?? ''), enabled: !!node.groupId })

    return (
        <div className="grid gap-1 text-sm">
            <dl className="grid">
                <Detail label="Instance">{node.name}</Detail>
                <Detail label="Path">
                    <div className="flex items-center gap-1">
                        <span className="min-w-0 flex-1 truncate" title={path}>
                            {path}
                        </span>
                        <CopyPathButton key={path} path={path} />
                    </div>
                </Detail>
                <Detail label="Machine">{machineName}</Detail>
            </dl>
            {!node.groupId ? (
                <p className="text-muted-foreground py-1.5">No assembly group assigned.</p>
            ) : group.isPending ? (
                <div className="grid gap-2 py-1.5">
                    <Skeleton className="h-5 w-3/4" />
                    <Skeleton className="h-5 w-1/2" />
                </div>
            ) : group.isError ? (
                <div className="grid gap-2 py-1.5">
                    <p className="text-destructive">The assembly group could not be loaded.</p>
                    <Button
                        variant="outline"
                        size="sm"
                        className="justify-self-start"
                        onClick={() => void group.refetch()}
                    >
                        Try again
                    </Button>
                </div>
            ) : (
                <dl className="grid border-t pt-1">
                    <Detail label="Assembly group">{group.data.name}</Detail>
                    {group.data.identifier ? (
                        <Detail label="Identifier">{group.data.identifier}</Detail>
                    ) : null}
                    {group.data.description ? (
                        <Detail label="Description">{group.data.description}</Detail>
                    ) : null}
                    <Detail label="Dimensions">{formatDimensions(group.data) ?? '—'}</Detail>
                </dl>
            )}
        </div>
    )
}

function CopyPathButton({ path }: { path: string }) {
    const [copied, setCopied] = useState(false)

    async function copyPath() {
        try {
            await navigator.clipboard.writeText(path)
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
                aria-label="Copy path"
                title={copied ? 'Path copied' : 'Copy path'}
                onClick={copyPath}
            >
                <HugeiconsIcon
                    icon={copied ? Tick01Icon : Copy01Icon}
                    strokeWidth={2}
                    aria-hidden="true"
                />
            </Button>
            <span className="sr-only" role="status">
                {copied ? 'Path copied' : ''}
            </span>
        </>
    )
}

function Detail({ label, children }: { label: string; children: React.ReactNode }) {
    return (
        <div className="grid grid-cols-[6.5rem_1fr] gap-x-3 py-1.5">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="min-w-0 wrap-anywhere whitespace-pre-wrap">{children}</dd>
        </div>
    )
}
