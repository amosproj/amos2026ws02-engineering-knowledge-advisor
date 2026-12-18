import { useCallback, useRef, useState } from 'react'
import { usePanelRef, type Layout, type LayoutChangedMeta } from 'react-resizable-panels'

import { readPanelLayout, savePanelLayout, updatePanelLayout } from '../models/panel-layout-model'
import type { ViewInset } from '../utils/camera-rig'
import { createInsetStore } from '../utils/inset-store'

const NO_INSET: ViewInset = { left: 0, right: 0 }
export const NO_INSET_STORE = createInsetStore(NO_INSET)
export const MIN_VIEWER_WIDTH = 320

export function useMachineDesktopLayout() {
    const containerRef = useRef<HTMLDivElement>(null)
    const [insetStore] = useState(() => createInsetStore(NO_INSET))
    const treePanelRef = usePanelRef()
    const viewerPanelRef = usePanelRef()
    const detailsPanelRef = usePanelRef()
    const [initialLayout] = useState(readPanelLayout)
    const panelLayout = useRef(initialLayout)
    const [treeCollapsed, setTreeCollapsed] = useState(initialLayout.treeCollapsed)
    const [detailsCollapsed, setDetailsCollapsed] = useState(initialLayout.detailsCollapsed)

    // The 3D view spans the whole area; the free space between the floating panels is measured here
    const visibleRef = useCallback(
        (element: HTMLDivElement | null) => {
            if (!element) return
            const observer = new ResizeObserver(() => {
                const container = containerRef.current
                if (!container) return
                const visible = element.getBoundingClientRect()
                const bounds = container.getBoundingClientRect()
                insetStore.set({
                    left: visible.left - bounds.left,
                    right: bounds.right - visible.right,
                })
            })
            observer.observe(element)
            return () => observer.disconnect()
        },
        [insetStore],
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

    const onTreeResize = (size: { inPixels: number }) => setTreeCollapsed(size.inPixels === 0)
    const onDetailsResize = (size: { inPixels: number }) => setDetailsCollapsed(size.inPixels === 0)

    const onLayoutChanged = (layout: Layout, meta: LayoutChangedMeta) => {
        const available = [treePanelRef, viewerPanelRef, detailsPanelRef].reduce(
            (sum, ref) => sum + (ref.current?.getSize().inPixels ?? 0),
            0,
        )
        if (available === 0) return
        const requested = meta.requestedLayout ?? layout
        const toPixels = (id: string) => Math.round(((requested[id] ?? 0) / 100) * available)
        panelLayout.current = updatePanelLayout(
            panelLayout.current,
            toPixels('tree'),
            toPixels('details'),
        )
        savePanelLayout(panelLayout.current)
    }

    return {
        containerRef,
        insetStore,
        expandDetails,
        revealTree,
        panels: {
            treePanelRef,
            viewerPanelRef,
            detailsPanelRef,
            initialLayout,
            treeCollapsed,
            detailsCollapsed,
            visibleRef,
            collapseTree,
            expandTree,
            collapseDetails,
            expandDetails,
            onTreeResize,
            onDetailsResize,
            onLayoutChanged,
        },
    }
}

export type MachineDesktopLayout = ReturnType<typeof useMachineDesktopLayout>
