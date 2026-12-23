import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowLeft01Icon, Cancel01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

import { Button, Drawer, DrawerContent, DrawerTitle } from '@components'

import type { AssemblyNode } from '../models/assembly-tree-model'
import type { InsetStore } from '../utils/inset-store'
import { MachineTreeButton } from './machine-tree-button'

export type MachineDrawer = 'tree' | 'details' | null

type MachineMobileDrawerProps = {
    drawer: MachineDrawer
    selected: AssemblyNode | undefined
    tree: ReactNode
    insetStore: InsetStore
    details: (onKnowledgeChange: (open: boolean) => void) => ReactNode
    onDrawerChange: (drawer: MachineDrawer) => void
}

export function MachineMobileDrawer({
    drawer,
    selected,
    tree,
    insetStore,
    details,
    onDrawerChange,
}: MachineMobileDrawerProps) {
    const [snapPoint, setSnapPoint] = useState<number | string>(0.45)
    const [expandedForKnowledge, setExpandedForKnowledge] = useState(false)
    const treeButtonRef = useRef<HTMLButtonElement>(null)
    const drawerTitleRef = useRef<HTMLHeadingElement>(null)
    const focusPending = useRef(false)

    useEffect(() => {
        const visibleFraction = drawer === null ? 0 : expandedForKnowledge ? 1 : snapPoint
        const updateInset = () => {
            const current = insetStore.get()
            insetStore.set({
                ...current,
                bottom:
                    window.innerHeight *
                    (typeof visibleFraction === 'number' ? visibleFraction : 1),
            })
        }
        updateInset()
        window.addEventListener('resize', updateInset)
        return () => window.removeEventListener('resize', updateInset)
    }, [drawer, expandedForKnowledge, insetStore, snapPoint])

    useEffect(() => {
        if (drawer !== null) {
            drawerTitleRef.current?.focus()
        } else if (focusPending.current) {
            focusPending.current = false
            treeButtonRef.current?.focus()
        }
    }, [drawer, selected?.id])

    const closeDrawer = () => {
        focusPending.current = true
        onDrawerChange(null)
    }

    return (
        <>
            {drawer === null ? (
                <MachineTreeButton ref={treeButtonRef} onClick={() => onDrawerChange('tree')} />
            ) : null}
            <Drawer
                open={drawer !== null}
                onOpenChange={(open) => {
                    if (!open) closeDrawer()
                }}
                modal={false}
                disablePointerDismissal
                showSwipeHandle
                snapPoints={[0.45, 1]}
                snapPoint={expandedForKnowledge ? 1 : snapPoint}
                onSnapPointChange={(point) => {
                    if (expandedForKnowledge && point === 1) return
                    setExpandedForKnowledge(false)
                    setSnapPoint(point ?? 0.45)
                }}
            >
                <DrawerContent
                    keepMounted
                    className="[--visible-offset:var(--drawer-snap-point-offset,0px)]"
                >
                    <header className="flex h-11 shrink-0 items-center gap-1 border-b px-2">
                        {drawer === 'details' ? (
                            <Button
                                variant="ghost"
                                size="icon-sm"
                                aria-label="Back to the assembly tree"
                                onClick={() => onDrawerChange('tree')}
                            >
                                <HugeiconsIcon icon={ArrowLeft01Icon} strokeWidth={2} />
                            </Button>
                        ) : null}
                        <DrawerTitle
                            ref={drawerTitleRef}
                            tabIndex={-1}
                            className="min-w-0 flex-1 truncate px-1 text-sm outline-none"
                        >
                            {drawer === 'details' && selected ? selected.name : 'Assembly tree'}
                        </DrawerTitle>
                        <Button
                            variant="ghost"
                            size="icon-sm"
                            aria-label="Close"
                            onClick={closeDrawer}
                        >
                            <HugeiconsIcon icon={Cancel01Icon} strokeWidth={2} />
                        </Button>
                    </header>
                    <div
                        hidden={drawer === 'details'}
                        className="min-h-0 flex-1 overflow-y-auto p-2 pb-[calc(var(--visible-offset)+0.5rem)]"
                    >
                        {tree}
                    </div>
                    {drawer === 'details' ? (
                        <div className="flex min-h-0 flex-1 flex-col pb-(--visible-offset)">
                            {details(setExpandedForKnowledge)}
                        </div>
                    ) : null}
                </DrawerContent>
            </Drawer>
        </>
    )
}
