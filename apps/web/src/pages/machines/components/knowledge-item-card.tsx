import { useCallback, useId, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { ArrowDown01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

import { Button, ConfirmationPopup, toast } from '@components'
import { cn } from 'cn'

import { FIELD_LABELS, knowledgeDetails } from '../models/knowledge-model'
import { errorMessage } from '../models/machine-errors'
import {
    deleteKnowledgeItem,
    knowledgeItemsQueryKey,
    type KnowledgeItemView,
} from '../query/knowledge-api'
import { ActionsMenu } from './actions-menu'
import { LastEditedBy } from './last-edited-by'

type KnowledgeItemCardProps = {
    item: KnowledgeItemView
    instanceId: string
    editing: boolean
    expanded: boolean
    onToggle: () => void
    onEdit: () => void
}

export function KnowledgeItemCard({
    item,
    instanceId,
    editing,
    expanded,
    onToggle,
    onEdit,
}: KnowledgeItemCardProps) {
    const { record } = item
    const [deleting, setDeleting] = useState(false)
    const [clamped, setClamped] = useState(false)
    const contentId = useId()
    const details = knowledgeDetails(item)

    const contentRef = useCallback((content: HTMLDivElement | null) => {
        const inner = content?.firstElementChild
        if (!content || !(inner instanceof HTMLElement)) return
        const observer = new ResizeObserver(() => {
            content.style.setProperty('--content-height', `${inner.offsetHeight}px`)
            setClamped(inner.offsetHeight > content.clientHeight + 1)
        })
        observer.observe(content)
        observer.observe(inner)
        return () => observer.disconnect()
    }, [])

    const remove = useMutation({
        mutationFn: () => deleteKnowledgeItem({ params: { id: record['@id'] } }),
        meta: { invalidates: [knowledgeItemsQueryKey(instanceId)], invalidateOnError: true },
        onSuccess: () => toast.add({ type: 'success', title: 'Knowledge deleted' }),
        onError: (error) =>
            toast.add({ type: 'error', title: 'Delete failed', description: errorMessage(error) }),
    })

    return (
        <li
            aria-current={editing || undefined}
            className={cn(
                'bg-background dark:bg-card grid min-w-0 grid-cols-[minmax(0,1fr)] gap-1 rounded-xl border p-3 pt-2 transition-shadow',
                editing && 'border-primary ring-primary/30 ring-3',
                expanded && 'shadow-sm',
            )}
        >
            <div className="flex h-7 items-center gap-2">
                {record.itemType ? (
                    <span className="bg-muted text-muted-foreground shrink-0 rounded-md px-1.5 py-0.5 text-xs font-medium">
                        {record.itemType}
                    </span>
                ) : null}
                <p className="min-w-0 flex-1 truncate font-medium" title={record.properties.name}>
                    {record.properties.name}
                </p>
                <ActionsMenu
                    label="Actions of this knowledge"
                    size="icon-sm"
                    actions={[
                        { label: 'Edit', onSelect: onEdit },
                        {
                            label: 'Delete',
                            onSelect: () => setDeleting(true),
                            destructive: true,
                            disabled: remove.isPending,
                        },
                    ]}
                />
            </div>
            <div
                id={contentId}
                ref={contentRef}
                className={cn(
                    'overflow-hidden transition-[height] duration-200 ease-out motion-reduce:transition-none',
                    expanded ? 'h-(--content-height)' : 'h-[2lh]',
                    !expanded && clamped && 'mask-b-from-40%',
                )}
            >
                <div>
                    <p className="wrap-anywhere whitespace-pre-wrap">
                        {record.properties.statement}
                    </p>
                    {details.length > 0 || record.reference ? (
                        <dl inert={!expanded} className="mt-3 grid gap-2.5 border-t pt-3">
                            {details.map((detail) => (
                                <Detail key={detail.key} label={detail.label}>
                                    {detail.value}
                                </Detail>
                            ))}
                            {record.reference ? (
                                <Detail label={FIELD_LABELS.reference}>{record.reference}</Detail>
                            ) : null}
                        </dl>
                    ) : null}
                </div>
            </div>
            <div className="text-muted-foreground flex h-6 items-center justify-between gap-2 text-xs">
                <div className="flex min-w-0 items-center gap-1.5">
                    {record.properties.confidence ? (
                        <span className="shrink-0">{record.properties.confidence}</span>
                    ) : null}
                    {record.properties.confidence && record.editorName ? (
                        <span aria-hidden>·</span>
                    ) : null}
                    {record.editorName ? (
                        <LastEditedBy name={record.editorName} email={record.editorEmail} />
                    ) : null}
                </div>
                {clamped || expanded ? (
                    <Button
                        variant="ghost"
                        size="xs"
                        className="-mr-1.5"
                        aria-expanded={expanded}
                        aria-controls={contentId}
                        onClick={onToggle}
                    >
                        {expanded ? 'Show less' : 'Show more'}
                        <HugeiconsIcon
                            icon={ArrowDown01Icon}
                            strokeWidth={2}
                            data-icon="inline-end"
                            className={cn('transition-transform', expanded && 'rotate-180')}
                        />
                    </Button>
                ) : null}
            </div>
            <ConfirmationPopup
                open={deleting}
                onOpenChange={setDeleting}
                title="Delete this knowledge?"
                description="It is permanently deleted."
                confirmLabel="Delete knowledge"
                cancelLabel="Keep knowledge"
                onConfirm={() => remove.mutate()}
            />
        </li>
    )
}

function Detail({ label, children }: { label: string; children: React.ReactNode }) {
    return (
        <div className="grid gap-0.5">
            <dt className="text-muted-foreground text-xs font-medium">{label}</dt>
            <dd className="min-w-0 wrap-anywhere whitespace-pre-wrap">{children}</dd>
        </div>
    )
}
