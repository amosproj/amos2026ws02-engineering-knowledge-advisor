import { useEffect, useId, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft01Icon, InformationCircleIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { cn } from 'cn'

import {
    Button,
    Chat,
    Popover,
    PopoverContent,
    PopoverTitle,
    PopoverTrigger,
    useChat,
} from '@components'

import { useHasKnowledgeDraft } from '../hooks/use-knowledge-drafts'
import type { AssemblyNode } from '../models/assembly-tree-model'
import { knowledgeItemsQuery } from '../query/knowledge-api'
import { DiscardAlert } from './discard-alert'
import { KnowledgeMenu } from './knowledge-menu'
import { PartProperties } from './part-properties'

type PartPanelProps = {
    node: AssemblyNode
    machineId: string
    machineName: string
    showName: boolean
    onKnowledgeChange?: (open: boolean) => void
    closing: boolean
    onCloseConfirm: () => void
    onCloseCancel: () => void
}

export function PartPanel({
    node,
    machineId,
    machineName,
    showName,
    onKnowledgeChange,
    closing,
    onCloseConfirm,
    onCloseCancel,
}: PartPanelProps) {
    const [knowledgeOpen, setKnowledgeOpen] = useState(false)
    const chat = useChat({
        machineId,
        machineName,
        partId: node.id,
        partName: node.name,
        path: node.path ?? node.name,
    })
    const knowledgeToggleRef = useRef<HTMLButtonElement>(null)
    const textareaRef = useRef<HTMLTextAreaElement>(null)
    const knowledge = useQuery(knowledgeItemsQuery(node.id, node.groupId))
    const knowledgeId = useId()
    const hasDraft = useHasKnowledgeDraft(node.id)

    if (closing && hasDraft && !knowledgeOpen) setKnowledgeOpen(true)
    const chatClosing = closing && !hasDraft
    const hasChatDraft = chat.conversation.draft.trim() !== ''

    useEffect(() => {
        if (!knowledgeOpen || !onKnowledgeChange) return
        onKnowledgeChange(true)
        return () => onKnowledgeChange(false)
    }, [knowledgeOpen, onKnowledgeChange])

    const closeKnowledge = () => {
        if (closing) onCloseCancel()
        setKnowledgeOpen(false)
        knowledgeToggleRef.current?.focus()
    }

    return (
        <div
            className="flex min-h-0 flex-1 flex-col"
            onKeyDown={(event) => {
                if (!knowledgeOpen || event.key !== 'Escape' || event.defaultPrevented) return
                if (!event.currentTarget.contains(event.target as Node)) return
                event.preventDefault()
                closeKnowledge()
            }}
        >
            <div className="flex h-11 shrink-0 items-center gap-1 border-b px-2">
                {showName ? (
                    <h2
                        title={node.path}
                        className="min-w-0 flex-1 truncate px-1 text-sm font-medium"
                    >
                        {node.name}
                    </h2>
                ) : (
                    <div className="flex-1" />
                )}
                <Popover>
                    <PopoverTrigger
                        render={
                            <Button
                                variant="secondary"
                                size="icon-sm"
                                aria-label="Properties"
                                title="Properties"
                            />
                        }
                    >
                        <HugeiconsIcon icon={InformationCircleIcon} strokeWidth={2} />
                    </PopoverTrigger>
                    <PopoverContent
                        align="end"
                        className="max-h-[min(var(--available-height),32rem)] w-96 max-w-[calc(100vw-2rem)] overflow-y-auto"
                    >
                        <PopoverTitle className="wrap-anywhere">{node.name}</PopoverTitle>
                        <PartProperties node={node} machineName={machineName} />
                    </PopoverContent>
                </Popover>
                <Button
                    ref={knowledgeToggleRef}
                    variant="secondary"
                    size="sm"
                    aria-expanded={knowledgeOpen}
                    aria-controls={knowledgeId}
                    onClick={() => (knowledgeOpen ? closeKnowledge() : setKnowledgeOpen(true))}
                >
                    Knowledge
                    {knowledge.isSuccess ? (
                        <span className="text-muted-foreground tabular-nums">
                            {knowledge.data.length}
                        </span>
                    ) : null}
                    {hasDraft && !knowledgeOpen ? (
                        <span className="bg-foreground size-2 rounded-full">
                            <span className="sr-only">, unsaved changes</span>
                        </span>
                    ) : null}
                    <HugeiconsIcon
                        icon={ArrowLeft01Icon}
                        strokeWidth={2}
                        data-icon="inline-end"
                        className={cn('transition-transform', knowledgeOpen && 'rotate-180')}
                    />
                </Button>
            </div>
            <div className="@container-size relative flex min-h-0 flex-1 flex-col overflow-hidden">
                <div className="flex min-h-0 flex-1 flex-col" inert={knowledgeOpen || chatClosing}>
                    <Chat
                        chat={chat}
                        textareaRef={textareaRef}
                        label={`Chat about ${node.name}`}
                        emptyState={`Ask anything about ${node.name} or tell what you know about it.`}
                    />
                </div>
                <div
                    aria-hidden
                    className={cn(
                        'absolute inset-0 bg-black/20 transition-opacity duration-200',
                        knowledgeOpen ? 'opacity-100' : 'pointer-events-none opacity-0',
                    )}
                    onClick={closeKnowledge}
                />
                <section
                    id={knowledgeId}
                    aria-label="Knowledge"
                    inert={!knowledgeOpen || chatClosing}
                    className={cn(
                        'bg-card dark:bg-sidebar absolute inset-y-0 right-0 left-0 flex flex-col border-l shadow-xl transition-[translate] duration-200 ease-out motion-reduce:transition-none @min-[260px]:left-8',
                        !knowledgeOpen && 'translate-x-[calc(100%+2rem)]',
                    )}
                >
                    <KnowledgeMenu
                        instanceId={node.id}
                        groupId={node.groupId}
                        open={knowledgeOpen}
                        instanceName={node.name}
                        machineId={machineId}
                        closing={closing && hasDraft}
                        closingDescription={
                            hasChatDraft
                                ? 'Both your unsaved knowledge and your unsent chat message will be discarded.'
                                : undefined
                        }
                        onCloseConfirm={onCloseConfirm}
                        onCloseCancel={onCloseCancel}
                    />
                </section>
                {chatClosing ? (
                    <DiscardAlert
                        description="Your unsent chat message will be discarded."
                        onDiscard={onCloseConfirm}
                        onKeep={() => {
                            flushSync(onCloseCancel)
                            textareaRef.current?.focus()
                        }}
                    />
                ) : null}
            </div>
        </div>
    )
}
