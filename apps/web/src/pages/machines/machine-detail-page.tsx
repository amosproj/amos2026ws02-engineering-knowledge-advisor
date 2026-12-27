import { useCallback, useEffect, useEffectEvent, useMemo, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useParams, useSearch } from '@tanstack/react-router'

import {
    Button,
    Empty,
    EmptyContent,
    EmptyDescription,
    EmptyHeader,
    EmptyTitle,
    Skeleton,
    useChatDraftPartIds,
    useChatStartedPartIds,
    useDiscardChatDraft,
    useIsMobile,
    useSettings,
} from '@components'
import { HttpError } from '@queries/query-errors'

import type { AssemblyTreeHandle, TreeAction } from './components/assembly-tree'
import { AssemblyTreeArea } from './components/assembly-tree-area'
import { useCadFileImport } from './components/cad-file-import-context'
import { MachineAssistant } from './components/machine-assistant'
import { MachineDesktopPanels } from './components/machine-desktop-panels'
import { MachineMobileDrawer, type MachineDrawer } from './components/machine-mobile-drawer'
import type { FrameRequest, ViewState } from './components/machine-viewer'
import { MachineViewerArea } from './components/machine-viewer-area'
import { PartPanel } from './components/part-panel'
import { PartTabs } from './components/part-tabs'
import { useKnowledgeDraftPartIds } from './hooks/use-knowledge-drafts'
import { useMachineDesktopLayout } from './hooks/use-machine-desktop-layout'
import {
    indexAssembly,
    isWithin,
    occurrencesOf,
    showNode,
    toAssemblyNode,
    type AssemblyNode,
} from './models/assembly-tree-model'
import { knowledgeDraftPartIds } from './models/knowledge-draft-model'
import { createInsetStore } from './utils/inset-store'
import {
    activatePartTab,
    closePartTab,
    initialPartTabs,
    keepPartTabs,
    openPartTab,
    pinPartTab,
} from './models/part-tabs-model'
import { assemblyTreeQuery, machineQuery, type RecordTree } from './query/machine-api'

const toTree = (data: RecordTree | null) => (data ? indexAssembly(toAssemblyNode(data)) : null)

export function MachineDetailPage() {
    const { machineId } = useParams({ from: '/machines/$machineId' })
    return <MachineView key={machineId} machineId={machineId} />
}

function MachineView({ machineId }: { machineId: string }) {
    const machine = useQuery({
        ...machineQuery(machineId),
        refetchInterval: (query) => {
            const status = query.state.data?.status
            return ['uploading', 'queued', 'processing'].includes(status ?? '') ? 3_000 : false
        },
    })
    const tree = useQuery({
        ...assemblyTreeQuery(machineId),
        enabled: machine.data?.status === 'ready',
        select: toTree,
    })
    const { part } = useSearch({ from: '/machines/$machineId' })
    const navigate = useNavigate({ from: '/machines/$machineId' })
    const chatDraftIds = useChatDraftPartIds(machineId)
    const chatStartedIds = useChatStartedPartIds(machineId)
    const discardChatDraft = useDiscardChatDraft()
    const [partTabs, setPartTabs] = useState(() =>
        initialPartTabs(part, [...new Set([...knowledgeDraftPartIds(machineId), ...chatDraftIds])]),
    )
    const initialPart = useRef(part)
    const initialPartFramed = useRef(false)
    const draftIds = useKnowledgeDraftPartIds(machineId)
    const isDirty = (id: string) => draftIds.has(id) || chatDraftIds.has(id)
    const [closingId, setClosingId] = useState<string>()
    const [selectedId, setSelectedId] = useState(part)
    const [frameRequest, setFrameRequest] = useState<FrameRequest>()
    const [hidden, setHidden] = useState<ReadonlySet<string>>(() => new Set())
    const [isolatedId, setIsolatedId] = useState<string>()
    const treeRef = useRef<AssemblyTreeHandle>(null)
    const { settings } = useSettings()
    const isMobile = useIsMobile()
    const { items } = useCadFileImport()
    const importItem = items.find((item) => item.machineId === machineId)
    const { containerRef, panelBoundsStore, expandDetails, revealTree, panels } =
        useMachineDesktopLayout()
    const [drawer, setDrawer] = useState<MachineDrawer>(
        isMobile && part !== undefined ? 'details' : null,
    )
    const [mobileInsetStore] = useState(() =>
        createInsetStore({ left: 0, right: 0, top: 0, bottom: 0 }),
    )

    const [syncedPart, setSyncedPart] = useState(part)
    const urlPart = isMobile ? selectedId : partTabs.activeId

    if (part !== syncedPart) {
        setSyncedPart(part)
        if (part !== urlPart) {
            setPartTabs((current) =>
                part ? openPartTab(current, part, false) : activatePartTab(current, undefined),
            )
            setSelectedId(part)
        }
    }

    useEffect(() => {
        if (part !== urlPart) void navigate({ search: { part: urlPart }, replace: true })
    }, [part, urlPart, navigate])

    if (!isMobile && drawer !== null) setDrawer(null)

    const keepOpenIds = [...draftIds, ...chatStartedIds]
    if (partTabs.tabs.some((tab) => tab.preview && keepOpenIds.includes(tab.id))) {
        setPartTabs((current) => keepOpenIds.reduce((tabs, id) => pinPartTab(tabs, id), current))
    }
    if (closingId !== undefined && closingId !== partTabs.activeId) setClosingId(undefined)

    const index = tree.data ?? undefined
    const selected = selectedId ? index?.byId.get(selectedId) : undefined
    const isolated = isolatedId ? index?.byId.get(isolatedId) : undefined

    const frame = useCallback((node: AssemblyNode) => {
        const request: FrameRequest = {
            targets: occurrencesOf(node),
            onComplete: () =>
                setFrameRequest((current) => (current === request ? undefined : current)),
        }
        setFrameRequest(request)
    }, [])

    useEffect(() => {
        const target = selected
        if (
            !settings.focusOnSelect ||
            !initialPart.current ||
            initialPartFramed.current ||
            target?.id !== initialPart.current
        ) {
            return
        }

        initialPartFramed.current = true
        frame(target)
    }, [selected, settings.focusOnSelect, frame])

    const view = useMemo<ViewState>(() => {
        const occurrences = (id: string) => {
            const node = index?.byId.get(id)
            return node ? occurrencesOf(node) : []
        }
        return {
            selected: selected ? occurrencesOf(selected) : [],
            hidden: [...hidden].flatMap(occurrences),
            isolated: isolated ? occurrencesOf(isolated) : undefined,
        }
    }, [index, selected, hidden, isolated])

    const deselect = () => {
        setSelectedId(undefined)
        if (drawer === 'details') setDrawer(null)
    }

    const status = machine.data?.status
    const partsKnown =
        (tree.isSuccess && !tree.isFetching) || status === 'empty' || status === 'failed'
    if (partsKnown) {
        const exists = (id: string) => index?.byId.has(id) ?? false
        const kept = keepPartTabs(partTabs, exists)
        const replacement = kept.activeId !== partTabs.activeId ? kept.activeId : undefined
        if (kept !== partTabs) setPartTabs(kept)
        if (replacement !== undefined) setSelectedId(replacement)
        else if (selectedId !== undefined && !exists(selectedId)) setSelectedId(undefined)
    }

    const onEscape = useEffectEvent((event: KeyboardEvent) => {
        if (event.key !== 'Escape' || event.defaultPrevented || isMobile || !selected) return
        // Open dialogs and menus close on Escape themselves
        if (document.querySelector('[role="dialog"], [role="alertdialog"], [role="menu"]')) return
        deselect()
    })

    useEffect(() => {
        const handleKeyDown = (event: KeyboardEvent) => onEscape(event)
        window.addEventListener('keydown', handleKeyDown)
        return () => window.removeEventListener('keydown', handleKeyDown)
    }, [])

    if (machine.isPending) {
        return <Skeleton className="m-4 mt-0 min-h-96 flex-1 rounded-xl" />
    }
    if (machine.isError) {
        const notFound = machine.error instanceof HttpError && machine.error.status === 404
        return (
            <Empty className="m-4 mt-0 border">
                <EmptyHeader>
                    <EmptyTitle>
                        {notFound ? 'Machine not found' : 'The machine could not be loaded'}
                    </EmptyTitle>
                    <EmptyDescription>
                        {notFound
                            ? 'It may have been deleted.'
                            : 'Check your connection and try again.'}
                    </EmptyDescription>
                </EmptyHeader>
                <EmptyContent>
                    {notFound ? (
                        <Button
                            variant="outline"
                            nativeButton={false}
                            render={<Link to="/machines" />}
                        >
                            Back to machines
                        </Button>
                    ) : (
                        <Button variant="outline" onClick={() => void machine.refetch()}>
                            Try again
                        </Button>
                    )}
                </EmptyContent>
            </Empty>
        )
    }

    const select = (node: AssemblyNode) => {
        if (isolated && index && !isWithin(index.parentIds, node.id, isolated.id)) {
            setIsolatedId(undefined)
        }
        setSelectedId(node.id)
    }
    const open = (node: AssemblyNode, pinned: boolean) => {
        select(node)
        setPartTabs((current) => openPartTab(current, node.id, pinned))
        if (isMobile) setDrawer('details')
        else expandDetails()
    }
    const selectInTree = (node: AssemblyNode) => {
        open(node, false)
        if (settings.focusOnSelect) frame(node)
    }
    const openInTree = (node: AssemblyNode) => {
        if (settings.focusOnSelect && node.id !== selectedId) frame(node)
        open(node, true)
    }
    const showPart = (id: string) => {
        const node = index?.byId.get(id)
        if (!node) return
        select(node)
        treeRef.current?.reveal(id)
        revealTree()
    }
    const activateTab = (id: string | undefined) => {
        setPartTabs((current) => activatePartTab(current, id))
        if (id !== undefined) showPart(id)
    }
    const closeTab = (id: string) => {
        if (isDirty(id)) {
            activateTab(id)
            setClosingId(id)
            return
        }
        removeTab(id)
    }
    const removeTab = (id: string) => {
        const next = closePartTab(partTabs, id)
        setPartTabs(next)
        if (next.activeId !== undefined && next.activeId !== partTabs.activeId) {
            showPart(next.activeId)
        } else if (selectedId === id) {
            setSelectedId(undefined)
        }
    }
    const runAction = (node: AssemblyNode, action: TreeAction) => {
        switch (action) {
            case 'hide':
                setHidden((previous) => new Set(previous).add(node.id))
                break
            case 'show':
                if (index) setHidden((previous) => showNode(index, previous, node.id))
                break
            case 'showAll':
                setHidden(new Set())
                break
            case 'isolate':
                setIsolatedId(node.id)
                frame(node)
                break
            case 'exitIsolation':
                setIsolatedId(undefined)
                break
            case 'zoom':
                frame(node)
                break
            case 'selectParent': {
                const parent = index?.byId.get(index.parentIds.get(node.id) ?? '')
                if (parent) selectInTree(parent)
                break
            }
        }
    }
    const pickInView = (occurrenceIds: string[]) => {
        const node = occurrenceIds
            .map((id) => index?.byOccurrence.get(id))
            .find((found) => found !== undefined)
        if (!node) return
        open(node, false)
        if (settings.focusOnSelect) frame(node)
        treeRef.current?.reveal(node.id)
        if (!isMobile) revealTree()
    }
    const shownDrawer = drawer === 'details' && !selected ? 'tree' : drawer
    const treeArea = (
        <AssemblyTreeArea
            ref={treeRef}
            machine={machine.data}
            tree={tree}
            importItem={importItem}
            selectedId={selected?.id}
            hidden={hidden}
            isolatedId={isolated?.id}
            visible={isMobile ? shownDrawer === 'tree' : !panels.treeCollapsed}
            onSelect={selectInTree}
            onOpen={openInTree}
            onAction={runAction}
        />
    )
    const details = (
        node: AssemblyNode,
        showName: boolean,
        onKnowledgeChange?: (open: boolean) => void,
    ) => (
        <PartPanel
            key={node.id}
            node={node}
            machineId={machineId}
            machineName={machine.data.record.name}
            showName={showName}
            onKnowledgeChange={onKnowledgeChange}
            closing={closingId === node.id}
            onCloseConfirm={() => {
                discardChatDraft(machineId, node.id)
                flushSync(() => {
                    setClosingId(undefined)
                    removeTab(node.id)
                })
                document.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]')?.focus()
            }}
            onCloseCancel={() => setClosingId(undefined)}
        />
    )
    const activePart = partTabs.activeId ? index?.byId.get(partTabs.activeId) : undefined
    const tabViews = partTabs.tabs.flatMap((tab) => {
        const node = index?.byId.get(tab.id)
        return node
            ? [
                  {
                      ...tab,
                      dirty: isDirty(tab.id),
                      name: node.name,
                      path: node.path ?? node.name,
                  },
              ]
            : []
    })

    return (
        <div ref={containerRef} className="relative flex-1 overflow-hidden">
            {isMobile ? (
                <>
                    <MachineViewerArea
                        mode="viewport"
                        machine={machine.data}
                        insetStore={mobileInsetStore}
                        view={view}
                        hasSelection={selectedId !== undefined}
                        selectionPending={selectedId !== undefined && tree.isPending}
                        frameRequest={frameRequest}
                        onPick={pickInView}
                        onMiss={deselect}
                        isolatedName={isolated?.name}
                        onExitIsolation={() => setIsolatedId(undefined)}
                    />
                    <MachineMobileDrawer
                        drawer={shownDrawer}
                        selected={selected}
                        tree={treeArea}
                        insetStore={mobileInsetStore}
                        details={(onChange) =>
                            selected ? details(selected, false, onChange) : null
                        }
                        onDrawerChange={setDrawer}
                    />
                </>
            ) : (
                <MachineDesktopPanels
                    panels={panels}
                    viewer={
                        <MachineViewerArea
                            mode="panel"
                            panelBoundsStore={panelBoundsStore}
                            machine={machine.data}
                            view={view}
                            hasSelection={selectedId !== undefined}
                            selectionPending={selectedId !== undefined && tree.isPending}
                            frameRequest={frameRequest}
                            onPick={pickInView}
                            onMiss={deselect}
                            isolatedName={isolated?.name}
                            onExitIsolation={() => setIsolatedId(undefined)}
                        />
                    }
                    tree={treeArea}
                    details={(collapseButton) => (
                        <PartTabs
                            tabs={tabViews}
                            activeId={partTabs.activeId}
                            action={collapseButton}
                            onActivate={activateTab}
                            onPin={(id) => setPartTabs((current) => pinPartTab(current, id))}
                            onClose={closeTab}
                        >
                            {partTabs.activeId === undefined ? (
                                <MachineAssistant />
                            ) : activePart ? (
                                details(activePart, true)
                            ) : (
                                <Skeleton className="m-3 h-24" />
                            )}
                        </PartTabs>
                    )}
                />
            )}
        </div>
    )
}
