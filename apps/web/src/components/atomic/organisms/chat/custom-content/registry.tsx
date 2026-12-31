import type { ReactNode } from 'react'
import type { ChatActivity } from '../chat-model'
import type { MarkdownComponents } from '../../markdown'
import { Citations } from './citation'
import { copyMachineCard, MachineCardBlock } from './machine-card'
import { PartLink } from './part-link'

const hidden = () => null

type ContentBlock = {
    render: (code: string) => ReactNode
    copy: (code: string, activities: ChatActivity[]) => string
}

export const contentBlocks = new Map<string, ContentBlock>([
    ['machine-card', { render: (code) => <MachineCardBlock code={code} />, copy: copyMachineCard }],
])

export const answerComponents: MarkdownComponents = {
    blocks: Object.fromEntries([...contentBlocks].map(([name, block]) => [name, block.render])),
    tags: { 'fact-cite': (content) => <Citations content={content} /> },
    links: { part: (id, label) => (id ? <PartLink id={id}>{label}</PartLink> : label) },
}

export const reasoningComponents: MarkdownComponents = {
    blocks: Object.fromEntries([...contentBlocks.keys()].map((name) => [name, hidden])),
    tags: { 'fact-cite': hidden },
}
