import { cn } from 'cn'

const SIZES = {
    sm: 'size-3.5 gap-px',
    md: 'size-4 gap-0.5',
}

const DOTS = Array.from({ length: 9 }, (_, index) => Math.floor(index / 3) + (index % 3))

function DotMatrix({
    size = 'md',
    className,
    ...props
}: React.ComponentProps<'span'> & { size?: keyof typeof SIZES }) {
    return (
        <span
            data-slot="dot-matrix"
            role="status"
            aria-label="Loading"
            className={cn('inline-grid shrink-0 grid-cols-3', SIZES[size], className)}
            {...props}
        >
            {DOTS.map((step, index) => (
                <span
                    key={index}
                    style={{ animationDelay: `${step * 120}ms` }}
                    className={cn(
                        'rounded-full bg-current',
                        'animate-dot-matrix motion-reduce:animate-none motion-reduce:opacity-50',
                    )}
                />
            ))}
        </span>
    )
}

export { DotMatrix }
