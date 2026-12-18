import { useState } from 'react'
import { Cancel01Icon, UnavailableIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { cn } from 'cn'

import { Spinner } from '../../../atoms/spinner'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '../../../molecules/collapsible'
import type { ChatActivity, ChatTurn } from '../chat-model'
import { Chevron, type ActivityHandler, type ActivityStatus } from './activity-handler'
import { activitySummary, currentActivityLabel, handlerFor, visibleActivities } from './registry'

const triggerClassName = cn(
    'group flex max-w-full min-w-0 items-center gap-2',
    'rounded-md text-left',
    'hover:text-foreground focus-visible:ring-ring/50 outline-none focus-visible:ring-3',
)

const fadeInClassName = 'animate-in fade-in duration-200 motion-reduce:animate-none'

const FAILURE_ICONS = {
    error: { icon: Cancel01Icon, label: 'Failed', className: 'text-destructive' },
    interrupted: { icon: UnavailableIcon, label: 'Interrupted', className: '' },
}

function StatusIcon({
    status,
    handler,
    animate,
}: {
    status: ActivityStatus
    handler: ActivityHandler<ChatActivity>
    animate: boolean
}) {
    const [fading, setFading] = useState(animate)
    if (status === 'running') return <Spinner className="size-3.5 [animation-duration:600ms]" />
    const { icon, label, className } =
        status === 'success' ? { ...handler.doneIcon, className: '' } : FAILURE_ICONS[status]
    return (
        <HugeiconsIcon
            icon={icon}
            strokeWidth={2}
            role="img"
            aria-label={label}
            className={cn('size-3.5 shrink-0', fading && fadeInClassName, className)}
            onAnimationEnd={() => setFading(false)}
        />
    )
}

function ActivityRow({
    activity,
    turnStatus,
    onExpand,
}: {
    activity: ChatActivity
    turnStatus: ChatTurn['status']
    onExpand: () => void
}) {
    const [entering, setEntering] = useState(() => turnStatus === 'pending')
    const handler = handlerFor(activity)
    const status = handler.status(activity, turnStatus)
    const label = handler.label(activity, status)
    const error = handler.error(activity)
    return (
        <li
            className={cn('min-w-0', entering && [fadeInClassName, 'slide-in-from-bottom-1'])}
            onAnimationEnd={(event) => event.target === event.currentTarget && setEntering(false)}
        >
            <Collapsible
                className="grid min-w-0 gap-1"
                onOpenChange={(open) => (open ? onExpand() : undefined)}
            >
                <CollapsibleTrigger className={triggerClassName}>
                    <StatusIcon status={status} handler={handler} animate={entering} />
                    <span title={label} className="min-w-0 truncate">
                        {label}
                    </span>
                    <Chevron />
                </CollapsibleTrigger>
                {error ? (
                    <p
                        className={cn(
                            'max-h-32 overflow-y-auto overscroll-contain',
                            'pl-5.5',
                            'text-destructive/90 wrap-anywhere whitespace-pre-wrap',
                        )}
                    >
                        {error}
                    </p>
                ) : null}
                <CollapsibleContent>
                    <div
                        className={cn(
                            'grid max-h-96 min-w-0 gap-2 overflow-y-auto overscroll-contain',
                            'ml-5.5 border-l py-1 pl-3',
                            'wrap-anywhere',
                        )}
                    >
                        {handler.renderDetails(activity)}
                    </div>
                </CollapsibleContent>
            </Collapsible>
        </li>
    )
}

export function ChatActivities({ turn, isLive }: { turn: ChatTurn; isLive: boolean }) {
    const [userOpen, setUserOpen] = useState<boolean>()
    const [rowExpanded, setRowExpanded] = useState(false)
    const activities = visibleActivities(turn.activities)
    if (activities.length === 0) return null

    const isPending = turn.status === 'pending'
    const open = userOpen ?? (rowExpanded || turn.status !== 'completed')
    const header = isPending
        ? currentActivityLabel(activities)
        : activitySummary(activities, turn.status)

    return (
        <Collapsible open={open} onOpenChange={setUserOpen} className="min-w-0">
            <CollapsibleTrigger className={cn(triggerClassName, 'text-muted-foreground py-1')}>
                {isPending ? (
                    <Spinner className="size-3.5 [animation-duration:600ms]" aria-hidden />
                ) : null}
                <span aria-live="polite" className="min-w-0 truncate">
                    <span key={header} className={cn(isLive && fadeInClassName)}>
                        {header}
                    </span>
                </span>
                <Chevron />
            </CollapsibleTrigger>
            <CollapsibleContent keepMounted>
                <ol
                    className={cn(
                        'grid min-w-0 gap-2',
                        'mt-1 border-l py-1 pr-1 pl-3',
                        'text-muted-foreground text-xs',
                    )}
                >
                    {activities.map((activity, index) => (
                        <ActivityRow
                            key={
                                activity.type === 'tool'
                                    ? `tool-${activity.callId}`
                                    : `reasoning-${index}`
                            }
                            activity={activity}
                            turnStatus={turn.status}
                            onExpand={() => setRowExpanded(true)}
                        />
                    ))}
                </ol>
            </CollapsibleContent>
        </Collapsible>
    )
}
