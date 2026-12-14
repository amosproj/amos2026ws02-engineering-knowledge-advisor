import { useLayoutEffect, useRef, type ReactNode } from 'react'
import { ArrowUp02Icon, Delete02Icon, RepeatIcon, SquareIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { cn } from 'cn'

import { Button } from '../../atoms/button'
import { Spinner } from '../../atoms/spinner'
import { Bubble, BubbleContent, BubbleGroup } from '../../molecules/bubble'
import {
    InputGroup,
    InputGroupAddon,
    InputGroupButton,
    InputGroupTextarea,
} from '../../molecules/input-group'
import { ConfirmationPopup } from '../confirmation-popup'
import { Markdown } from '../markdown'
import type { ChatTurn } from './chat-model'
import { ChatModelSelect } from './chat-model-select'
import type { UseChatResult } from './use-chat'

type ChatProps = {
    chat: UseChatResult
    label: string
    placeholder?: string
    emptyState?: ReactNode
    className?: string
    textareaRef?: React.Ref<HTMLTextAreaElement>
}

export function Chat({
    chat,
    label,
    placeholder = 'Write a message…',
    emptyState,
    className,
    textareaRef,
}: ChatProps) {
    const { turns, draft } = chat.conversation
    const logRef = useRef<HTMLDivElement>(null)
    const last = turns.at(-1)

    useLayoutEffect(() => {
        const log = logRef.current
        if (log) log.scrollTop = log.scrollHeight
    }, [turns.length, last?.status])

    return (
        <div className={cn('flex min-h-0 flex-1 flex-col', className)}>
            <div
                ref={logRef}
                role="log"
                aria-label={label}
                className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-3"
            >
                {turns.length === 0 ? (
                    <div className="text-muted-foreground flex min-h-full items-center justify-center p-4 text-center text-sm text-balance wrap-anywhere">
                        {emptyState}
                    </div>
                ) : (
                    <BubbleGroup>
                        {turns.map((turn) => (
                            <Turn
                                key={turn.id}
                                turn={turn}
                                retry={
                                    turn === last &&
                                    turn.status !== 'pending' &&
                                    turn.status !== 'completed' ? (
                                        <Button
                                            variant="outline"
                                            size="xs"
                                            disabled={!chat.canRetry}
                                            onClick={chat.retry}
                                        >
                                            <HugeiconsIcon
                                                icon={RepeatIcon}
                                                strokeWidth={2}
                                                data-icon="inline-start"
                                            />
                                            Retry
                                        </Button>
                                    ) : null
                                }
                            />
                        ))}
                    </BubbleGroup>
                )}
            </div>
            <form
                className="shrink-0 p-3 pt-0"
                onSubmit={(event) => {
                    event.preventDefault()
                    chat.send()
                }}
            >
                <InputGroup className="rounded-3xl">
                    <InputGroupTextarea
                        ref={textareaRef}
                        aria-label="Message"
                        placeholder={placeholder}
                        value={draft}
                        maxLength={chat.maxLength}
                        className="max-h-48 min-h-14 px-4 pt-3.5 pb-0"
                        onChange={(event) => chat.setDraft(event.target.value)}
                        onKeyDown={(event) => {
                            if (event.key !== 'Enter' || event.shiftKey) return
                            if (event.nativeEvent.isComposing || event.keyCode === 229) return
                            event.preventDefault()
                            chat.send()
                        }}
                    />
                    <InputGroupAddon align="block-end" className="gap-1 px-2.5 pb-2.5">
                        <ChatModelSelect chat={chat} />
                        <ConfirmationPopup
                            title="Clear the conversation?"
                            description="All messages and the unsent text of this chat will be removed."
                            confirmLabel="Clear"
                            onConfirm={chat.clear}
                        >
                            <InputGroupButton
                                size="icon-sm"
                                className="rounded-full"
                                aria-label="Clear conversation"
                                title="Clear conversation"
                                disabled={chat.isPending || (turns.length === 0 && !draft)}
                            >
                                <HugeiconsIcon icon={Delete02Icon} strokeWidth={2} />
                            </InputGroupButton>
                        </ConfirmationPopup>
                        <div className="flex-1" />
                        {chat.isPending ? (
                            <InputGroupButton
                                key="stop"
                                variant="default"
                                size="icon-sm"
                                className="rounded-full"
                                aria-label="Stop generating"
                                title="Stop generating"
                                onClick={chat.cancel}
                            >
                                <HugeiconsIcon icon={SquareIcon} strokeWidth={2} />
                            </InputGroupButton>
                        ) : (
                            <InputGroupButton
                                key="send"
                                type="submit"
                                variant="default"
                                size="icon-sm"
                                className="rounded-full"
                                aria-label="Send"
                                disabled={!chat.canSend}
                            >
                                <HugeiconsIcon icon={ArrowUp02Icon} strokeWidth={2} />
                            </InputGroupButton>
                        )}
                    </InputGroupAddon>
                </InputGroup>
            </form>
        </div>
    )
}

const STOPPED_MESSAGES: Partial<Record<ChatTurn['status'], string>> = {
    cancelled: 'Stopped.',
    interrupted: 'The connection was interrupted.',
}

function Turn({ turn, retry }: { turn: ChatTurn; retry: ReactNode }) {
    const notice = turn.status === 'failed' ? turn.error?.message : STOPPED_MESSAGES[turn.status]
    return (
        <>
            <Bubble align="end">
                <BubbleContent className="wrap-anywhere whitespace-pre-wrap">
                    <span className="sr-only">You: </span>
                    {turn.question}
                </BubbleContent>
            </Bubble>
            <div className="grid max-w-[80%] min-w-0 gap-2 self-start py-2.5 text-sm">
                <span className="sr-only">Assistant: </span>
                {turn.answer.trim() ? <Markdown>{turn.answer}</Markdown> : null}
                {turn.status === 'pending' ? (
                    <p className="text-muted-foreground flex items-center gap-2">
                        <Spinner aria-hidden />
                        Generating the answer…
                    </p>
                ) : null}
                {notice ? (
                    <p
                        className={cn(
                            'wrap-anywhere',
                            turn.status === 'cancelled'
                                ? 'text-muted-foreground'
                                : 'text-destructive',
                        )}
                    >
                        {notice}
                    </p>
                ) : null}
                {retry ? <div>{retry}</div> : null}
            </div>
        </>
    )
}
