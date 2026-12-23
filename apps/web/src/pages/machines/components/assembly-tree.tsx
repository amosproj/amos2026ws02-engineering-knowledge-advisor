import { useEffect, useImperativeHandle, useMemo, useRef, useState } from 'react'
import {
    ArrowRight01Icon,
    MoreHorizontalIcon,
    ViewIcon,
    ViewOffSlashIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { cn } from 'cn'

import {
    Button,
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuSeparator,
    DropdownMenuTrigger,
} from '@components'

import {
    ancestorIds,
    visibleRows,
    type AssemblyIndex,
    type AssemblyNode,
    type TreeRow,
} from '../models/assembly-tree-model'

export type TreeAction =
    'hide' | 'show' | 'showAll' | 'isolate' | 'exitIsolation' | 'zoom' | 'selectParent'

export type AssemblyTreeHandle = { reveal: (id: string) => void }

type HiddenState = 'self' | 'inherited' | undefined
const ROW_HEIGHT = 28
const OVERSCAN_ROWS = 8
const ROW_SCROLL_MARGIN = 8

function scrollRowIntoView(viewport: HTMLElement, index: number) {
    const top = index * ROW_HEIGHT
    const bottom = top + ROW_HEIGHT
    const visibleBottom = viewport.scrollTop + viewport.clientHeight - ROW_SCROLL_MARGIN
    if (top < viewport.scrollTop) viewport.scrollTop = top
    else if (bottom > visibleBottom) {
        viewport.scrollTop = bottom - viewport.clientHeight + ROW_SCROLL_MARGIN
    }
}

type AssemblyTreeProps = {
    ref?: React.Ref<AssemblyTreeHandle>
    tree: AssemblyIndex
    selectedId: string | undefined
    visible: boolean
    hidden: ReadonlySet<string>
    isolatedId: string | undefined
    onSelect: (node: AssemblyNode) => void
    onOpen: (node: AssemblyNode) => void
    onAction: (node: AssemblyNode, action: TreeAction) => void
}

export function AssemblyTree({
    ref,
    tree,
    selectedId,
    visible,
    hidden,
    isolatedId,
    onSelect,
    onOpen,
    onAction,
}: AssemblyTreeProps) {
    const { root, parentIds, inModel } = tree
    const treeRef = useRef<HTMLDivElement>(null)
    const viewportRef = useRef<HTMLElement | null>(null)
    const pendingFocusId = useRef<string | undefined>(undefined)
    const pendingRevealId = useRef<string | undefined>(undefined)
    const [viewport, setViewport] = useState({ top: 0, height: 0 })
    const [expandedIds, setExpandedIds] = useState(
        () => new Set([root.id, ...(selectedId ? ancestorIds(parentIds, selectedId) : [])]),
    )
    const [focusedId, setFocusedId] = useState(selectedId ?? root.id)
    const [menuId, setMenuId] = useState<string>()

    // Row focused when the menu closes, the parent after "Select parent"
    const menuFocusId = useRef<string>(undefined)

    useImperativeHandle(ref, () => ({
        reveal(id) {
            setExpandedIds((previous) => new Set([...previous, ...ancestorIds(parentIds, id)]))
            setFocusedId(id)
            pendingRevealId.current = id
        },
    }))

    useEffect(() => {
        const treeElement = treeRef.current
        const element =
            treeElement?.closest<HTMLElement>('[data-slot="scroll-area-viewport"]') ??
            treeElement?.parentElement
        if (!element) return
        viewportRef.current = element
        const update = () => {
            const top = Math.floor(element.scrollTop / ROW_HEIGHT) * ROW_HEIGHT
            const height = element.clientHeight
            setViewport((current) =>
                current.top === top && current.height === height ? current : { top, height },
            )
        }
        update()
        element.addEventListener('scroll', update, { passive: true })
        const observer = new ResizeObserver(update)
        observer.observe(element)
        return () => {
            element.removeEventListener('scroll', update)
            observer.disconnect()
        }
    }, [])
    const rows = useMemo(() => visibleRows(root, expandedIds), [root, expandedIds])
    const rowsRef = useRef(rows)
    useEffect(() => {
        rowsRef.current = rows
    }, [rows])
    const startIndex = Math.max(0, Math.floor(viewport.top / ROW_HEIGHT) - OVERSCAN_ROWS)
    const endIndex = Math.min(
        rows.length,
        Math.ceil((viewport.top + viewport.height) / ROW_HEIGHT) + OVERSCAN_ROWS,
    )
    const renderedRows = rows.slice(startIndex, endIndex)

    useEffect(() => {
        const revealId = pendingRevealId.current
        if (revealId) {
            const index = rows.findIndex((row) => row.node.id === revealId)
            if (index >= 0) {
                viewportRef.current?.scrollTo({ top: index * ROW_HEIGHT, behavior: 'instant' })
                pendingRevealId.current = undefined
            }
        }
        const focusId = pendingFocusId.current
        if (focusId && renderedRows.some((row) => row.node.id === focusId)) {
            treeRef.current
                ?.querySelector<HTMLElement>(`[data-id="${CSS.escape(focusId)}"]`)
                ?.focus()
            pendingFocusId.current = undefined
        }
    }, [rows, renderedRows])

    useEffect(() => {
        if (!visible || !selectedId) return
        const index = rowsRef.current.findIndex((row) => row.node.id === selectedId)
        if (index < 0 || !viewportRef.current) return
        scrollRowIntoView(viewportRef.current, index)
    }, [selectedId, visible])
    const tabStopId = renderedRows.some((row) => row.node.id === focusedId)
        ? focusedId
        : (renderedRows[0]?.node.id ?? root.id)

    const setExpanded = (id: string, expanded: boolean) =>
        setExpandedIds((previous) => {
            const next = new Set(previous)
            if (expanded) next.add(id)
            else next.delete(id)
            return next
        })

    const focusRow = (row: TreeRow | undefined) => {
        if (!row) return
        setFocusedId(row.node.id)
        const index = rows.indexOf(row)
        const element = treeRef.current?.querySelector<HTMLElement>(
            `[data-id="${CSS.escape(row.node.id)}"]`,
        )
        if (element) {
            if (viewportRef.current) scrollRowIntoView(viewportRef.current, index)
            element.focus({ preventScroll: true })
            return
        }
        pendingFocusId.current = row.node.id
        if (viewportRef.current) scrollRowIntoView(viewportRef.current, index)
    }

    const openMenu = (node: AssemblyNode) => {
        setFocusedId(node.id)
        menuFocusId.current = node.id
        setMenuId(node.id)
    }

    const runAction = (node: AssemblyNode, action: TreeAction) => {
        if (action === 'selectParent') {
            const parentId = parentIds.get(node.id)
            if (parentId) {
                menuFocusId.current = parentId
                setFocusedId(parentId)
            }
        }
        onAction(node, action)
    }

    const rowElement = (id: string | undefined) =>
        id
            ? (treeRef.current?.querySelector<HTMLElement>(`[data-id="${CSS.escape(id)}"]`) ?? null)
            : null

    // Rows come after their parent, so each one inherits the state computed for it
    const hiddenStates = useMemo(() => {
        const states = new Map<string, HiddenState>()
        for (const { node, parentId } of rows) {
            const inherited = parentId !== undefined && states.get(parentId) !== undefined
            states.set(node.id, hidden.has(node.id) ? 'self' : inherited ? 'inherited' : undefined)
        }
        return states
    }, [rows, hidden])

    // Build the isolated subtree once per isolation change. Walking each row's
    // ancestors separately makes this render cost grow with both width and depth.
    const isolatedIds = useMemo(() => {
        if (!isolatedId) return undefined
        const ids = new Set<string>()
        const visit = (node: AssemblyNode) => {
            ids.add(node.id)
            node.children.forEach(visit)
        }
        const isolatedNode = tree.byId.get(isolatedId)
        if (isolatedNode) visit(isolatedNode)
        return ids
    }, [isolatedId, tree.byId])

    const toggleHidden = (node: AssemblyNode) =>
        onAction(node, hiddenStates.get(node.id) ? 'show' : 'hide')

    const onKeyDown = (event: React.KeyboardEvent, index: number) => {
        if (event.target !== event.currentTarget) return
        const { node, parentId } = rows[index]
        const expanded = expandedIds.has(node.id)
        switch (event.key) {
            case 'ArrowDown':
                focusRow(rows[index + 1])
                break
            case 'ArrowUp':
                focusRow(rows[index - 1])
                break
            case 'Home':
                focusRow(rows[0])
                break
            case 'End':
                focusRow(rows.at(-1))
                break
            case 'ArrowRight':
                if (node.children.length === 0) return
                if (expanded) focusRow(rows[index + 1])
                else setExpanded(node.id, true)
                break
            case 'ArrowLeft':
                if (expanded) setExpanded(node.id, false)
                else focusRow(rows.find((row) => row.node.id === parentId))
                break
            case 'Enter':
                onOpen(node)
                break
            case ' ':
                onSelect(node)
                break
            case 'ContextMenu':
                openMenu(node)
                break
            case 'F10':
                if (!event.shiftKey) return
                openMenu(node)
                break
            case 'h':
            case 'H':
                if (event.repeat || event.ctrlKey || event.altKey || event.metaKey) return
                if (!inModel.has(node.id)) return
                toggleHidden(node)
                break
            default:
                return
        }
        event.preventDefault()
    }

    return (
        <div ref={treeRef} role="tree" aria-label="Assembly tree" className="text-sm">
            <div aria-hidden="true" style={{ height: startIndex * ROW_HEIGHT }} />
            {renderedRows.map(({ node, parentId, level, position, setSize }, offset) => {
                const index = startIndex + offset
                const hasChildren = node.children.length > 0
                const expanded = expandedIds.has(node.id)
                const selected = node.id === selectedId
                const hiddenState = hiddenStates.get(node.id)
                const isRoot = parentId === undefined
                const isolatedOut = isolatedIds !== undefined && !isolatedIds.has(node.id)
                const nodeInModel = inModel.has(node.id)
                return (
                    <div
                        key={node.id}
                        role="treeitem"
                        aria-label={node.name}
                        data-id={node.id}
                        aria-level={level}
                        aria-posinset={position}
                        aria-setsize={setSize}
                        aria-expanded={hasChildren ? expanded : undefined}
                        aria-selected={selected}
                        aria-keyshortcuts={nodeInModel ? 'Shift+F10 H' : 'Shift+F10'}
                        tabIndex={node.id === tabStopId ? 0 : -1}
                        className={cn(
                            'group hover:bg-foreground/5 focus-visible:ring-ring flex h-7 cursor-pointer items-center gap-1 pr-0.5 outline-none focus-visible:ring-2 focus-visible:ring-inset',
                            index % 2 === 1 && 'bg-foreground/[0.03]',
                            selected && 'bg-foreground/10 hover:bg-foreground/10',
                            hiddenState && 'text-muted-foreground',
                            isolatedOut && 'opacity-40',
                        )}
                        // Keep offscreen rows out of browser layout and paint work.
                        // The fixed row height preserves the scroll track size.
                        style={{
                            paddingLeft: `${(level - 1) * 0.75}rem`,
                            contentVisibility: 'auto',
                            containIntrinsicSize: 'auto 28px',
                        }}
                        onKeyDown={(event) => onKeyDown(event, index)}
                        onContextMenu={(event) => {
                            if (!event.currentTarget.contains(event.target as Node)) return
                            event.preventDefault()
                            openMenu(node)
                        }}
                        onClick={(event) => {
                            const target = event.target as Element
                            // Clicks in the menu, rendered in a portal, bubble through the row too
                            if (!event.currentTarget.contains(target)) return
                            if (target.closest('[data-row-menu]')) return
                            setFocusedId(node.id)
                            if (event.detail > 1) return
                            onSelect(node)
                        }}
                        onDoubleClick={(event) => {
                            const target = event.target as Element
                            if (!event.currentTarget.contains(target)) return
                            const control = target.closest('button, [data-row-menu], [aria-hidden]')
                            if (control && event.currentTarget.contains(control)) return
                            onOpen(node)
                        }}
                    >
                        {hasChildren ? (
                            <span
                                aria-hidden
                                className="text-muted-foreground hover:text-foreground flex size-5 shrink-0 items-center justify-center rounded"
                                onClick={(event) => {
                                    event.stopPropagation()
                                    setFocusedId(node.id)
                                    setExpanded(node.id, !expanded)
                                }}
                            >
                                <HugeiconsIcon
                                    icon={ArrowRight01Icon}
                                    strokeWidth={2}
                                    className={cn(
                                        'size-4 transition-transform',
                                        expanded && 'rotate-90',
                                    )}
                                />
                            </span>
                        ) : (
                            <span className="size-5 shrink-0" />
                        )}
                        <span
                            className={cn('truncate', hiddenState === 'self' && 'line-through')}
                            title={node.name}
                        >
                            {node.name}
                        </span>
                        <div className="ml-auto flex shrink-0 items-center">
                            {nodeInModel ? (
                                <Button
                                    variant="ghost"
                                    size="icon-xs"
                                    tabIndex={-1}
                                    aria-label={`${hiddenState ? 'Show' : 'Hide'} ${node.name}`}
                                    title={`${hiddenState ? 'Show' : 'Hide'} ${node.name}`}
                                    className={cn(
                                        hiddenState === undefined &&
                                            'opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100 pointer-coarse:opacity-100',
                                        hiddenState === 'inherited' &&
                                            'opacity-50 hover:opacity-100',
                                    )}
                                    onClick={(event) => {
                                        event.stopPropagation()
                                        focusRow(rows[index])
                                        toggleHidden(node)
                                    }}
                                >
                                    <HugeiconsIcon
                                        icon={hiddenState ? ViewOffSlashIcon : ViewIcon}
                                        strokeWidth={2}
                                    />
                                </Button>
                            ) : (
                                <span className="size-6" />
                            )}
                            <RowMenu
                                node={node}
                                open={menuId === node.id}
                                hiddenState={hiddenState}
                                inModel={nodeInModel}
                                isolated={node.id === isolatedId}
                                canShowAll={hidden.size > 0}
                                isRoot={isRoot}
                                onOpenChange={(open) => {
                                    if (open) openMenu(node)
                                    else setMenuId(undefined)
                                }}
                                onAction={(action) => runAction(node, action)}
                                finalFocus={() => rowElement(menuFocusId.current)}
                            />
                        </div>
                    </div>
                )
            })}
            <div
                aria-hidden="true"
                style={{ height: (rows.length - endIndex) * ROW_HEIGHT + ROW_SCROLL_MARGIN }}
            />
        </div>
    )
}

type RowMenuProps = {
    node: AssemblyNode
    open: boolean
    hiddenState: HiddenState
    inModel: boolean
    isolated: boolean
    canShowAll: boolean
    isRoot: boolean
    onOpenChange: (open: boolean) => void
    onAction: (action: TreeAction) => void
    finalFocus: () => HTMLElement | null
}

function RowMenu({
    node,
    open,
    hiddenState,
    inModel,
    isolated,
    canShowAll,
    isRoot,
    onOpenChange,
    onAction,
    finalFocus,
}: RowMenuProps) {
    const items: { action: TreeAction; label: string; disabled?: boolean }[] = [
        isolated
            ? { action: 'exitIsolation', label: 'Exit isolation' }
            : {
                  action: 'isolate',
                  label: 'Isolate',
                  disabled: !inModel || hiddenState !== undefined,
              },
        { action: 'zoom', label: 'Zoom to', disabled: !inModel || hiddenState !== undefined },
        { action: 'selectParent', label: 'Select parent', disabled: isRoot },
    ]

    return (
        <DropdownMenu open={open} onOpenChange={onOpenChange}>
            <DropdownMenuTrigger
                data-row-menu
                tabIndex={-1}
                aria-label={`Actions of ${node.name}`}
                className="opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100 data-popup-open:opacity-100 pointer-coarse:opacity-100"
                render={<Button variant="ghost" size="icon-xs" />}
            >
                <HugeiconsIcon icon={MoreHorizontalIcon} strokeWidth={2} />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="min-w-40" finalFocus={finalFocus}>
                {items.map((item) => (
                    <DropdownMenuItem
                        key={item.action}
                        disabled={item.disabled}
                        onClick={() => onAction(item.action)}
                    >
                        {item.label}
                    </DropdownMenuItem>
                ))}
                {canShowAll ? (
                    <>
                        <DropdownMenuSeparator />
                        <DropdownMenuItem onClick={() => onAction('showAll')}>
                            Show all
                        </DropdownMenuItem>
                    </>
                ) : null}
            </DropdownMenuContent>
        </DropdownMenu>
    )
}
