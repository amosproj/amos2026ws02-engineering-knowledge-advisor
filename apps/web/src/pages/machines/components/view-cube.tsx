import { useEffect, useRef } from 'react'
import { GizmoHelper, GizmoViewcube } from '@react-three/drei'
import { Canvas, useFrame, useThree, type ThreeEvent } from '@react-three/fiber'
import type { Camera, Vector3 } from 'three'

export type ViewCubeBridge = {
    camera?: Camera
    invalidate?: () => void
    lookFrom?: (direction: Vector3) => void
    pointerTarget?: HTMLElement
}

export function ViewCube({
    bridgeRef,
    dragged,
    rightInset,
}: {
    bridgeRef: React.RefObject<ViewCubeBridge>
    dragged: React.RefObject<boolean>
    rightInset: number
}) {
    const containerRef = useRef<HTMLDivElement>(null)

    useEffect(() => {
        const container = containerRef.current
        if (!container) return
        const forwardWheel = (event: WheelEvent) => {
            const target = bridgeRef.current.pointerTarget
            if (target && !target.dispatchEvent(new WheelEvent('wheel', event))) {
                event.preventDefault()
            }
        }
        container.addEventListener('wheel', forwardWheel, { passive: false })
        return () => container.removeEventListener('wheel', forwardWheel)
    }, [bridgeRef])

    const forwardPointer = (event: React.PointerEvent<HTMLDivElement>) => {
        bridgeRef.current.pointerTarget?.dispatchEvent(
            new PointerEvent(event.type, event.nativeEvent),
        )
    }

    return (
        <div
            ref={containerRef}
            className="absolute bottom-6 size-20"
            style={{ right: rightInset, touchAction: 'none' }}
            onPointerDownCapture={forwardPointer}
            onPointerCancelCapture={forwardPointer}
        >
            <Canvas flat frameloop="demand" dpr={[1, 2]}>
                <CubeScene bridgeRef={bridgeRef} dragged={dragged} />
            </Canvas>
        </div>
    )
}

function CubeScene({
    bridgeRef,
    dragged,
}: {
    bridgeRef: React.RefObject<ViewCubeBridge>
    dragged: React.RefObject<boolean>
}) {
    const invalidate = useThree((state) => state.invalidate)

    useEffect(() => {
        bridgeRef.current = { ...bridgeRef.current, invalidate }
        invalidate()
        return () => {
            if (bridgeRef.current.invalidate === invalidate) {
                bridgeRef.current = { ...bridgeRef.current, invalidate: undefined }
            }
        }
    }, [bridgeRef, invalidate])

    useFrame(({ camera }) => {
        if (!bridgeRef.current.camera) return
        camera.quaternion.copy(bridgeRef.current.camera.quaternion)
        camera.updateMatrix()
    }, -1)

    const lookFrom = (event: ThreeEvent<MouseEvent>) => {
        event.stopPropagation()
        if (dragged.current) return null
        const direction =
            event.object.position.lengthSq() > 0
                ? event.object.position.clone().normalize()
                : event.face?.normal.clone()
        if (direction) bridgeRef.current.lookFrom?.(direction)
        return null
    }

    return (
        <GizmoHelper alignment="center-center">
            <group scale={0.85}>
                <GizmoViewcube onClick={lookFrom} />
            </group>
        </GizmoHelper>
    )
}
