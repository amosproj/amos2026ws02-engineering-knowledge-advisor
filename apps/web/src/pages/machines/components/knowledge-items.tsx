import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Button, Skeleton } from '@components'

import { unusedTopics, type Topic } from '../models/knowledge-model'
import { knowledgeItemsQuery } from '../query/knowledge-api'
import { AddKnowledgeButton } from './add-knowledge-button'
import { KnowledgeFormDialog } from './knowledge-form-dialog'
import { KnowledgeItemCard } from './knowledge-item-card'

type KnowledgeItemsProps = {
    instanceId: string
    instanceName: string
}

export function KnowledgeItems({ instanceId, instanceName }: KnowledgeItemsProps) {
    const items = useQuery(knowledgeItemsQuery(instanceId))
    const [adding, setAdding] = useState(false)
    const [topic, setTopic] = useState<Topic>()

    const add = (from?: Topic) => {
        setTopic(from)
        setAdding(true)
    }

    return (
        <section className="mt-2 grid gap-2" aria-labelledby={`knowledge-${instanceId}`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 id={`knowledge-${instanceId}`} className="font-medium">
                    Knowledge
                </h3>
                <AddKnowledgeButton
                    topics={items.isSuccess ? unusedTopics(items.data) : []}
                    onAdd={add}
                />
            </div>
            {items.isPending ? (
                <div className="grid gap-2">
                    <Skeleton className="h-16" />
                    <Skeleton className="h-16" />
                </div>
            ) : items.isError ? (
                <div className="grid gap-2">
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
                <p className="text-muted-foreground rounded-lg border border-dashed p-4 text-center wrap-anywhere">
                    No knowledge about {instanceName} yet.
                </p>
            ) : (
                <ul className="grid gap-2">
                    {items.data.map((item) => (
                        <KnowledgeItemCard
                            key={item.record['@id']}
                            item={item}
                            instanceId={instanceId}
                        />
                    ))}
                </ul>
            )}
            <KnowledgeFormDialog
                instanceId={instanceId}
                topic={topic}
                open={adding}
                onOpenChange={setAdding}
            />
        </section>
    )
}
