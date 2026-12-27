import {
    useEffect,
    useEffectEvent,
    useLayoutEffect,
    useMemo,
    useRef,
    useState,
    useSyncExternalStore,
} from 'react'
import { CameraControls, CameraControlsImpl } from '@react-three/drei'
import { useFrame, useThree, type ThreeEvent } from '@react-three/fiber'
import { Quaternion, type PerspectiveCamera, type Sphere } from 'three'

import { useSettings } from '@components'
import type { NavigationSpeed } from '@pages/settings/models/settings-model'

import { MOUSE_PROFILES, activeModifier, buttonActions } from '../models/mouse-profile-model'
import { CameraRig, type ViewInset } from '../utils/camera-rig'
import { CursorZoom } from '../utils/cursor-zoom'
import { trackDrag } from '../utils/drag-tracker'
import { setSketchColor, type Sketch } from '../utils/machine-sketch'
import type { SceneModel } from '../utils/scene-model'
import type { FrameRequest, ViewState } from './machine-viewer'
import type { ViewCubeBridge } from './view-cube'

const SPEED_FACTORS: Record<NavigationSpeed, number> = { slow: 0.5, normal: 1, fast: 2 }
const SKETCH_COLORS = { light: '#8f8f8f', dark: '#6e6e6e' }

function subscribeToTheme(onChange: () => void) {
    const observer = new MutationObserver(onChange)
    observer.observe(document.documentElement, { attributeFilter: ['class'] })
    return () => observer.disconnect()
}

const isDarkTheme = () => document.documentElement.classList.contains('dark')

type ViewerSceneProps = {
    model: SceneModel
    rotation: Quaternion
    sphere: Sphere
    inset: ViewInset
    resetCount: number
    view: ViewState
    frameRequest: FrameRequest | undefined
    sketch: Sketch | undefined
    dragged: React.RefObject<boolean>
    viewCubeRef: React.RefObject<ViewCubeBridge>
    onPick: (occurrenceIds: string[]) => void
    onMiss: () => void
}

export function ViewerScene({
    model,
    rotation,
    sphere,
    inset,
    resetCount,
    view,
    frameRequest,
    sketch,
    dragged,
    viewCubeRef,
    onPick,
    onMiss,
}: ViewerSceneProps) {
    const { settings } = useSettings()
    const profile = MOUSE_PROFILES[settings.mouseProfile]
    const speed = SPEED_FACTORS[settings.navigationSpeed]
    const controls = useRef<CameraControlsImpl>(null)
    const [rig, setRig] = useState<CameraRig>()
    const get = useThree((state) => state.get)
    const size = useThree((state) => state.size)
    const invalidate = useThree((state) => state.invalidate)
    const lastCubeRotation = useRef(new Quaternion())

    useLayoutEffect(() => {
        viewCubeRef.current = {
            ...viewCubeRef.current,
            camera: get().camera,
            pointerTarget: get().gl.domElement,
        }
        viewCubeRef.current.invalidate?.()
        return () => {
            viewCubeRef.current = {
                ...viewCubeRef.current,
                camera: undefined,
                pointerTarget: undefined,
            }
        }
    }, [get, viewCubeRef])

    useEffect(() => {
        viewCubeRef.current = {
            ...viewCubeRef.current,
            lookFrom: (direction) => rig?.lookFrom(direction),
        }
        return () => {
            viewCubeRef.current = { ...viewCubeRef.current, lookFrom: undefined }
        }
    }, [rig, viewCubeRef])

    useFrame(({ camera }) => {
        if (!camera.quaternion.equals(lastCubeRotation.current)) {
            lastCubeRotation.current.copy(camera.quaternion)
            viewCubeRef.current.invalidate?.()
        }
    })

    useLayoutEffect(() => {
        if (!controls.current) return
        const cameraRig = new CameraRig(controls.current, get().camera as PerspectiveCamera)
        setRig(cameraRig)
        return () => cameraRig.dispose()
    }, [get])

    useLayoutEffect(() => invalidate(), [inset.right, inset.bottom, invalidate])

    useEffect(() => rig?.fitToModel(sphere), [rig, sphere])

    useLayoutEffect(() => rig?.recenter(inset, size), [rig, inset, size])

    useLayoutEffect(() => {
        if (!rig) return
        const { gl, scene, camera } = get()
        controls.current?.update(0)
        gl.render(scene, camera)
    }, [rig, size, get])

    useEffect(() => rig?.setPanSpeed(speed), [rig, speed])

    useEffect(() => trackDrag(get().gl.domElement, dragged), [get, dragged])

    useEffect(() => {
        if (!controls.current || !settings.zoomToCursor) return
        const { camera, gl } = get()
        const zoom = new CursorZoom(
            controls.current,
            camera as PerspectiveCamera,
            gl.domElement,
            invalidate,
        )
        return () => zoom.dispose()
    }, [get, invalidate, settings.zoomToCursor])

    useEffect(() => {
        if (!rig) return
        const element = get().gl.domElement
        const applyModifier = (event?: KeyboardEvent | PointerEvent) =>
            rig.setMouseActions(buttonActions(profile, event ? activeModifier(event) : 'plain'))
        const releaseModifiers = () => applyModifier()

        applyModifier()
        window.addEventListener('keydown', applyModifier)
        window.addEventListener('keyup', applyModifier)
        window.addEventListener('blur', releaseModifiers)
        document.addEventListener('visibilitychange', releaseModifiers)
        // Capture phase runs before camera-controls reads the buttons on pointerdown
        element.addEventListener('pointerdown', applyModifier, { capture: true })
        return () => {
            window.removeEventListener('keydown', applyModifier)
            window.removeEventListener('keyup', applyModifier)
            window.removeEventListener('blur', releaseModifiers)
            document.removeEventListener('visibilitychange', releaseModifiers)
            element.removeEventListener('pointerdown', applyModifier, { capture: true })
        }
    }, [get, rig, profile])

    const shown = useMemo(
        () => model.shownMask(view.hidden, view.isolated),
        [model, view.hidden, view.isolated],
    )

    useLayoutEffect(() => {
        model.applyView(shown, view.selected, sketch)
        invalidate()
    }, [model, shown, view.selected, sketch, invalidate])

    const dark = useSyncExternalStore(subscribeToTheme, isDarkTheme)

    useEffect(() => {
        if (!sketch) return
        setSketchColor(sketch, SKETCH_COLORS[dark ? 'dark' : 'light'])
        invalidate()
    }, [sketch, dark, invalidate])

    const resetView = useEffectEvent((transition: boolean) => {
        rig?.reset(sphere, inset, size, transition)
    })

    useEffect(() => {
        resetView(false)
    }, [rig, sphere])

    useEffect(() => {
        if (resetCount > 0) resetView(true)
    }, [resetCount])

    const frameParts = useEffectEvent((targets: string[]) => {
        const bounds = model.partsBounds(targets)
        if (bounds) rig?.frame(bounds, inset, size)
    })

    const readLayout = useEffectEvent(() => ({ inset, size }))

    useEffect(() => {
        if (!frameRequest || !rig) return

        let previous: ReturnType<typeof readLayout>
        const waitForStableLayout = () => {
            const current = readLayout()
            const stable =
                previous !== undefined &&
                current.size.width === previous.size.width &&
                current.size.height === previous.size.height &&
                current.inset.left === previous.inset.left &&
                current.inset.right === previous.inset.right &&
                current.inset.top === previous.inset.top &&
                current.inset.bottom === previous.inset.bottom

            if (stable) {
                frameParts(frameRequest.targets)
                frameRequest.onComplete()
                return
            }

            previous = current
            frame = requestAnimationFrame(waitForStableLayout)
        }

        let frame = requestAnimationFrame(waitForStableLayout)
        return () => cancelAnimationFrame(frame)
    }, [frameRequest, rig])

    const pickPart = (event: ThreeEvent<MouseEvent>) => {
        event.stopPropagation()
        if (dragged.current) return
        const path = model.pickedPath(event.intersections, shown)
        if (path) onPick(path)
        else onMiss()
    }

    return (
        <>
            <group quaternion={rotation}>
                <primitive object={model.scene} onClick={pickPart} />
                {sketch ? <primitive object={sketch.lines} /> : null}
            </group>
            <CameraControls
                ref={controls}
                makeDefault
                azimuthRotateSpeed={speed}
                polarRotateSpeed={speed}
                dollySpeed={settings.invertZoom ? -speed : speed}
            />
        </>
    )
}
