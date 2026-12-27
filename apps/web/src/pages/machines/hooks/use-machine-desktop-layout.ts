import { useCallback, useRef, useState } from 'react'
import { usePanelRef, type Layout, type LayoutChangedMeta } from 'react-resizable-panels'

import { readPanelLayout, savePanelLayout, updatePanelLayout } from '../models/panel-layout-model'
import type { ViewInset } from '../utils/camera-rig'
import { createInsetStore } from '../utils/inset-store'

const NO_INSET: ViewInset = { left: 0, right: 0, top: 0, bottom: 0 }
export const MIN_VIEWER_WIDTH = 320

export function useMachineDesktopLayout() {
    const containerRef = useRef<HTMLDivElement>(null)
    const treePanelRef = usePanelRef()
    const viewerPanelRef = usePanelRef()
    const detailsPanelRef = usePanelRef()
    const [initialLayout] = useState(readPanelLayout)
    const [panelBoundsStore] = useState(() =>
        createInsetStore({
            ...NO_INSET,
            left: initialLayout.treeCollapsed ? 0 : initialLayout.treeWidth,
            right: initialLayout.detailsCollapsed ? 0 : initialLayout.detailsWidth,
        }),
    )
    const panelLayout = useRef(initialLayout)
    const [treeCollapsed, setTreeCollapsed] = useState(initialLayout.treeCollapsed)
    const [detailsCollapsed, setDetailsCollapsed] = useState(initialLayout.detailsCollapsed)

    const updatePanelBounds = useCallback(
        (treeWidth?: number, detailsWidth?: number) => {
            const treePanel = treePanelRef.current
            const detailsPanel = detailsPanelRef.current
            panelBoundsStore.set({
                ...NO_INSET,
                left:
                    treeWidth ??
                    (treePanel && !treePanel.isCollapsed() ? treePanel.getSize().inPixels : 0),
                right:
                    detailsWidth ??
                    (detailsPanel && !detailsPanel.isCollapsed()
                        ? detailsPanel.getSize().inPixels
                        : 0),
            })
        },
        [detailsPanelRef, panelBoundsStore, treePanelRef],
    )

    const leavesViewerRoom = (treeWidth: number, detailsWidth: number) =>
        (containerRef.current?.clientWidth ?? 0) - treeWidth - detailsWidth >= MIN_VIEWER_WIDTH

    const openTree = () => treePanelRef.current?.resize(panelLayout.current.treeWidth)
    const collapseDetails = () => detailsPanelRef.current?.collapse()

    const expandDetails = () => {
        if (!detailsPanelRef.current?.isCollapsed()) return
        const { detailsWidth } = panelLayout.current
        const treeWidth = treePanelRef.current?.getSize().inPixels ?? 0
        detailsPanelRef.current.resize(detailsWidth)
        if (!leavesViewerRoom(treeWidth, detailsWidth)) treePanelRef.current?.collapse()
    }

    const revealTree = () => {
        const { treeWidth, detailsWidth } = panelLayout.current
        if (treePanelRef.current?.isCollapsed() && leavesViewerRoom(treeWidth, detailsWidth)) {
            openTree()
        }
    }

    const collapseTree = () => treePanelRef.current?.collapse()

    const expandTree = () => {
        const detailsWidth = detailsPanelRef.current?.getSize().inPixels ?? 0
        if (!leavesViewerRoom(panelLayout.current.treeWidth, detailsWidth)) collapseDetails()
        openTree()
    }

    const onTreeResize = (size: { inPixels: number }) => {
        setTreeCollapsed(size.inPixels === 0)
        updatePanelBounds(size.inPixels)
    }
    const onDetailsResize = (size: { inPixels: number }) => {
        setDetailsCollapsed(size.inPixels === 0)
        updatePanelBounds(undefined, size.inPixels)
    }

    const onLayoutChanged = (layout: Layout, meta: LayoutChangedMeta) => {
        updatePanelBounds()
        const available = [treePanelRef, viewerPanelRef, detailsPanelRef].reduce(
            (sum, ref) => sum + (ref.current?.getSize().inPixels ?? 0),
            0,
        )
        if (available === 0) return
        const requested = meta.requestedLayout ?? layout
        const toPixels = (sizes: Layout, id: string) =>
            Math.round(((sizes[id] ?? 0) / 100) * available)
        panelLayout.current = updatePanelLayout(
            panelLayout.current,
            toPixels(requested, 'tree'),
            toPixels(requested, 'details'),
            toPixels(layout, 'tree'),
            toPixels(layout, 'details'),
        )
        savePanelLayout(panelLayout.current)
    }

    return {
        containerRef,
        panelBoundsStore,
        expandDetails,
        revealTree,
        panels: {
            treePanelRef,
            viewerPanelRef,
            detailsPanelRef,
            initialLayout,
            treeCollapsed,
            detailsCollapsed,
            collapseTree,
            expandTree,
            collapseDetails,
            expandDetails,
            updatePanelBounds,
            onTreeResize,
            onDetailsResize,
            onLayoutChanged,
        },
    }
}

export type MachineDesktopLayout = ReturnType<typeof useMachineDesktopLayout>
