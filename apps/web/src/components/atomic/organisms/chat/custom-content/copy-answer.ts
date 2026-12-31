import { compiler, RuleType } from 'markdown-to-jsx/markdown'
import type { ChatActivity } from '../chat-model'
import { contentBlocks } from './registry'

const REMOVED = '\u0000'
const removedLine = new RegExp(`(?:\\n[ \\t>]*)*[ \\t>]*${REMOVED}`, 'g')

function inlineCode(text: string) {
    const longest = Math.max(0, ...(text.match(/`+/g) ?? []).map((run: string) => run.length))
    const fence = '`'.repeat(longest + 1)
    const pad = /^[ `]|[ `]$/.test(text) ? ' ' : ''
    return `${fence}${pad}${text}${pad}${fence}`
}

export function answerToCopy(answer: string, activities: ChatActivity[]) {
    return compiler(answer, {
        disableParsingRawHTML: true,
        forceBlock: true,
        renderRule(next, node, render) {
            if (node.type === RuleType.codeBlock && node.lang) {
                const block = contentBlocks.get(node.lang)
                if (block) return block.copy(node.text, activities) || REMOVED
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
