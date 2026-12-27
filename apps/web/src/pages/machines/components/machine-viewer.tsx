import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Canvas } from '@react-three/fiber'

import { Button, Spinner, toast, useSettings } from '@components'

import { errorCode, errorMessage } from '../models/machine-errors'
import { cadFileQuery, updateUpload, type UpAxis } from '../query/machine-api'
import type { ViewInset } from '../utils/camera-rig'
import { buildSketch, disposeSketch, type Sketch } from '../utils/machine-sketch'
import { SceneModel } from '../utils/scene-model'
import { UP_AXIS_ROTATIONS } from '../utils/up-axis'
import { UpAxisSettings } from './up-axis-settings'
import { ViewCube, type ViewCubeBridge } from './view-cube'
import { ViewerLighting } from './viewer-lighting'
import { ViewerScene } from './viewer-scene'
import { ViewerToolbar } from './viewer-toolbar'

const FOV = 45

export type ViewState = {
    selected: string[]
    hidden: string[]
    isolated: string[] | undefined
}

/** ``sequence`` repeats a request for the same parts. */
export type FrameRequest = { targets: string[]; sequence: number }

type MachineViewerProps = {
    fileId: string
    inset: ViewInset
    view: ViewState
    hasSelection: boolean
    selectionPending: boolean
    frameRequest: FrameRequest | undefined
    onPick: (occurrenceIds: string[]) => void
    onMiss: () => void
}

export default function MachineViewer({
    fileId,
    inset,
    view,
    hasSelection,
    selectionPending,
    frameRequest,
    onPick,
    onMiss,
}: MachineViewerProps) {
    const model = useQuery({
        queryKey: ['models', fileId],
        queryFn: ({ signal }) => SceneModel.load(fileId, signal),
        staleTime: Infinity,
        gcTime: 0,
    })
    const cadFile = useQuery(cadFileQuery(fileId))
    const saveUpAxis = useMutation({
        scope: { id: `up-axis-${fileId}` }, // Saves of the same file run one after the other, the last choice wins
        mutationFn: (upAxis: UpAxis) => updateUpload({ params: { id: fileId }, body: { upAxis } }),
        meta: { invalidates: [cadFileQuery(fileId).queryKey] },
        onError: (error) =>
            toast.add({
                type: 'error',
                title: 'Up axis not saved',
                description: errorMessage(error),
            }),
    })

    const savedUpAxis = cadFile.data?.upload?.upAxis
    const upAxis = saveUpAxis.isPending ? saveUpAxis.variables : (savedUpAxis ?? 'Z')
    const rotation = UP_AXIS_ROTATIONS[upAxis]
    const [resetCount, setResetCount] = useState(0)
    const [settingsOpen, setSettingsOpen] = useState(false)
    const dragged = useRef(false)
    const viewCubeRef = useRef<ViewCubeBridge>({})
    const data = model.data
    const { settings } = useSettings()
    const modelSphere = data?.sphere
    const sphere = useMemo(() => {
        const rotated = modelSphere?.clone()
        rotated?.center.applyQuaternion(rotation)
        return rotated
    }, [modelSphere, rotation])
    const sketching = settings.selectionStyle === 'sketch'
    const [built, setBuilt] = useState<{ model: SceneModel; sketch: Sketch }>()
    const [sketchFailure, setSketchFailure] = useState<{ model: SceneModel; error: unknown }>()
    const [restoringSelection, setRestoringSelection] = useState(hasSelection)
    // Releases the edges of a replaced model, the dispose effect below runs on the change
    if (built && built.model !== data) setBuilt(undefined)
    const sketch = sketching && built?.model === data ? built?.sketch : undefined
    const restoreReady =
        !selectionPending && (!sketching || view.selected.length === 0 || sketch !== undefined)
    if (restoringSelection && data && restoreReady) setRestoringSelection(false)

    useEffect(() => {
        if (!data) return
        return () => data.dispose()
    }, [data])

    useEffect(() => {
        if (!data?.sphere || !sketching || built?.model === data || sketchFailure?.model === data)
            return
        const controller = new AbortController()
        buildSketch(data.scene, data.meshes, controller.signal)
            .then((result) => setBuilt({ model: data, sketch: result }))
            .catch((error: unknown) => {
                if (controller.signal.aborted) return
                setSketchFailure({ model: data, error })
                toast.add({
                    type: 'error',
                    title: 'Selection wireframe could not be prepared',
                    description: errorMessage(error),
                })
            })
        return () => controller.abort()
    }, [data, sketching, built, sketchFailure])

    useEffect(() => {
        if (!built) return
        return () => disposeSketch(built.sketch)
    }, [built])

    if (model.isPending || (cadFile.isPending && !model.isError)) {
        return (
            <Overlay inset={inset}>
                <Spinner />
            </Overlay>
        )
    }
    if (model.isError) {
        return errorCode(model.error) === 'model_unavailable' ? (
            <Overlay inset={inset}>No 3D model for this CAD file.</Overlay>
        ) : (
            <Overlay inset={inset}>
                <p>The 3D model could not be loaded.</p>
                <Button variant="outline" size="sm" onClick={() => void model.refetch()}>
                    Try again
                </Button>
            </Overlay>
        )
    }
    if (!sphere) {
        return <Overlay inset={inset}>The 3D model is empty.</Overlay>
    }
    if (restoringSelection && !restoreReady) {
        return (
            <Overlay inset={inset}>
                {sketchFailure?.model === data && !selectionPending ? (
                    <>
                        <p>The selection wireframe could not be prepared.</p>
                        <Button
                            variant="outline"
                            size="sm"
                            onClick={() => setSketchFailure(undefined)}
                        >
                            Try again
                        </Button>
                    </>
                ) : (
                    <Spinner />
                )}
            </Overlay>
        )
    }

    return (
        <>
            {/* Keep the old-sized canvas centered until the renderer catches up with a resize. */}
            <Canvas
                className="[&>div]:flex [&>div]:items-center [&>div]:justify-center [&>div>canvas]:shrink-0"
                flat
                frameloop="demand"
                dpr={[1, 2]}
                camera={{ fov: FOV }}
                onPointerMissed={(event) => {
                    if (event.type === 'click' && !dragged.current) onMiss()
                }}
            >
                <ViewerLighting />
                <ViewerScene
                    model={model.data}
                    rotation={rotation}
                    sphere={sphere}
                    inset={inset}
                    resetCount={resetCount}
                    view={view}
                    frameRequest={frameRequest}
                    sketch={sketch}
                    dragged={dragged}
                    viewCubeRef={viewCubeRef}
                    onPick={onPick}
                    onMiss={onMiss}
                />
            </Canvas>
            {settings.showViewCube ? (
                <ViewCube bridgeRef={viewCubeRef} dragged={dragged} rightInset={inset.right} />
            ) : null}
            <ViewerToolbar
                rightInset={inset.right}
                modelSettings={
                    <UpAxisSettings
                        value={upAxis}
                        disabled={!savedUpAxis || saveUpAxis.isPending}
                        onChange={(axis) => saveUpAxis.mutate(axis)}
                    />
                }
                settingsOpen={settingsOpen}
                onSettingsOpenChange={setSettingsOpen}
                onReset={() => setResetCount((count) => count + 1)}
            />
        </>
    )
}

function Overlay({ inset, children }: { inset: ViewInset; children: React.ReactNode }) {
    return (
        <div
            className="text-muted-foreground absolute inset-y-0 flex flex-col items-center justify-center gap-2 text-sm"
            style={{ left: inset.left, right: inset.right }}
        >
            {children}
        </div>
    )
}
