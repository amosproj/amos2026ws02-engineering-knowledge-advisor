import * as React from 'react'
import { Link, useMatches, useRouterState } from '@tanstack/react-router'
import { HugeiconsIcon } from '@hugeicons/react'
import { cn } from 'cn'

import { Separator } from '../atoms'
import {
    Breadcrumb,
    BreadcrumbItem,
    BreadcrumbLink,
    BreadcrumbList,
    BreadcrumbPage,
    BreadcrumbSeparator,
} from '../molecules'
import {
    Sidebar,
    SidebarContent,
    SidebarFooter,
    SidebarGroup,
    SidebarHeader,
    SidebarInset,
    SidebarMenu,
    SidebarMenuButton,
    SidebarMenuItem,
    SidebarMenuSub,
    SidebarMenuSubButton,
    SidebarMenuSubItem,
    SidebarProvider,
    SidebarRail,
    SidebarTrigger,
    useSidebar,
} from '../organisms'
import { useSidebarOpen } from '../../providers/settings-provider'

type SidebarLinkTo = NonNullable<React.ComponentProps<typeof Link>['to']>

type SidebarIcon = React.ComponentProps<typeof HugeiconsIcon>['icon']

export type DashboardNavItem = {
    title: string
    link: SidebarLinkTo
    icon: SidebarIcon
}

type DashboardNavSubItem = {
    title: string
    link: SidebarLinkTo
}

export type DashboardNavGroup = {
    title: string
    icon: SidebarIcon
    items: readonly DashboardNavSubItem[]
}

export type DashboardNavEntry = DashboardNavItem | DashboardNavGroup

export type DashboardNavConfig = {
    /** Items rendered at the top of the sidebar. */
    navMenu: readonly DashboardNavEntry[]
    /** Items pinned at the bottom of the sidebar. */
    navFooter: readonly DashboardNavEntry[]
}

/** Label of a route in the header breadcrumb, set through the route's `staticData.breadcrumb`. */
export type RouteBreadcrumb = string | React.ComponentType<{ params: Record<string, string> }>

type DashboardShellProps = {
    navConfig: DashboardNavConfig
    headerActions?: React.ReactNode
    children?: React.ReactNode
}

const APP_NAME = 'Advisor'

function isActiveLink(link: SidebarLinkTo, pathname: string) {
    return link === '/' ? pathname === '/' : pathname.startsWith(link)
}

function Brand() {
    const { state, isMobile, openMobile } = useSidebar()
    const menuOpen = isMobile ? openMobile : state === 'expanded'
    const previousMenuOpen = React.useRef(menuOpen)
    const [spinKey, setSpinKey] = React.useState(0)

    React.useEffect(() => {
        if (previousMenuOpen.current !== menuOpen) {
            previousMenuOpen.current = menuOpen
            setSpinKey((key) => key + 1)
        }
    }, [menuOpen])

    return (
        <SidebarMenu>
            <SidebarMenuItem>
                <div className="flex h-12 w-full items-center gap-2 overflow-hidden rounded-xl pr-3 pl-2.5 text-sm font-medium whitespace-nowrap transition-[width,height,padding] duration-100 group-data-[collapsible=icon]:size-8! group-data-[collapsible=icon]:p-0!">
                    <div className="relative flex aspect-square size-8 shrink-0 items-center justify-center rounded-lg">
                        <svg
                            viewBox="0 0 2048 2048"
                            aria-hidden="true"
                            className="pointer-events-none absolute inset-0 size-full"
                        >
                            <use href="/logo.svg#brain" />
                        </svg>
                        <div className="absolute inset-0 [clip-path:inset(0_50%_0_0)]">
                            <div
                                key={spinKey}
                                className={cn(
                                    'relative size-full',
                                    spinKey > 0 && 'motion-safe:animate-[spin_600ms_ease-in-out]',
                                    !menuOpen && 'motion-safe:[animation-direction:reverse]',
                                )}
                            >
                                <svg
                                    viewBox="0 0 2048 2048"
                                    aria-hidden="true"
                                    className="pointer-events-none absolute inset-0 size-full"
                                >
                                    <use href="/logo.svg#gear" />
                                    <use
                                        href="/logo.svg#gear"
                                        transform="translate(2048 0) scale(-1 1)"
                                    />
                                </svg>
                            </div>
                        </div>
                    </div>
                    <div className="grid flex-1 text-left text-sm leading-tight">
                        <span className="truncate font-medium">{APP_NAME}</span>
                    </div>
                </div>
            </SidebarMenuItem>
        </SidebarMenu>
    )
}

function isNavGroup(item: DashboardNavEntry): item is DashboardNavGroup {
    return 'items' in item
}

function NavGroup({ item, pathname }: { item: DashboardNavGroup; pathname: string }) {
    const { state, isMobile, setOpen: setSidebarOpen } = useSidebar()
    const collapsed = state === 'collapsed' && !isMobile
    const hasActiveItem = item.items.some((subItem) => isActiveLink(subItem.link, pathname))
    const [isOpen, setIsOpen] = React.useState(hasActiveItem)

    React.useEffect(() => {
        if (hasActiveItem) setIsOpen(true)
    }, [hasActiveItem])

    function toggleGroup() {
        if (collapsed) {
            setSidebarOpen(true)
            setIsOpen(true)
            return
        }

        setIsOpen((open) => !open)
    }

    return (
        <SidebarMenuItem>
            <SidebarMenuButton
                tooltip={item.title}
                aria-expanded={isOpen}
                isActive={hasActiveItem && (collapsed || !isOpen)}
                onClick={toggleGroup}
            >
                <HugeiconsIcon icon={item.icon} strokeWidth={2} />
                <span>{item.title}</span>
            </SidebarMenuButton>
            {isOpen && (
                <SidebarMenuSub>
                    {item.items.map((subItem) => (
                        <SidebarMenuSubItem key={subItem.link}>
                            <SidebarMenuSubButton
                                isActive={isActiveLink(subItem.link, pathname)}
                                render={<Link to={subItem.link} />}
                            >
                                <span>{subItem.title}</span>
                            </SidebarMenuSubButton>
                        </SidebarMenuSubItem>
                    ))}
                </SidebarMenuSub>
            )}
        </SidebarMenuItem>
    )
}

function NavSection({
    items,
    pathname,
}: {
    items: readonly DashboardNavEntry[]
    pathname: string
}) {
    return (
        <SidebarMenu>
            {items.map((item) =>
                isNavGroup(item) ? (
                    <NavGroup key={item.title} item={item} pathname={pathname} />
                ) : (
                    <SidebarMenuItem key={item.link}>
                        <SidebarMenuButton
                            tooltip={item.title}
                            isActive={isActiveLink(item.link, pathname)}
                            render={<Link to={item.link} />}
                        >
                            <HugeiconsIcon icon={item.icon} strokeWidth={2} />
                            <span>{item.title}</span>
                        </SidebarMenuButton>
                    </SidebarMenuItem>
                ),
            )}
        </SidebarMenu>
    )
}

function RouteBreadcrumbs() {
    const crumbs = useMatches({
        select: (matches) =>
            matches.flatMap((match) =>
                match.staticData.breadcrumb
                    ? [
                          {
                              id: match.id,
                              pathname: match.pathname,
                              params: match.params as Record<string, string>,
                              label: match.staticData.breadcrumb,
                          },
                      ]
                    : [],
            ),
    })

    if (crumbs.length === 0) return <span className="truncate text-sm font-medium">{APP_NAME}</span>

    return (
        <Breadcrumb className="min-w-0">
            <BreadcrumbList className="flex-nowrap">
                {crumbs.map(({ id, pathname, params, label: Label }, index) => {
                    const label = typeof Label === 'string' ? Label : <Label params={params} />
                    const isLast = index === crumbs.length - 1
                    return (
                        <React.Fragment key={id}>
                            {index > 0 ? <BreadcrumbSeparator /> : null}
                            <BreadcrumbItem className="min-w-0">
                                {isLast ? (
                                    <BreadcrumbPage className="truncate font-medium">
                                        {label}
                                    </BreadcrumbPage>
                                ) : (
                                    <BreadcrumbLink
                                        className="truncate"
                                        render={<Link to={pathname} />}
                                    >
                                        {label}
                                    </BreadcrumbLink>
                                )}
                            </BreadcrumbItem>
                        </React.Fragment>
                    )
                })}
            </BreadcrumbList>
        </Breadcrumb>
    )
}

function CloseMobileSidebarOnNavigate({ pathname }: { pathname: string }) {
    const { setOpenMobile } = useSidebar()

    React.useEffect(() => {
        setOpenMobile(false)
    }, [pathname, setOpenMobile])

    return null
}

export function DashboardShell({ navConfig, headerActions, children }: DashboardShellProps) {
    const pathname = useRouterState({ select: (state) => state.location.pathname })
    const sidebarHeader = useMatches({
        select: (matches) => matches.some((match) => match.staticData.sidebarHeader),
    })
    const { open: sidebarOpen, setOpen: setSidebarOpen } = useSidebarOpen()

    return (
        <SidebarProvider open={sidebarOpen} onOpenChange={setSidebarOpen}>
            <CloseMobileSidebarOnNavigate pathname={pathname} />
            <Sidebar collapsible="icon">
                <SidebarHeader>
                    <Brand />
                </SidebarHeader>
                <SidebarContent>
                    <SidebarGroup>
                        <NavSection items={navConfig.navMenu} pathname={pathname} />
                    </SidebarGroup>
                </SidebarContent>
                <SidebarFooter>
                    <NavSection items={navConfig.navFooter} pathname={pathname} />
                </SidebarFooter>
                <SidebarRail />
            </Sidebar>
            <SidebarInset className="min-w-0">
                <header
                    className={cn(
                        'flex h-12 shrink-0 items-center justify-between gap-2',
                        sidebarHeader && 'dark:bg-sidebar',
                    )}
                >
                    <div className="flex min-w-0 items-center gap-2 px-4">
                        <SidebarTrigger className="-ml-1" />
                        <Separator
                            orientation="vertical"
                            className="mr-2 data-vertical:h-4 data-vertical:self-auto"
                        />
                        <RouteBreadcrumbs />
                    </div>
                    {headerActions ? (
                        <div className="flex shrink-0 items-center gap-2 px-4">{headerActions}</div>
                    ) : null}
                </header>
                <div className="flex flex-1 flex-col gap-6 overflow-y-auto">{children}</div>
            </SidebarInset>
        </SidebarProvider>
    )
}
