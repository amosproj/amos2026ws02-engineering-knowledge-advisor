import { useCallback, useId, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { ArrowDown01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

import {
    Badge,
    Button,
    Card,
    Collapsible,
    CollapsibleContent,
    ConfirmationPopup,
    toast,
} from '@components'
import { cn } from 'cn'

import { knowledgeScope, scopeLabels } from '../models/knowledge-model'
import { errorMessage } from '../models/machine-errors'
import {
    deleteKnowledgeItem,
    knowledgeItemsQueryKey,
    type Bucket,
    type KnowledgeItemView,
} from '../query/knowledge-api'
import { ActionsMenu } from './actions-menu'
import { LastEditedBy } from './last-edited-by'

type KnowledgeItemCardProps = {
    item: KnowledgeItemView
    buckets?: Bucket[]
    editing: boolean
    expanded: boolean
    onToggle: () => void
    onEdit: () => void
}

export function KnowledgeItemCard({
    item,
    buckets,
    editing,
    expanded,
    onToggle,
    onEdit,
}: KnowledgeItemCardProps) {
    const { record } = item
    const [deleting, setDeleting] = useState(false)
    const [clamped, setClamped] = useState(false)
    const contentId = useId()
    const scope = knowledgeScope(item)
    const hasDetails = !!(record.source || record.reference)
    const extraBuckets = record.buckets.slice(3)
    const expandable = clamped || expanded || hasDetails || extraBuckets.length > 0
    const bucketBadge = (id: string) => (
        <Badge
            variant="secondary"
            className="mb-1 h-auto max-w-full wrap-anywhere whitespace-normal"
            key={id}
        >
            {buckets?.find((bucket) => bucket.id === id)?.displayName ?? id}
        </Badge>
    )

    const contentRef = useCallback((content: HTMLDivElement | null) => {
        const inner = content?.firstElementChild
        if (!content || !(inner instanceof HTMLElement)) return
        const observer = new ResizeObserver(() => {
            content.style.setProperty('--content-height', `${inner.offsetHeight}px`)
            setClamped(
                inner.offsetHeight > 2 * parseFloat(getComputedStyle(content).lineHeight) + 1,
            )
        })
        observer.observe(inner)
        return () => observer.disconnect()
    }, [])

    const remove = useMutation({
        mutationFn: () =>
            deleteKnowledgeItem({
                params: { id: record['@id'] },
                headers: { 'If-Match': `"${item.version}"` },
            }),
        meta: { invalidates: [knowledgeItemsQueryKey], invalidateOnError: true },
        onSuccess: () => toast.add({ type: 'success', title: 'Knowledge deleted' }),
        onError: (error) =>
            toast.add({ type: 'error', title: 'Delete failed', description: errorMessage(error) }),
    })

    return (
        <li aria-current={editing || undefined}>
            <Card
                size="sm"
                className={cn(
                    'grid min-w-0 grid-cols-[minmax(0,1fr)] gap-1 p-3 pt-2',
                    'shadow-none',
                    editing && 'ring-primary/30 ring-3',
                )}
            >
                <div className="flex min-h-7 items-center justify-between gap-1">
                    <Badge variant="outline" className="h-auto shrink whitespace-normal">
                        {scopeLabels[scope]}
                    </Badge>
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
                <Collapsible open={expanded} id={contentId} className="min-w-0">
                    <div
                        ref={contentRef}
                        className={cn(
                            'overflow-hidden transition-[height] duration-200 ease-in-out motion-reduce:transition-none',
                            expanded
                                ? 'h-(--content-height)'
                                : 'h-[min(2lh,var(--content-height,2lh))]',
                            !expanded && clamped && 'mask-b-from-40%',
                        )}
                    >
                        <p className="wrap-anywhere whitespace-pre-wrap">
                            {record.statement || (
                                <em className="text-muted-foreground">No statement</em>
                            )}
                        </p>
                    </div>
                    {(record.buckets.length > 0 || expandable) && (
                        <div className="@container flex items-start gap-1 pt-2">
                            <div className="flex min-w-0 flex-wrap gap-x-1">
                                {record.buckets.slice(0, 3).map(bucketBadge)}
                                {extraBuckets.length > 0 && (
                                    <span
                                        aria-hidden={expanded}
                                        className={cn(
                                            'flex overflow-hidden transition-[height,opacity] duration-200 ease-in-out motion-reduce:transition-none',
                                            expanded ? 'h-0 opacity-0' : 'h-6',
                                        )}
                                    >
                                        <Badge variant="secondary">+{extraBuckets.length}</Badge>
                                    </span>
                                )}
                            </div>
                            {expandable && (
                                <Button
                                    variant="ghost"
                                    size="xs"
                                    className="text-muted-foreground -mr-1.5 ml-auto"
                                    aria-expanded={expanded}
                                    aria-controls={contentId}
                                    onClick={onToggle}
                                >
                                    <span
                                        className={
                                            record.buckets.length
                                                ? '@max-[220px]:sr-only'
                                                : undefined
                                        }
                                    >
                                        {expanded ? 'Show less' : 'Show more'}
                                    </span>
                                    <HugeiconsIcon
                                        icon={ArrowDown01Icon}
                                        strokeWidth={2}
                                        data-icon="inline-end"
                                        className={cn(
                                            'transition-transform duration-200 ease-in-out motion-reduce:transition-none',
                                            expanded && 'rotate-180',
                                        )}
                                    />
                                </Button>
                            )}
                        </div>
                    )}
                    <CollapsibleContent className="h-(--collapsible-panel-height) overflow-hidden transition-[height] duration-200 ease-in-out data-ending-style:h-0 data-starting-style:h-0 motion-reduce:transition-none">
                        {extraBuckets.length > 0 && (
                            <div className="flex flex-wrap gap-x-1">
                                {extraBuckets.map(bucketBadge)}
                            </div>
                        )}
                        {hasDetails && (
                            <dl className="mt-2 grid gap-2.5 border-t pt-3">
                                {record.source && <Detail label="Source">{record.source}</Detail>}
                                {record.reference && (
                                    <Detail label="Reference">{record.reference}</Detail>
                                )}
                            </dl>
                        )}
                    </CollapsibleContent>
                </Collapsible>
                {record.editorName && (
                    <LastEditedBy name={record.editorName} email={record.editorEmail} />
                )}
            </Card>
            <ConfirmationPopup
                open={deleting}
                onOpenChange={setDeleting}
                title={scope === 'instance' ? 'Delete this knowledge?' : 'Delete shared knowledge?'}
                description={
                    scope === 'group'
                        ? 'This permanently deletes the knowledge for all instances of this assembly group.'
                        : scope === 'multiple'
                          ? 'This permanently deletes the knowledge for all linked targets.'
                          : 'It is permanently deleted.'
                }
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
