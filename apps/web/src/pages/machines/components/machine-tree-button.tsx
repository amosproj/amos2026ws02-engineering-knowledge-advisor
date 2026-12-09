import { HierarchyIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

import { Button } from '@components'

export function MachineTreeButton({
    ref,
    onClick,
}: {
    ref: React.Ref<HTMLButtonElement>
    onClick: () => void
}) {
    return (
        <Button
            ref={ref}
            variant="outline"
            size="icon"
            aria-label="Show the assembly tree"
            className="pointer-events-auto absolute top-3 left-3 rounded-full shadow-md"
            onClick={onClick}
        >
            <HugeiconsIcon icon={HierarchyIcon} strokeWidth={2} />
        </Button>
    )
}
