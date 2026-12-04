import { useEffect, useId, useRef, type ReactNode } from 'react'
import { AiChat02Icon, ArrowDown01Icon, Cancel01Icon, Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { cn } from 'cn'

import {
    Button,
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuItem,
    DropdownMenuTrigger,
    ScrollArea,
} from '@components'

import { shortenTabName } from '../models/part-tabs-model'

const EDGE_FADE = cn(
    'before:pointer-events-none before:absolute before:inset-y-0 before:left-0 before:w-6',
    'before:from-card dark:before:from-sidebar before:bg-linear-to-r before:to-transparent',
    'before:opacity-0 before:transition-opacity data-overflow-x-start:before:opacity-100',
    'after:pointer-events-none after:absolute after:inset-y-0 after:right-0 after:w-6',
    'after:from-card dark:after:from-sidebar after:bg-linear-to-l after:to-transparent',
    'after:opacity-0 after:transition-opacity data-overflow-x-end:after:opacity-100',
)

export type PartTabView = {
    id: string
    preview: boolean
    dirty: boolean
    name: string
    path: string
}

type PartTabsProps = {
    tabs: PartTabView[]
    activeId: string | undefined
    action: ReactNode
    children: ReactNode
    onActivate: (id: string | undefined) => void
    onPin: (id: string) => void
    onClose: (id: string) => void
}

export function PartTabs({
    tabs,
    activeId,
    action,
    children,
    onActivate,
    onPin,
    onClose,
}: PartTabsProps) {
    const baseId = useId()
    const tabListRef = useRef<HTMLDivElement>(null)
    const focusPending = useRef(false)
    const ids = [undefined, ...tabs.map((tab) => tab.id)]
    const activeIndex = ids.indexOf(activeId)
    const tabId = (index: number) => `${baseId}-tab-${index}`
    const panelId = `${baseId}-panel`

    useEffect(() => {
        const active = tabListRef.current?.querySelector<HTMLElement>('[aria-selected="true"]')
        active?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
        if (!focusPending.current) return
        focusPending.current = false
        active?.focus()
    }, [activeId])

    const close = (id: string) => {
        const dirty = tabs.some((tab) => tab.id === id && tab.dirty)
        if (id === activeId && !dirty) focusPending.current = true
        onClose(id)
    }

    const onKeyDown = (event: React.KeyboardEvent) => {
        const index = Math.max(activeIndex, 0)
        const target = (() => {
            switch (event.key) {
                case 'ArrowLeft':
                    return ids[(index - 1 + ids.length) % ids.length]
                case 'ArrowRight':
                    return ids[(index + 1) % ids.length]
                case 'Home':
                    return ids[0]
                case 'End':
                    return ids.at(-1)
                default:
                    return null
            }
        })()
        if (target !== null) {
            if (target !== activeId) focusPending.current = true
            onActivate(target)
        } else if (event.key === 'Delete' && activeId !== undefined) {
            close(activeId)
        } else {
            return
        }
        event.preventDefault()
    }

    return (
        <section
            aria-label="Details"
            className="bg-card dark:bg-sidebar pointer-events-auto flex h-full flex-col border-l shadow-lg"
        >
            <header className="flex h-11 shrink-0 border-b">
                <ScrollArea orientation="horizontal" className={cn('min-w-0 flex-1', EDGE_FADE)}>
                    <div
                        ref={tabListRef}
                        role="tablist"
                        aria-label="Open parts"
                        className="flex h-11 w-max min-w-full"
                        onKeyDown={onKeyDown}
                    >
                        <Tab
                            id={tabId(0)}
                            panelId={panelId}
                            active={activeId === undefined}
                            title="Assistant"
                            onActivate={() => onActivate(undefined)}
                        >
                            <HugeiconsIcon icon={AiChat02Icon} strokeWidth={2} className="size-4" />
                            <span>Assistant</span>
                        </Tab>
                        {tabs.map((tab, index) => (
                            <Tab
                                key={tab.id}
                                id={tabId(index + 1)}
                                panelId={panelId}
                                active={tab.id === activeId}
                                title={tab.path}
                                onActivate={() => onActivate(tab.id)}
                                onPin={() => onPin(tab.id)}
                                onClose={() => close(tab.id)}
                                dirty={tab.dirty}
                                label={tab.dirty ? `${tab.name}, unsaved changes` : tab.name}
                                closeLabel={`Close ${tab.name}`}
                            >
                                <span className={cn('truncate', tab.preview && 'pr-0.5 italic')}>
                                    {shortenTabName(tab.name)}
                                </span>
                            </Tab>
                        ))}
                    </div>
                </ScrollArea>
                <div className="flex shrink-0 items-center gap-0.5 px-2">
                    {tabs.length > 0 ? (
                        <OpenTabsMenu
                            tabs={tabs}
                            activeId={activeId}
                            onActivate={onActivate}
                            onClose={close}
                        />
                    ) : null}
                    {action}
                </div>
            </header>
            <div
                role="tabpanel"
                id={panelId}
                aria-labelledby={activeIndex === -1 ? undefined : tabId(activeIndex)}
                className="flex min-h-0 flex-1 flex-col"
            >
                {children}
            </div>
        </section>
    )
}

type OpenTabsMenuProps = {
    tabs: PartTabView[]
    activeId: string | undefined
    onActivate: (id: string | undefined) => void
    onClose: (id: string) => void
}

function OpenTabsMenu({ tabs, activeId, onActivate, onClose }: OpenTabsMenuProps) {
    const entries = [
        { id: undefined, name: 'Assistant', path: 'Assistant', preview: false, dirty: false },
        ...tabs,
    ]
    return (
        <DropdownMenu>
            <DropdownMenuTrigger
                aria-label="Show all open tabs"
                title="Show all open tabs"
                render={<Button variant="ghost" size="icon-sm" />}
            >
                <HugeiconsIcon icon={ArrowDown01Icon} strokeWidth={2} />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-64">
                {entries.map((entry) => (
                    <DropdownMenuItem
                        key={entry.id ?? ''}
                        title={entry.path}
                        className="group/entry pr-1"
                        onClick={() => onActivate(entry.id)}
                    >
                        <HugeiconsIcon
                            icon={Tick02Icon}
                            strokeWidth={2}
                            className={cn(entry.id !== activeId && 'invisible')}
                        />
                        <span className={cn('min-w-0 flex-1 truncate', entry.preview && 'italic')}>
                            {entry.name}
                        </span>
                        {entry.dirty ? (
                            <span className="bg-foreground size-2 shrink-0 rounded-full">
                                <span className="sr-only">Unsaved changes</span>
                            </span>
                        ) : null}
                        {entry.id !== undefined ? (
                            <Button
                                variant="ghost"
                                size="icon-xs"
                                tabIndex={-1}
                                aria-label={`Close ${entry.name}`}
                                className="opacity-0 group-hover/entry:opacity-100 group-focus/entry:opacity-100 pointer-coarse:opacity-100"
                                onClick={(event) => {
                                    event.stopPropagation()
                                    if (entry.id !== undefined) onClose(entry.id)
                                }}
                            >
                                <HugeiconsIcon icon={Cancel01Icon} strokeWidth={2} />
                            </Button>
                        ) : null}
                    </DropdownMenuItem>
                ))}
            </DropdownMenuContent>
        </DropdownMenu>
    )
}

type TabProps = {
    id: string
    panelId: string
    active: boolean
    title: string
    dirty?: boolean
    label?: string
    children: ReactNode
    onActivate: () => void
    onPin?: () => void
    onClose?: () => void
    closeLabel?: string
}

function Tab({
    id,
    panelId,
    active,
    title,
    dirty = false,
    label,
    children,
    onActivate,
    onPin,
    onClose,
    closeLabel,
}: TabProps) {
    return (
        <div
            className={cn(
                'group/tab relative flex shrink-0 items-center border-r text-sm',
                active
                    ? 'text-foreground after:bg-primary after:absolute after:inset-x-0 after:bottom-0 after:h-0.5'
                    : 'text-muted-foreground hover:text-foreground hover:bg-foreground/5',
            )}
            onMouseDown={(event) => {
                if (event.button === 1 && onClose) event.preventDefault()
            }}
            onAuxClick={(event) => {
                if (event.button === 1) onClose?.()
            }}
        >
            <button
                type="button"
                role="tab"
                id={id}
                aria-selected={active}
                aria-controls={panelId}
                tabIndex={active ? 0 : -1}
                title={title}
                aria-label={label}
                className={cn(
                    'focus-visible:ring-ring flex h-full max-w-44 min-w-0 items-center gap-1.5 pl-3 outline-none focus-visible:ring-2 focus-visible:ring-inset',
                    onClose ? 'pr-1' : 'pr-3',
                )}
                onClick={onActivate}
                onDoubleClick={onPin}
            >
                {children}
            </button>
            {onClose ? (
                <Button
                    variant="ghost"
                    size="icon-xs"
                    tabIndex={-1}
                    aria-label={closeLabel}
                    title={closeLabel}
                    className={cn(
                        'mr-1',
                        !active &&
                            !dirty &&
                            'opacity-0 group-hover/tab:opacity-100 pointer-coarse:opacity-100',
                    )}
                    onClick={onClose}
                >
                    {dirty ? (
                        <span className="bg-foreground size-2 rounded-full group-hover/tab:hidden" />
                    ) : null}
                    <HugeiconsIcon
                        icon={Cancel01Icon}
                        strokeWidth={2}
                        className={cn(dirty && 'hidden group-hover/tab:block')}
                    />
                </Button>
            ) : null}
        </div>
    )
}
