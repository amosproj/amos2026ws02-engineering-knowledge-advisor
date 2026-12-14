import { useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { useQuery } from '@tanstack/react-query'

import { Button, ScrollArea, Skeleton } from '@components'

import { useHasKnowledgeDraft } from '../hooks/use-knowledge-drafts'
import { clearKnowledgeDraft, readKnowledgeDraft } from '../models/knowledge-draft-model'
import { unusedTopics } from '../models/knowledge-model'
import { knowledgeItemsQuery, type KnowledgeItemView } from '../query/knowledge-api'
import { DiscardAlert } from './discard-alert'
import { KnowledgeForm } from './knowledge-form'
import { KnowledgeItemCard } from './knowledge-item-card'

type KnowledgeMenuProps = {
    instanceId: string
    instanceName: string
    machineId: string
    closing: boolean
    closingDescription?: string
    onCloseConfirm: () => void
    onCloseCancel: () => void
}

export function KnowledgeMenu({
    instanceId,
    instanceName,
    machineId,
    closing,
    closingDescription,
    onCloseConfirm,
    onCloseCancel,
}: KnowledgeMenuProps) {
    const items = useQuery(knowledgeItemsQuery(instanceId))
    const hasDraft = useHasKnowledgeDraft(instanceId)
    const [editingId, setEditingId] = useState(() => readKnowledgeDraft(instanceId)?.itemId)
    const [formKey, setFormKey] = useState(0)
    const [pendingEdit, setPendingEdit] = useState<KnowledgeItemView>()
    const [expandedId, setExpandedId] = useState<string>()
    const formAreaRef = useRef<HTMLDivElement>(null)

    const editing = items.data?.find((item) => item.record['@id'] === editingId)
    if (editingId !== undefined && items.isSuccess && !items.isFetching && !editing) {
        setEditingId(undefined)
        setFormKey((key) => key + 1)
    }

    const resetForm = (item?: KnowledgeItemView) => {
        setEditingId(item?.record['@id'])
        setFormKey((key) => key + 1)
    }

    const edit = (item: KnowledgeItemView) => {
        if (hasDraft) {
            setPendingEdit(item)
            return
        }
        resetForm(item)
    }

    const discard = () => {
        clearKnowledgeDraft(instanceId)
        setPendingEdit(undefined)
        if (closing) {
            onCloseConfirm()
            return
        }
        resetForm(pendingEdit)
    }

    const keep = () => {
        flushSync(() => {
            setPendingEdit(undefined)
            if (closing) onCloseCancel()
        })
        formAreaRef.current
            ?.querySelector<HTMLElement>('form:not([hidden]) :is(textarea, input)')
            ?.focus()
    }

    const alertOpen = closing || pendingEdit !== undefined

    return (
        <>
            <ScrollArea inert={alertOpen} className="max-h-fit min-h-0 flex-1 basis-0 border-b">
                <section
                    aria-label={`Knowledge about ${instanceName}`}
                    className="grid grid-cols-[minmax(0,1fr)] gap-2 p-3"
                >
                    {items.isPending ? (
                        <>
                            <Skeleton className="h-16" />
                            <Skeleton className="h-16" />
                        </>
                    ) : items.isError ? (
                        <div className="grid gap-2 text-sm">
                            <p className="text-destructive">The knowledge could not be loaded.</p>
                            <Button
                                variant="outline"
                                size="sm"
                                className="justify-self-start"
                                onClick={() => void items.refetch()}
                            >
                                Try again
                            </Button>
                        </div>
                    ) : items.data.length === 0 ? (
                        <p className="text-muted-foreground rounded-lg border border-dashed p-4 text-center text-sm wrap-anywhere">
                            No knowledge about {instanceName} yet.
                        </p>
                    ) : (
                        <ul className="grid grid-cols-[minmax(0,1fr)] gap-2 text-sm">
                            {items.data.map((item) => (
                                <KnowledgeItemCard
                                    key={item.record['@id']}
                                    item={item}
                                    instanceId={instanceId}
                                    editing={item.record['@id'] === editingId}
                                    expanded={item.record['@id'] === expandedId}
                                    onToggle={() =>
                                        setExpandedId((current) =>
                                            current === item.record['@id']
                                                ? undefined
                                                : item.record['@id'],
                                        )
                                    }
                                    onEdit={() => edit(item)}
                                />
                            ))}
                        </ul>
                    )}
                </section>
            </ScrollArea>
            <ScrollArea inert={alertOpen} className="max-h-fit min-h-0 flex-1 basis-0">
                <div ref={formAreaRef} className="px-3 pt-3">
                    {editingId !== undefined && !editing ? (
                        <Skeleton className="mb-3 h-40" />
                    ) : (
                        <KnowledgeForm
                            key={formKey}
                            instanceId={instanceId}
                            machineId={machineId}
                            item={editing}
                            topics={items.isSuccess ? unusedTopics(items.data) : []}
                            onDone={() => resetForm()}
                        />
                    )}
                </div>
            </ScrollArea>
            {alertOpen ? (
                <DiscardAlert
                    onDiscard={discard}
                    onKeep={keep}
                    description={closing ? closingDescription : undefined}
                />
            ) : null}
        </>
    )
}
