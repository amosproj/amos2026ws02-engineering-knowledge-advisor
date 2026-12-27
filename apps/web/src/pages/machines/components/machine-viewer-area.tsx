import { lazy, Suspense } from 'react'
import { Cancel01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

import { Button, Spinner } from '@components'

import { findCadFile } from '../models/machine-model'
import type { MachineView as MachineData } from '../query/machine-api'
import type { ViewInset } from '../utils/camera-rig'
import { createInsetStore, useInset, type InsetStore } from '../utils/inset-store'
import type { FrameRequest, ViewState } from './machine-viewer'
import { ViewerErrorBoundary } from './viewer-error-boundary'

const MachineViewer = lazy(() => import('./machine-viewer'))
const EMPTY_INSET_STORE = createInsetStore({ left: 0, right: 0, top: 0, bottom: 0 })

type ViewerAreaProps = {
    machine: MachineData
    inset: ViewInset
    view: ViewState
    hasSelection: boolean
    selectionPending: boolean
    frameRequest: FrameRequest | undefined
    onPick: (occurrenceIds: string[]) => void
    onMiss: () => void
}

type MachineViewerAreaProps = Omit<ViewerAreaProps, 'inset'> & {
    mode: 'panel' | 'viewport'
    insetStore?: InsetStore
    panelBoundsStore?: InsetStore
    isolatedName: string | undefined
    onExitIsolation: () => void
}

export function MachineViewerArea({
    isolatedName,
    onExitIsolation,
    mode,
    insetStore,
    panelBoundsStore,
    ...viewer
}: MachineViewerAreaProps) {
    const panelInset = useInset(panelBoundsStore ?? EMPTY_INSET_STORE)
    const cameraInset = useInset(insetStore ?? EMPTY_INSET_STORE)
    const inset = mode === 'viewport' ? cameraInset : EMPTY_INSET_STORE.get()
    return (
        <div
            className={
                mode === 'viewport'
                    ? 'fixed inset-x-0 top-12 bottom-0 border-t bg-linear-to-b from-neutral-100 to-neutral-300 dark:from-neutral-700 dark:to-neutral-900'
                    : 'pointer-events-auto absolute inset-y-0 bg-linear-to-b from-neutral-100 to-neutral-300 dark:from-neutral-700 dark:to-neutral-900'
            }
            style={
                mode === 'panel' ? { left: panelInset.left, right: panelInset.right } : undefined
            }
        >
            <ViewerArea {...viewer} inset={inset} />
            {isolatedName !== undefined ? (
                <IsolationBanner name={isolatedName} inset={inset} onExit={onExitIsolation} />
            ) : null}
        </div>
    )
}

function ViewerArea({ machine, inset, ...selection }: ViewerAreaProps) {
    const cadFile = findCadFile(machine)
    if (machine.status !== 'ready' || !cadFile) {
        return (
            <ViewerMessage inset={inset}>
                The 3D view appears once a CAD file is imported.
            </ViewerMessage>
        )
    }
    return (
        <ViewerErrorBoundary
            fallback={
                <ViewerMessage inset={inset}>The 3D view could not be displayed.</ViewerMessage>
            }
        >
            <Suspense
                fallback={
                    <ViewerMessage inset={inset}>
                        <Spinner />
                    </ViewerMessage>
                }
            >
                <MachineViewer fileId={cadFile['@id']} inset={inset} {...selection} />
            </Suspense>
        </ViewerErrorBoundary>
    )
}

type IsolationBannerProps = { name: string; inset: ViewInset; onExit: () => void }

function IsolationBanner({ name, inset, onExit }: IsolationBannerProps) {
    return (
        <div
            className="pointer-events-none absolute top-3 flex justify-center px-14"
            style={{ left: inset.left, right: inset.right }}
        >
            <div className="bg-card pointer-events-auto flex min-w-0 items-center gap-1 rounded-full border py-1 pr-1 pl-3 text-sm shadow-md">
                <span className="text-muted-foreground shrink-0">Isolated:</span>
                <span className="truncate" title={name}>
                    {name}
                </span>
                <Button
                    variant="ghost"
                    size="icon-xs"
                    className="rounded-full"
                    aria-label="Exit isolation"
                    onClick={onExit}
                >
                    <HugeiconsIcon icon={Cancel01Icon} strokeWidth={2} />
                </Button>
            </div>
        </div>
    )
}

function ViewerMessage({ inset, children }: { inset: ViewInset; children: React.ReactNode }) {
    return (
        <div
            className="text-muted-foreground absolute inset-y-0 flex items-center justify-center text-sm"
            style={{ left: inset.left, right: inset.right }}
        >
            {children}
        </div>
    )
}
