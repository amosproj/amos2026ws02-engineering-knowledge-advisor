import { cn } from 'cn'

import { Badge } from '@components'

import type { FileStatus } from '../query/machine-api'
import type { ImportItem } from './cad-file-import-context'

export const STATUS_BADGE_WIDTH = 'w-32'

const statusStyles: Record<FileStatus, string> = {
    empty: 'bg-muted text-muted-foreground',
    uploading: 'bg-secondary text-secondary-foreground',
    queued: 'bg-secondary text-secondary-foreground',
    processing: 'hazard-stripes animate-hazard text-hazard-foreground motion-reduce:animate-none',
    ready: 'bg-success/15 text-success',
    failed: 'bg-destructive/10 text-destructive dark:bg-destructive/20',
}

const statusLabels: Record<FileStatus, string> = {
    empty: 'No file',
    // Uploading on the server but not from this tab
    uploading: 'Interrupted',
    queued: 'Queued',
    processing: 'Processing',
    ready: 'Ready',
    failed: 'Failed',
}

type StatusBadgeProps = {
    status: FileStatus
    queuePosition?: number | null
    importItem?: ImportItem
    children?: React.ReactNode
}

export function StatusBadge({ status, queuePosition, importItem, children }: StatusBadgeProps) {
    if (importItem?.phase === 'uploading') {
        return (
            <Badge className={cn(STATUS_BADGE_WIDTH, 'tabular-nums', statusStyles.uploading)}>
                Uploading {importItem.percent} %
            </Badge>
        )
    }
    if (importItem?.phase === 'processing' && (status === 'empty' || status === 'uploading')) {
        return (
            <Badge className={cn(STATUS_BADGE_WIDTH, statusStyles.uploading)}>
                Finishing upload
            </Badge>
        )
    }
    return (
        <Badge className={cn(STATUS_BADGE_WIDTH, statusStyles[status])}>
            {statusLabels[status]}
            {status === 'queued' && queuePosition ? ` #${queuePosition}` : null}
            {children}
        </Badge>
    )
}
