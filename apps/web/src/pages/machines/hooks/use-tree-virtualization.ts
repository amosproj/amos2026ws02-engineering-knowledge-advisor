import { useEffectEvent, useLayoutEffect, useMemo, useRef, useState } from 'react'

import type { TreeRow } from '../models/assembly-tree-model'

const OVERSCAN_ROWS = 8

type TreeViewport = {
    first: number
    end: number
    rowHeight: number
}

function useTreeViewport() {
    const treeRef = useRef<HTMLDivElement>(null)
    const viewportRef = useRef<HTMLElement | null>(null)
    const [{ first, end, rowHeight }, setViewport] = useState<TreeViewport>({
        first: 0,
        end: 0,
        rowHeight: 0,
    })

    useLayoutEffect(() => {
        const tree = treeRef.current
        const viewport =
            tree?.closest<HTMLElement>('[data-slot="scroll-area-viewport"]') ?? tree?.parentElement
        if (!tree || !viewport) return
        viewportRef.current = viewport

        let rowHeight = 0
        let viewportHeight = 0
        let offset = 0
        const update = () => {
            if (!rowHeight || !viewportHeight) return
            const top = viewport.scrollTop - offset
            const first = Math.max(0, Math.ceil(top / rowHeight))
            const end = Math.floor((top + viewportHeight) / rowHeight)
            setViewport((current) =>
                current.first === first && current.end === end && current.rowHeight === rowHeight
                    ? current
                    : { first, end, rowHeight },
            )
        }
        const measure = () => {
            const row = tree.querySelector('[role="treeitem"]')
            if (!row) return
            rowHeight = row.getBoundingClientRect().height
            const bounds = viewport.getBoundingClientRect()
            viewportHeight = bounds.height
            offset = tree.getBoundingClientRect().top - bounds.top + viewport.scrollTop
            update()
        }

        measure()
        const observer = new ResizeObserver(measure)
        observer.observe(tree, { box: 'border-box' })
        observer.observe(viewport)
        viewport.addEventListener('scroll', update, { passive: true })
        return () => {
            observer.disconnect()
            viewport.removeEventListener('scroll', update)
        }
    }, [])

    const scrollToRow = (index: number) => {
        const viewport = viewportRef.current
        const tree = treeRef.current
        if (!viewport || !tree || !rowHeight || index < 0) return
        const bounds = viewport.getBoundingClientRect()
        const top = tree.getBoundingClientRect().top + index * rowHeight
        const bottom = top + rowHeight
        if (top < bounds.top) viewport.scrollTop += Math.floor(top - bounds.top)
        else if (bottom > bounds.bottom) viewport.scrollTop += Math.ceil(bottom - bounds.bottom)
    }

    return { treeRef, first, end, rowHeight, scrollToRow }
}

export function useTreeVirtualization(
    rows: TreeRow[],
    visible: boolean,
    selectedId: string | undefined,
) {
    const { treeRef, first, end, rowHeight, scrollToRow } = useTreeViewport()
    const [focusedId, setFocusedId] = useState(selectedId ?? rows[0].node.id)
    const pendingFocusId = useRef<string>(undefined)
    const pendingRevealId = useRef<string>(undefined)

    const startIndex = Math.max(0, Math.min(first, rows.length - 1) - OVERSCAN_ROWS)
    const endIndex = Math.min(rows.length, end + OVERSCAN_ROWS)
    const renderedRows = useMemo(
        () => rows.slice(startIndex, endIndex),
        [rows, startIndex, endIndex],
    )
    const tabStopId =
        renderedRows.find(
            ({ node }, offset) =>
                node.id === focusedId && startIndex + offset >= first && startIndex + offset < end,
        )?.node.id ??
        rows[first]?.node.id ??
        renderedRows[0]?.node.id

    const rowElement = (id: string | undefined) =>
        id
            ? (treeRef.current?.querySelector<HTMLElement>(`[data-id="${CSS.escape(id)}"]`) ?? null)
            : null

    const scrollToSelection = useEffectEvent((id: string) => {
        scrollToRow(rows.findIndex((row) => row.node.id === id))
    })

    useLayoutEffect(() => {
        if (visible && selectedId && rowHeight) scrollToSelection(selectedId)
    }, [selectedId, visible, rowHeight])

    useLayoutEffect(() => {
        if (!visible || !rowHeight) return
        const revealId = pendingRevealId.current
        if (revealId) {
            scrollToRow(rows.findIndex((row) => row.node.id === revealId))
            pendingRevealId.current = undefined
        }
        const element = rowElement(pendingFocusId.current)
        if (element) {
            element.focus({ preventScroll: true })
            pendingFocusId.current = undefined
        }
    })

    const focusRow = (index: number) => {
        const row = rows[index]
        if (!row) return
        const id = row.node.id
        setFocusedId(id)
        scrollToRow(index)
        const element = rowElement(id)
        pendingFocusId.current = element ? undefined : id
        element?.focus({ preventScroll: true })
    }

    const reveal = (id: string) => {
        setFocusedId(id)
        pendingRevealId.current = id
    }

    return {
        treeRef,
        renderedRows,
        startIndex,
        tabStopId,
        focusRow,
        setFocusedId,
        reveal,
        rowElement,
        paddingTop: startIndex * rowHeight,
        paddingBottom: (rows.length - endIndex) * rowHeight,
    }
}
