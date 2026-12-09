import { AiChat02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@components'

export function MachineAssistant() {
    return (
        <Empty className="p-6">
            <EmptyHeader>
                <EmptyMedia variant="icon">
                    <HugeiconsIcon icon={AiChat02Icon} strokeWidth={2} />
                </EmptyMedia>
                <EmptyTitle>Assistant</EmptyTitle>
                <EmptyDescription>
                    The assistant is coming soon. Select a part to see its details.
                </EmptyDescription>
            </EmptyHeader>
        </Empty>
    )
}
