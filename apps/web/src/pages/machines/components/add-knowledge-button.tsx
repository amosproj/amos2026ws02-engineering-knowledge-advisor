import { Add01Icon, ArrowDown01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

import {
    Button,
    ButtonGroup,
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuGroup,
    DropdownMenuItem,
    DropdownMenuLabel,
    DropdownMenuTrigger,
} from '@components'

import type { Topic } from '../models/knowledge-model'

type AddKnowledgeButtonProps = {
    topics: Topic[]
    onAdd: (topic?: Topic) => void
}

export function AddKnowledgeButton({ topics, onAdd }: AddKnowledgeButtonProps) {
    return (
        <ButtonGroup aria-label="Add knowledge">
            <Button variant="outline" size="sm" aria-label="Add knowledge" onClick={() => onAdd()}>
                <HugeiconsIcon icon={Add01Icon} strokeWidth={2} data-icon="inline-start" />
                Add
            </Button>
            {topics.length > 0 ? (
                <DropdownMenu>
                    <DropdownMenuTrigger
                        render={<Button variant="outline" size="sm" className="group" />}
                    >
                        From topic
                        <HugeiconsIcon
                            icon={ArrowDown01Icon}
                            strokeWidth={2}
                            data-icon="inline-end"
                            className="transition-transform group-data-popup-open:rotate-180"
                        />
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end" className="min-w-56">
                        <DropdownMenuGroup>
                            <DropdownMenuLabel>Suggested topics</DropdownMenuLabel>
                            {topics.map((topic) => (
                                <DropdownMenuItem key={topic.name} onClick={() => onAdd(topic)}>
                                    {topic.name}
                                </DropdownMenuItem>
                            ))}
                        </DropdownMenuGroup>
                    </DropdownMenuContent>
                </DropdownMenu>
            ) : null}
        </ButtonGroup>
    )
}
