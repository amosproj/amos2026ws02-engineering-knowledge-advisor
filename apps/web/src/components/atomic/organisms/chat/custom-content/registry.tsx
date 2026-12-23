import type { MarkdownComponents } from '../../markdown'
import { MachineCardBlock } from './machine-card'
import { PartLink } from './part-link'

const hidden = () => null

export const answerComponents: MarkdownComponents = {
    blocks: { 'machine-card': (code) => <MachineCardBlock code={code} /> },
    tags: { 'fact-cite': hidden },
    links: { part: (id, label) => (id ? <PartLink id={id}>{label}</PartLink> : label) },
}

export const reasoningComponents: MarkdownComponents = {
    blocks: { 'machine-card': hidden },
    tags: { 'fact-cite': hidden },
}
