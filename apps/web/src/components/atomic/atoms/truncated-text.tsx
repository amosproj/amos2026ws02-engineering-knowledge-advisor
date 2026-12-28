import { cn } from 'cn'

function truncateMiddle(text: string, edge: number) {
    const characters = [...text]
    if (characters.length <= edge * 2 + 2) return text
    return `${characters.slice(0, edge).join('')}…${characters.slice(-edge).join('')}`
}

function TruncatedText({
    text,
    edge,
    className,
    ...props
}: Omit<React.ComponentProps<'span'>, 'children'> & { text: string; edge: number }) {
    return (
        <span
            data-slot="truncated-text"
            title={text}
            className={cn('whitespace-nowrap', className)}
            {...props}
        >
            {truncateMiddle(text, edge)}
        </span>
    )
}

export { TruncatedText, truncateMiddle }
