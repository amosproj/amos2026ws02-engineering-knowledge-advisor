import { useCallback, type ReactElement } from 'react'
import { ScrollArea as ScrollAreaPrimitive } from '@base-ui/react/scroll-area'
import { cn } from 'cn'

type ScrollAreaProps = ScrollAreaPrimitive.Root.Props & {
    orientation?: 'vertical' | 'horizontal'
    scrollbarClassName?: string
    viewportRender?: ReactElement
}

const LINE_HEIGHT = 16

function ScrollArea({
    className,
    children,
    orientation = 'vertical',
    scrollbarClassName,
    viewportRender,
    ...props
}: ScrollAreaProps) {
    const horizontal = orientation === 'horizontal'

    const viewportRef = useCallback(
        (viewport: HTMLDivElement | null) => {
            if (!viewport || !horizontal) return
            const onWheel = (event: WheelEvent) => {
                if (Math.abs(event.deltaY) <= Math.abs(event.deltaX)) return
                if (viewport.scrollWidth <= viewport.clientWidth) return
                event.preventDefault()
                const lines = event.deltaMode === WheelEvent.DOM_DELTA_LINE
                viewport.scrollLeft += lines ? event.deltaY * LINE_HEIGHT : event.deltaY
            }
            viewport.addEventListener('wheel', onWheel, { passive: false })
            return () => viewport.removeEventListener('wheel', onWheel)
        },
        [horizontal],
    )

    return (
        <ScrollAreaPrimitive.Root
            data-slot="scroll-area"
            className={cn('relative', className)}
            {...props}
        >
            <ScrollAreaPrimitive.Viewport
                ref={viewportRef}
                render={viewportRender}
                data-slot="scroll-area-viewport"
                className={
                    viewportRender
                        ? undefined
                        : 'focus-visible:ring-ring/50 size-full rounded-[inherit] transition-[color,box-shadow] outline-none focus-visible:ring-[3px] focus-visible:outline-1'
                }
            >
                {viewportRender ? null : children}
            </ScrollAreaPrimitive.Viewport>
            <ScrollBar
                orientation={orientation}
                className={cn(
                    horizontal &&
                        'opacity-0 transition-opacity data-horizontal:h-1.5 data-hovering:opacity-100 data-scrolling:opacity-100',
                    scrollbarClassName,
                )}
            />
            <ScrollAreaPrimitive.Corner />
        </ScrollAreaPrimitive.Root>
    )
}

function ScrollBar({
    className,
    orientation = 'vertical',
    ...props
}: ScrollAreaPrimitive.Scrollbar.Props) {
    return (
        <ScrollAreaPrimitive.Scrollbar
            data-slot="scroll-area-scrollbar"
            data-orientation={orientation}
            orientation={orientation}
            className={cn(
                'flex touch-none p-px transition-colors select-none data-horizontal:h-2.5 data-horizontal:flex-col data-horizontal:border-t data-horizontal:border-t-transparent data-vertical:h-full data-vertical:w-2.5 data-vertical:border-l data-vertical:border-l-transparent',
                className,
            )}
            {...props}
        >
            <ScrollAreaPrimitive.Thumb
                data-slot="scroll-area-thumb"
                className="bg-scrollbar relative flex-1 rounded-full"
            />
        </ScrollAreaPrimitive.Scrollbar>
    )
}

export { ScrollArea, ScrollBar }
