import { compiler, RuleType } from 'markdown-to-jsx/markdown'
import { z } from 'zod'

import { parseJson } from '../activities/activity-handler'
import type { ChatActivity } from '../chat-model'
import { parseMachineCard } from './machine-card'

const machinesSchema = z.object({
    machines: z.array(z.object({ id: z.string(), name: z.string().optional() })),
})

const REMOVED = '\u0000'
const removedLine = new RegExp(`(?:\\n[ \\t>]*)*[ \\t>]*${REMOVED}`, 'g')

function machineNames(activities: ChatActivity[]) {
    const names = new Map<string, string>()
    for (const activity of activities) {
        if (activity.type !== 'tool' || activity.name !== 'get_machines') continue
        if (!activity.result || activity.result.isError) continue
        const parsed = machinesSchema.safeParse(parseJson(activity.result.content))
        for (const machine of parsed.data?.machines ?? []) {
            if (machine.name) names.set(machine.id, machine.name)
        }
    }
    return names
}

function inlineCode(text: string) {
    const longest = Math.max(0, ...(text.match(/`+/g) ?? []).map((run: string) => run.length))
    const fence = '`'.repeat(longest + 1)
    const pad = /^[ `]|[ `]$/.test(text) ? ' ' : ''
    return `${fence}${pad}${text}${pad}${fence}`
}

export function answerToCopy(answer: string, activities: ChatActivity[]) {
    const names = machineNames(activities)
    return compiler(answer, {
        disableParsingRawHTML: true,
        forceBlock: true,
        renderRule(next, node, render) {
            if (node.type === RuleType.codeBlock && node.lang === 'machine-card') {
                const card = parseMachineCard(node.text)
                const name = card && names.get(card.id)
                const text = [name && `**${name}**`, card?.summary].filter(Boolean).join(': ')
                return text || REMOVED
            }
            if (node.type === RuleType.link && node.target?.startsWith('part:')) {
                return render(node.children)
            }
            if (node.type === RuleType.codeInline) return inlineCode(node.text)
            if (node.type === RuleType.text) {
                return node.text.replace(/[ \t]*<fact-cite>[^<]*<\/fact-cite>/g, '')
            }
            return next()
        },
    })
        .replace(removedLine, '')
        .trim()
}
