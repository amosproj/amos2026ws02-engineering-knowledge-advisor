import { useEffect, useEffectEvent, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useParams } from '@tanstack/react-router'

import {
    Button,
    Empty,
    EmptyContent,
    EmptyDescription,
    EmptyHeader,
    EmptyTitle,
    Skeleton,
    useIsMobile,
    useSettings,
} from '@components'
import { HttpError } from '@queries/query-errors'

import { AssemblyDetails } from './components/assembly-details'
import type { TreeAction } from './components/assembly-tree'
import { AssemblyTreeArea } from './components/assembly-tree-area'
import { useCadFileImport } from './components/cad-file-import-context'
import { MachineDesktopPanels } from './components/machine-desktop-panels'
import { MachineMobileDrawer, type MachineDrawer } from './components/machine-mobile-drawer'
import type { FrameRequest, ViewState } from './components/machine-viewer'
import { MachineViewerArea } from './components/machine-viewer-area'
import { NO_INSET, useMachineDesktopLayout } from './hooks/use-machine-desktop-layout'
import {
    indexAssembly,
    isWithin,
    occurrencesOf,
    showNode,
    toAssemblyNode,
    type AssemblyNode,
} from './models/assembly-tree-model'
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
            return status === 'uploading' || status === 'processing' ? 3_000 : false
        },
    })
    const tree = useQuery({
        ...assemblyTreeQuery(machineId),
        enabled: machine.data?.status === 'ready',
        select: toTree,
    })
    const [selected, setSelected] = useState<AssemblyNode>()
    const [frameRequest, setFrameRequest] = useState<FrameRequest>()
    // Instances hidden on their own; their descendants are hidden with them
    const [hidden, setHidden] = useState<ReadonlySet<string>>(() => new Set())
    const [isolatedId, setIsolatedId] = useState<string>()
    const [revealRequest, setRevealRequest] = useState(0)
    const { settings } = useSettings()
    const isMobile = useIsMobile()
    const { items } = useCadFileImport()
    const importItem = items.find((item) => item.machineId === machineId)
    const {
        containerRef,
        inset,
        showDetails: showDesktopDetails,
        closeDetails: closeDesktopDetails,
        revealTree,
        panels: {
            treePanelRef,
            viewerPanelRef,
            detailsPanelRef,
            initialLayout,
            treeCollapsed,
            setTreeCollapsed,
            visibleRef,
            collapseTree,
            expandTree,
            onLayoutChanged,
        },
    } = useMachineDesktopLayout(() => setSelected(undefined))
    const [drawer, setDrawer] = useState<MachineDrawer>(null)

    if (!isMobile && drawer !== null) setDrawer(null)

    const index = tree.data ?? undefined
    // A refetched tree may no longer hold the selected or isolated instance
    if (index && selected && !index.byId.has(selected.id)) setSelected(undefined)
    if (index && isolatedId && !index.byId.has(isolatedId)) setIsolatedId(undefined)

    const view = useMemo<ViewState>(() => {
        const occurrences = (id: string) => {
            const node = index?.byId.get(id)
            return node ? occurrencesOf(node) : []
        }
        return {
            selected: selected ? occurrences(selected.id) : [],
            hidden: [...hidden].flatMap(occurrences),
            isolated: isolatedId ? occurrences(isolatedId) : undefined,
        }
    }, [index, selected, hidden, isolatedId])

    const deselect = () => {
        setSelected(undefined)
        closeDesktopDetails()
        if (drawer === 'details') setDrawer(null)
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

    const showDetails = (node: AssemblyNode) => {
        setSelected(node)
        if (isMobile) setDrawer('details')
        else showDesktopDetails()
    }
    const frame = (node: AssemblyNode) =>
        setFrameRequest((request) => ({
            targets: occurrencesOf(node),
            sequence: (request?.sequence ?? 0) + 1,
        }))
    const select = (node: AssemblyNode) => {
        if (isolatedId && index && !isWithin(index.parentIds, node.id, isolatedId)) {
            setIsolatedId(undefined)
        }
        showDetails(node)
    }
    const selectInTree = (node: AssemblyNode) => {
        select(node)
        if (settings.focusOnSelect) frame(node)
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
        select(node)
        setRevealRequest((count) => count + 1)
        if (!isMobile) revealTree()
    }
    const treeArea = (
        <AssemblyTreeArea
            machine={machine.data}
            tree={tree}
            importItem={importItem}
            selectedId={selected?.id}
            revealRequest={revealRequest}
            hidden={hidden}
            isolatedId={isolatedId}
            visible={isMobile ? drawer === 'tree' : !treeCollapsed}
            onSelect={selectInTree}
            onAction={runAction}
        />
    )
    const details = selected ? (
        <AssemblyDetails node={selected} machineName={machine.data.record.name} />
    ) : null

    return (
        <div ref={containerRef} className="relative flex-1 overflow-hidden">
            <MachineViewerArea
                machine={machine.data}
                inset={isMobile ? NO_INSET : inset}
                view={view}
                frameRequest={frameRequest}
                onPick={pickInView}
                onMiss={deselect}
                isolatedName={isolatedId ? index?.byId.get(isolatedId)?.name : undefined}
                onExitIsolation={() => setIsolatedId(undefined)}
            />
            {isMobile ? (
                <MachineMobileDrawer
                    drawer={drawer}
                    selected={selected}
                    tree={treeArea}
                    details={details}
                    onDrawerChange={setDrawer}
                />
            ) : (
                <MachineDesktopPanels
                    treePanelRef={treePanelRef}
                    viewerPanelRef={viewerPanelRef}
                    detailsPanelRef={detailsPanelRef}
                    initialLayout={initialLayout}
                    treeCollapsed={treeCollapsed}
                    setTreeCollapsed={setTreeCollapsed}
                    visibleRef={visibleRef}
                    collapseTree={collapseTree}
                    expandTree={expandTree}
                    onLayoutChanged={onLayoutChanged}
                    tree={treeArea}
                    details={details}
                    detailsTitle={selected?.name}
                    onCloseDetails={deselect}
                />
            )}
        </div>
    )
}
