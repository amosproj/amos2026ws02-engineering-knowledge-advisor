import { BulbIcon } from '@hugeicons/core-free-icons'

import { Markdown } from '../../markdown'
import type { ChatActivity } from '../chat-model'
import { ActivityHandler } from './activity-handler'

type ReasoningActivity = Extract<ChatActivity, { type: 'reasoning' }>

export class ReasoningHandler extends ActivityHandler<ReasoningActivity> {
    override readonly doneIcon = { icon: BulbIcon, label: 'Reasoning' }

    visible(activity: ReasoningActivity) {
        return activity.content.trim() !== ''
    }

    status() {
        return 'success' as const
    }

    activeLabel() {
        return 'Reasoning'
    }

    label(activity: ReasoningActivity) {
        const line = activity.content.split('\n').find((text) => text.trim()) ?? ''
        return (
            line.replace(/^\s*(?:(?:[-*+>]|\d+\.|#+)(?:\s+|$))*/, '').replace(/\*\*|__|`/g, '') ||
            this.activeLabel()
        )
    }

    summary() {
        return undefined
    }

    error() {
        return undefined
    }

    renderDetails(activity: ReasoningActivity) {
        return <Markdown className="space-y-1.5">{activity.content}</Markdown>
    }
}
