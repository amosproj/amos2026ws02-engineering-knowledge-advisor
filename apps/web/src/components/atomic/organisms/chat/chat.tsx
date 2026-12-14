import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowUp02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { cn } from 'cn'

import { Markdown } from '../markdown'
import { Bubble, BubbleContent, BubbleGroup } from '../../molecules/bubble'
import {
    InputGroup,
    InputGroupAddon,
    InputGroupButton,
    InputGroupTextarea,
} from '../../molecules/input-group'

export type ChatMessage = {
    id: string
    role: 'user' | 'assistant'
    content: string
}

type ChatProps = {
    messages: ChatMessage[]
    onSend: (content: string) => void
    label: string
    placeholder?: string
    emptyState?: ReactNode
    className?: string
}

export function Chat({
    messages,
    onSend,
    label,
    placeholder = 'Write a message…',
    emptyState,
    className,
}: ChatProps) {
    const [draft, setDraft] = useState('')
    const logRef = useRef<HTMLDivElement>(null)
    const content = draft.trim()

    useLayoutEffect(() => {
        const log = logRef.current
        if (log) log.scrollTop = log.scrollHeight
    }, [messages.length])

    const send = () => {
        if (!content) return
        onSend(content)
        setDraft('')
    }

    return (
        <div className={cn('flex min-h-0 flex-1 flex-col', className)}>
            <div
                ref={logRef}
                role="log"
                aria-label={label}
                className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-3"
            >
                {messages.length === 0 ? (
                    <div className="text-muted-foreground flex min-h-full items-center justify-center p-4 text-center text-sm text-balance wrap-anywhere">
                        {emptyState}
                    </div>
                ) : (
                    <BubbleGroup>
                        {messages.map((message) =>
                            message.role === 'user' ? (
                                <Bubble key={message.id} align="end">
                                    <BubbleContent className="wrap-anywhere whitespace-pre-wrap">
                                        <span className="sr-only">You: </span>
                                        {message.content}
                                    </BubbleContent>
                                </Bubble>
                            ) : (
                                <div
                                    key={message.id}
                                    className="max-w-[80%] min-w-0 self-start py-2.5 text-sm"
                                >
                                    <span className="sr-only">Assistant: </span>
                                    <Markdown>{message.content}</Markdown>
                                </div>
                            ),
                        )}
                    </BubbleGroup>
                )}
            </div>
            <form
                className="shrink-0 p-3 pt-0"
                onSubmit={(event) => {
                    event.preventDefault()
                    send()
                }}
            >
                <InputGroup className="rounded-3xl">
                    <InputGroupTextarea
                        aria-label="Message"
                        placeholder={placeholder}
                        value={draft}
                        className="max-h-48 min-h-14 px-4 pt-3.5 pb-0"
                        onChange={(event) => setDraft(event.target.value)}
                        onKeyDown={(event) => {
                            if (event.key !== 'Enter' || event.shiftKey) return
                            if (event.nativeEvent.isComposing || event.keyCode === 229) return
                            event.preventDefault()
                            send()
                        }}
                    />
                    <InputGroupAddon align="block-end" className="justify-end px-2.5 pb-2.5">
                        <InputGroupButton
                            type="submit"
                            variant="default"
                            size="icon-sm"
                            className="rounded-full"
                            aria-label="Send"
                            disabled={!content}
                        >
                            <HugeiconsIcon icon={ArrowUp02Icon} strokeWidth={2} />
                        </InputGroupButton>
                    </InputGroupAddon>
                </InputGroup>
            </form>
        </div>
    )
}
