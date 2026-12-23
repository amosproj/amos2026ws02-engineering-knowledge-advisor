import { BulbIcon } from '@hugeicons/core-free-icons'

import { Markdown } from '../../markdown'
import type { ChatActivity } from '../chat-model'
import { reasoningComponents } from '../custom-content/registry'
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
        // Drop machine-card blocks and citation tags
        const content = activity.content
            .replace(/^[ \t]*([`~]{3,})machine-card[\s\S]*?(?:^[ \t]*\1[ \t]*$|$(?![\s\S]))/gm, '')
            .replace(/<fact-cite>[^<]*<\/fact-cite>/g, '')
        const line = content.split('\n').find((text) => text.trim()) ?? ''
        return (
            // Strip leading list, quote and heading markers, then bold and code marks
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
        return (
            <Markdown className="space-y-1.5" components={reasoningComponents}>
                {activity.content}
            </Markdown>
        )
    }
}
