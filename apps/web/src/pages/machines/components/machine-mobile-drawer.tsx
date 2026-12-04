import { useEffect, useRef, type ReactNode } from 'react'
import { ArrowLeft01Icon, Cancel01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

import { Button, Drawer, DrawerContent, DrawerTitle } from '@components'

import type { AssemblyNode } from '../models/assembly-tree-model'
import { MachineTreeButton } from './machine-tree-button'

export type MachineDrawer = 'tree' | 'details' | null

type MachineMobileDrawerProps = {
    drawer: MachineDrawer
    selected: AssemblyNode | undefined
    tree: ReactNode
    details: ReactNode
    onDrawerChange: (drawer: MachineDrawer) => void
}

export function MachineMobileDrawer({
    drawer,
    selected,
    tree,
    details,
    onDrawerChange,
}: MachineMobileDrawerProps) {
    const treeButtonRef = useRef<HTMLButtonElement>(null)
    const drawerTitleRef = useRef<HTMLHeadingElement>(null)
    const focusPending = useRef(false)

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
            >
                <DrawerContent keepMounted>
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
                    <div className="min-h-0 flex-1 overflow-y-auto p-2 pb-[calc(var(--drawer-snap-point-offset,0px)+0.5rem)]">
                        <div hidden={drawer === 'details'}>{tree}</div>
                        {drawer === 'details' ? details : null}
                    </div>
                </DrawerContent>
            </Drawer>
        </>
    )
}
