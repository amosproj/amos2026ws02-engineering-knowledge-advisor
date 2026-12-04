import { useEffect, useRef, type ReactNode } from 'react'
import { Cancel01Icon, MinusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { cn } from 'cn'

import {
    Button,
    ResizableHandle,
    ResizablePanel,
    ResizablePanelGroup,
    ScrollArea,
} from '@components'

import { MIN_VIEWER_WIDTH, type MachineDesktopLayout } from '../hooks/use-machine-desktop-layout'
import { MachineTreeButton } from './machine-tree-button'

type MachineDesktopPanelsProps = {
    panels: MachineDesktopLayout['panels']
    initialDetailsOpen: boolean
    tree: ReactNode
    details: ReactNode
    detailsTitle: string | undefined
    onCloseDetails: () => void
}

export function MachineDesktopPanels({
    tree,
    details,
    detailsTitle,
    onCloseDetails,
    panels,
    initialDetailsOpen,
}: MachineDesktopPanelsProps) {
    const {
        treePanelRef,
        viewerPanelRef,
        detailsPanelRef,
        initialLayout,
        treeCollapsed,
        visibleRef,
        collapseTree: onCollapseTree,
        expandTree: onExpandTree,
        onTreeResize,
        onLayoutChanged,
    } = panels
    const treeButtonRef = useRef<HTMLButtonElement>(null)
    const collapseButtonRef = useRef<HTMLButtonElement>(null)

    // Set by the buttons that hide themselves; focus moves once the new layout is committed
    const focusPending = useRef(false)

    useEffect(() => {
        if (!focusPending.current) return
        focusPending.current = false
        const frame = requestAnimationFrame(() =>
            (treeCollapsed ? treeButtonRef : collapseButtonRef).current?.focus(),
        )
        return () => cancelAnimationFrame(frame)
    }, [treeCollapsed])

    const collapseTree = () => {
        focusPending.current = true
        onCollapseTree()
    }
    const expandTree = () => {
        focusPending.current = true
        onExpandTree()
    }

    return (
        <div className="pointer-events-none absolute inset-0 top-px">
            <ResizablePanelGroup onLayoutChanged={onLayoutChanged}>
                <ResizablePanel
                    id="tree"
                    panelRef={treePanelRef}
                    collapsible
                    collapsedSize={0}
                    defaultSize={initialLayout.treeCollapsed ? 0 : initialLayout.treeWidth}
                    minSize={200}
                    maxSize="45%"
                    groupResizeBehavior="preserve-pixel-size"
                    onResize={onTreeResize}
                >
                    <Panel
                        className={cn('h-full border-r shadow-lg', treeCollapsed && 'invisible')}
                        title="Assembly tree"
                        action={
                            <Button
                                ref={collapseButtonRef}
                                variant="ghost"
                                size="icon-sm"
                                aria-label="Collapse the assembly tree"
                                onClick={collapseTree}
                            >
                                <HugeiconsIcon icon={MinusSignIcon} strokeWidth={2} />
                            </Button>
                        }
                    >
                        <ScrollArea className="min-h-0 flex-1">
                            <div className="p-2">{tree}</div>
                        </ScrollArea>
                    </Panel>
                </ResizablePanel>
                <PanelHandle label="Resize assembly tree" />
                <ResizablePanel id="viewer" panelRef={viewerPanelRef} minSize={MIN_VIEWER_WIDTH}>
                    <div ref={visibleRef} className="h-full" />
                </ResizablePanel>
                <PanelHandle label="Resize details" disabled={detailsTitle === undefined} />
                <ResizablePanel
                    id="details"
                    panelRef={detailsPanelRef}
                    collapsible
                    collapsedSize={0}
                    defaultSize={initialDetailsOpen ? initialLayout.detailsWidth : 0}
                    minSize={200}
                    maxSize="45%"
                    groupResizeBehavior="preserve-pixel-size"
                >
                    {detailsTitle !== undefined ? (
                        <Panel
                            className="h-full border-l shadow-lg"
                            title={detailsTitle}
                            action={
                                <Button
                                    variant="ghost"
                                    size="icon-sm"
                                    aria-label="Close"
                                    onClick={onCloseDetails}
                                >
                                    <HugeiconsIcon icon={Cancel01Icon} strokeWidth={2} />
                                </Button>
                            }
                        >
                            <ScrollArea className="min-h-0 flex-1">
                                <div className="p-2">{details}</div>
                            </ScrollArea>
                        </Panel>
                    ) : null}
                </ResizablePanel>
            </ResizablePanelGroup>
            {treeCollapsed ? <MachineTreeButton ref={treeButtonRef} onClick={expandTree} /> : null}
        </div>
    )
}

function PanelHandle({ label, disabled }: { label: string; disabled?: boolean }) {
    return (
        <ResizableHandle
            aria-label={label}
            disabled={disabled}
            className="focus-visible:bg-ring pointer-events-auto mx-0.5 my-3 w-1 rounded-full bg-transparent focus-visible:ring-0"
        />
    )
}

type PanelProps = {
    title: string
    className: string
    action: ReactNode
    children: ReactNode
}

function Panel({ title, className, action, children }: PanelProps) {
    return (
        <section
            aria-label={title}
            className={cn('bg-card dark:bg-sidebar pointer-events-auto flex flex-col', className)}
        >
            <header className="flex h-11 shrink-0 items-center justify-between gap-2 border-b px-3">
                <h2 className="truncate text-sm font-medium" title={title}>
                    {title}
                </h2>
                {action}
            </header>
            {children}
        </section>
    )
}
