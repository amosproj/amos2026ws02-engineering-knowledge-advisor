import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'

import { Button, ConfirmationPopup, ScrollArea, Skeleton } from '@components'

import { unusedTopics } from '../models/knowledge-model'
import { knowledgeItemsQuery, type KnowledgeItemView } from '../query/knowledge-api'
import { KnowledgeForm } from './knowledge-form'
import { KnowledgeItemCard } from './knowledge-item-card'

type KnowledgeMenuProps = {
    instanceId: string
    instanceName: string
}

export function KnowledgeMenu({ instanceId, instanceName }: KnowledgeMenuProps) {
    const items = useQuery(knowledgeItemsQuery(instanceId))
    const [editing, setEditing] = useState<KnowledgeItemView>()
    const [formKey, setFormKey] = useState(0)
    const [unsaved, setUnsaved] = useState(false)
    const [pendingEdit, setPendingEdit] = useState<KnowledgeItemView>()
    const [expandedId, setExpandedId] = useState<string>()

    const editingId = editing?.record['@id']
    if (
        editingId !== undefined &&
        items.isSuccess &&
        !items.data.some((item) => item.record['@id'] === editingId)
    ) {
        setEditing(undefined)
        setFormKey((key) => key + 1)
    }

    const resetForm = (item?: KnowledgeItemView) => {
        setEditing(item)
        setUnsaved(false)
        setFormKey((key) => key + 1)
    }

    const edit = (item: KnowledgeItemView) => {
        if (unsaved) {
            setPendingEdit(item)
            return
        }
        resetForm(item)
    }

    return (
        <>
            <ScrollArea className="max-h-fit min-h-0 flex-1 basis-0 border-b">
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
            <ScrollArea className="max-h-fit min-h-0 flex-1 basis-0">
                <div className="px-3 pt-3">
                    <KnowledgeForm
                        key={formKey}
                        instanceId={instanceId}
                        item={editing}
                        topics={items.isSuccess ? unusedTopics(items.data) : []}
                        onSaved={() => resetForm()}
                        onCancel={() => resetForm()}
                        onUnsavedChange={setUnsaved}
                    />
                </div>
            </ScrollArea>
            <ConfirmationPopup
                open={pendingEdit !== undefined}
                onOpenChange={(open) => {
                    if (!open) setPendingEdit(undefined)
                }}
                title="Discard your changes?"
                description="What you entered is not saved yet."
                confirmLabel="Discard changes"
                cancelLabel="Keep editing"
                onConfirm={() => {
                    resetForm(pendingEdit)
                    setPendingEdit(undefined)
                }}
            />
        </>
    )
}
