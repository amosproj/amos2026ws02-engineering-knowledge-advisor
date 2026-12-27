import { useEffect, useLayoutEffect, useRef, type ReactNode } from 'react'
import { MinusSignIcon, PanelRightOpenIcon } from '@hugeicons/core-free-icons'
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
import { MIN_PANEL_WIDTH } from '../models/panel-layout-model'
import { MachineTreeButton } from './machine-tree-button'

type MachineDesktopPanelsProps = {
    panels: MachineDesktopLayout['panels']
    viewer: ReactNode
    tree: ReactNode
    details: (collapseButton: ReactNode) => ReactNode
}

export function MachineDesktopPanels({ viewer, tree, details, panels }: MachineDesktopPanelsProps) {
    const {
        treePanelRef,
        viewerPanelRef,
        detailsPanelRef,
        initialLayout,
        treeCollapsed,
        detailsCollapsed,
        updatePanelBounds,
        collapseTree: onCollapseTree,
        expandTree: onExpandTree,
        collapseDetails: onCollapseDetails,
        expandDetails: onExpandDetails,
        onTreeResize,
        onDetailsResize,
        onLayoutChanged,
    } = panels
    const {
        expandRef: treeButtonRef,
        collapseRef: collapseTreeButtonRef,
        focusAfterToggle: focusAfterTreeToggle,
    } = useToggleFocus(treeCollapsed)
    const {
        expandRef: detailsButtonRef,
        collapseRef: collapseDetailsButtonRef,
        focusAfterToggle: focusAfterDetailsToggle,
    } = useToggleFocus(detailsCollapsed)

    useLayoutEffect(() => updatePanelBounds(), [updatePanelBounds])

    const collapseTree = () => {
        focusAfterTreeToggle()
        onCollapseTree()
    }
    const expandTree = () => {
        focusAfterTreeToggle()
        onExpandTree()
    }
    const collapseDetails = () => {
        focusAfterDetailsToggle()
        onCollapseDetails()
    }
    const expandDetails = () => {
        focusAfterDetailsToggle()
        onExpandDetails()
    }

    return (
        <div className="border-border pointer-events-none absolute inset-0 border-t bg-linear-to-b from-neutral-100 to-neutral-300 dark:from-neutral-700 dark:to-neutral-900">
            {viewer}
            <ResizablePanelGroup onLayoutChanged={onLayoutChanged}>
                <ResizablePanel
                    id="tree"
                    panelRef={treePanelRef}
                    collapsible
                    collapsedSize={0}
                    defaultSize={initialLayout.treeCollapsed ? 0 : initialLayout.treeWidth}
                    minSize={MIN_PANEL_WIDTH}
                    maxSize="45%"
                    groupResizeBehavior="preserve-pixel-size"
                    onResize={onTreeResize}
                >
                    <Panel
                        className={cn('h-full border-r shadow-lg', treeCollapsed && 'invisible')}
                        title="Assembly tree"
                        action={
                            <Button
                                ref={collapseTreeButtonRef}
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
                    <div className="h-full" />
                </ResizablePanel>
                <PanelHandle label="Resize details" disabled={detailsCollapsed} />
                <ResizablePanel
                    id="details"
                    panelRef={detailsPanelRef}
                    collapsible
                    collapsedSize={0}
                    defaultSize={initialLayout.detailsCollapsed ? 0 : initialLayout.detailsWidth}
                    minSize={MIN_PANEL_WIDTH}
                    maxSize="45%"
                    groupResizeBehavior="preserve-pixel-size"
                    onResize={onDetailsResize}
                >
                    <div className={cn('h-full', detailsCollapsed && 'invisible')}>
                        {details(
                            <Button
                                ref={collapseDetailsButtonRef}
                                variant="ghost"
                                size="icon-sm"
                                aria-label="Collapse the details"
                                onClick={collapseDetails}
                            >
                                <HugeiconsIcon icon={MinusSignIcon} strokeWidth={2} />
                            </Button>,
                        )}
                    </div>
                </ResizablePanel>
            </ResizablePanelGroup>
            {treeCollapsed ? <MachineTreeButton ref={treeButtonRef} onClick={expandTree} /> : null}
            {detailsCollapsed ? (
                <Button
                    ref={detailsButtonRef}
                    variant="outline"
                    size="icon"
                    aria-label="Show the details"
                    className="pointer-events-auto absolute top-3 right-3 rounded-full shadow-md"
                    onClick={expandDetails}
                >
                    <HugeiconsIcon icon={PanelRightOpenIcon} strokeWidth={2} />
                </Button>
            ) : null}
        </div>
    )
}

function useToggleFocus(collapsed: boolean) {
    const expandRef = useRef<HTMLButtonElement>(null)
    const collapseRef = useRef<HTMLButtonElement>(null)
    const pending = useRef(false)

    useEffect(() => {
        if (!pending.current) return
        pending.current = false
        const frame = requestAnimationFrame(() =>
            (collapsed ? expandRef : collapseRef).current?.focus(),
        )
        return () => cancelAnimationFrame(frame)
    }, [collapsed])

    const focusAfterToggle = () => {
        pending.current = true
    }

    return { expandRef, collapseRef, focusAfterToggle }
}

function PanelHandle({ label, disabled }: { label: string; disabled?: boolean }) {
    return (
        <ResizableHandle
            aria-label={label}
            disabled={disabled}
            className="focus-visible:after:bg-ring pointer-events-auto my-3 w-2.5 bg-transparent after:rounded-full focus-visible:ring-0"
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
