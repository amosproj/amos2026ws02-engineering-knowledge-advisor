import type { ChatActivity, TurnStatus } from '../chat-model'
import type { ActivityHandler } from './activity-handler'
import { fallback, toolHandlerFor } from './tool-registry'
import { ReasoningHandler } from './reasoning-handler'

const reasoning = new ReasoningHandler()
export function handlerFor(activity: ChatActivity) {
    const handler = activity.type === 'reasoning' ? reasoning : toolHandlerFor(activity)
    return handler as ActivityHandler<ChatActivity>
}

export const visibleActivities = (activities: ChatActivity[]) =>
    activities.filter((activity) => handlerFor(activity).visible(activity))

export function currentActivityLabel(activities: ChatActivity[]) {
    const running = activities.findLast(
        (activity) => handlerFor(activity).status(activity, 'pending') === 'running',
    )
    return running ? `${handlerFor(running).activeLabel(running)}…` : 'Writing the answer…'
}

export function activitySummary(activities: ChatActivity[], turnStatus: TurnStatus) {
    const succeeded = new Map<ActivityHandler<ChatActivity>, number>()
    let failed = 0
    let interrupted = 0
    for (const activity of activities) {
        const handler = handlerFor(activity)
        const status = handler.status(activity, turnStatus)
        if (status === 'success') {
            // Typed tools that share the default summary still form one group.
            const group = handler.summary === fallback.summary ? fallback : handler
            succeeded.set(group, (succeeded.get(group) ?? 0) + 1)
        }
        if (status === 'error') failed += 1
        if (status === 'interrupted') interrupted += 1
    }
    const parts = [...succeeded].map(([handler, count]) => handler.summary(count))
    if (failed > 0) parts.push(`${failed} failed`)
    if (interrupted > 0) parts.push(`${interrupted} interrupted`)
    const text = parts.filter(Boolean).join(' · ')
    return text || 'Reasoning'
}
