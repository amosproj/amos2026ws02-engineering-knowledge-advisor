import { useEffect, useEffectEvent, useMemo, useRef, useState } from 'react'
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
    useIsMobile,
    useSettings,
} from '@components'
import { HttpError } from '@queries/query-errors'

import { AssemblyDetails } from './components/assembly-details'
import type { AssemblyTreeHandle, TreeAction } from './components/assembly-tree'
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
    const { part: selectedId } = useSearch({ from: '/machines/$machineId' })
    const navigate = useNavigate({ from: '/machines/$machineId' })
    const setSelectedId = (id: string | undefined) => {
        if (id !== selectedId) void navigate({ search: { part: id }, replace: true })
    }
    const [frameRequest, setFrameRequest] = useState<FrameRequest>()
    const [hidden, setHidden] = useState<ReadonlySet<string>>(() => new Set())
    const [isolatedId, setIsolatedId] = useState<string>()
    const treeRef = useRef<AssemblyTreeHandle>(null)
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
        panels,
    } = useMachineDesktopLayout(() => setSelectedId(undefined))
    const [drawer, setDrawer] = useState<MachineDrawer>(
        isMobile && selectedId !== undefined ? 'details' : null,
    )

    if (!isMobile && drawer !== null) setDrawer(null)

    const index = tree.data ?? undefined
    const selected = selectedId ? index?.byId.get(selectedId) : undefined
    const isolated = isolatedId ? index?.byId.get(isolatedId) : undefined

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
        closeDesktopDetails()
        if (drawer === 'details') setDrawer(null)
    }

    const status = machine.data?.status
    const partsKnown =
        (tree.isSuccess && !tree.isFetching) || status === 'empty' || status === 'failed'
    const onMissingPart = useEffectEvent(() => {
        setSelectedId(undefined)
        closeDesktopDetails()
    })

    useEffect(() => {
        if (partsKnown && selectedId !== undefined && !selected) onMissingPart()
    }, [partsKnown, selectedId, selected])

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
        setSelectedId(node.id)
        if (isMobile) setDrawer('details')
        else showDesktopDetails()
    }
    const frame = (node: AssemblyNode) =>
        setFrameRequest((request) => ({
            targets: occurrencesOf(node),
            sequence: (request?.sequence ?? 0) + 1,
        }))
    const select = (node: AssemblyNode) => {
        if (isolated && index && !isWithin(index.parentIds, node.id, isolated.id)) {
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
                isolatedName={isolated?.name}
                onExitIsolation={() => setIsolatedId(undefined)}
            />
            {isMobile ? (
                <MachineMobileDrawer
                    drawer={shownDrawer}
                    selected={selected}
                    tree={treeArea}
                    details={details}
                    onDrawerChange={setDrawer}
                />
            ) : (
                <MachineDesktopPanels
                    panels={panels}
                    initialDetailsOpen={selectedId !== undefined}
                    tree={treeArea}
                    details={details}
                    detailsTitle={selected?.name}
                    onCloseDetails={deselect}
                />
            )}
        </div>
    )
}
