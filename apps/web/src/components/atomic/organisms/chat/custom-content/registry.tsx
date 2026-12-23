import type { MarkdownComponents } from '../../markdown'
import { MachineCardBlock } from './machine-card'

const hidden = () => null

export const answerComponents: MarkdownComponents = {
    blocks: { 'machine-card': (code) => <MachineCardBlock code={code} /> },
    tags: { 'fact-cite': hidden },
}

export const reasoningComponents: MarkdownComponents = {
    blocks: { 'machine-card': hidden },
    tags: { 'fact-cite': hidden },
}
