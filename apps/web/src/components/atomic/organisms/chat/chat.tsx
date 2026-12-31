import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import {
    Alert02Icon,
    ArrowUp02Icon,
    Delete02Icon,
    RepeatIcon,
    SquareIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { cn } from 'cn'

import { Button } from '../../atoms/button'
import { CopyButton } from '../../atoms/copy-button'
import { Spinner } from '../../atoms/spinner'
import { Alert, AlertDescription, AlertTitle } from '../../molecules/alert'
import { Bubble, BubbleContent, BubbleGroup } from '../../molecules/bubble'
import { ScrollArea } from '../../molecules/scroll-area'
import {
    InputGroup,
    InputGroupAddon,
    InputGroupButton,
    InputGroupTextarea,
} from '../../molecules/input-group'
import { ConfirmationPopup } from '../confirmation-popup'
import { Markdown } from '../markdown'
import { ChatActivities } from './activities/chat-activities'
import { visibleActivities } from './activities/registry'
import { CitationContext } from './custom-content/citation'
import { useCitationNumbers } from './custom-content/citations'
import { answerToCopy } from './custom-content/copy-answer'
import { ChatAnswerContext, useChatAnswer } from './custom-content/answer-context'
import { answerComponents } from './custom-content/registry'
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
    const atBottomRef = useRef(true)
    const composingRef = useRef(false)
    const last = turns.at(-1)
    const lastIdRef = useRef(last?.id)

    useLayoutEffect(() => {
        const log = logRef.current
        const sent = last?.id !== lastIdRef.current && last?.status === 'pending'
        lastIdRef.current = last?.id
        if (sent) atBottomRef.current = true
        if (log && atBottomRef.current) log.scrollTop = log.scrollHeight
    }, [turns, last])

    return (
        <div className={cn('flex min-h-0 flex-1 flex-col', className)}>
            <div
                ref={logRef}
                role="log"
                aria-label={label}
                className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-3"
                onScroll={(event) => {
                    const log = event.currentTarget
                    atBottomRef.current =
                        log.scrollHeight - log.scrollTop - log.clientHeight < SCROLL_THRESHOLD
                }}
            >
                {turns.length === 0 ? (
                    <div className="text-muted-foreground flex min-h-full items-center justify-center p-4 text-center text-sm text-balance wrap-anywhere">
                        {emptyState}
                    </div>
                ) : (
                    <BubbleGroup>
                        {turns.map((turn, index) => (
                            <Turn
                                key={turn.id}
                                turn={turn}
                                history={turns.slice(0, index + 1)}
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
                <InputGroup className="h-auto rounded-3xl">
                    <ScrollArea
                        className="max-h-48 min-h-14 w-full"
                        scrollbarClassName="pt-2 mr-2"
                        viewportRender={
                            <InputGroupTextarea
                                ref={textareaRef}
                                aria-label="Message"
                                tabIndex={0}
                                placeholder={placeholder}
                                value={draft}
                                maxLength={chat.maxLength}
                                className="max-h-48 min-h-14 w-full px-4 pt-3.5 pb-0"
                                onChange={(event) => chat.setDraft(event.target.value)}
                                onCompositionStart={() => (composingRef.current = true)}
                                onCompositionEnd={() =>
                                    setTimeout(() => (composingRef.current = false))
                                }
                                onKeyDown={(event) => {
                                    if (event.key !== 'Enter' || event.shiftKey) return
                                    if (event.nativeEvent.isComposing || composingRef.current)
                                        return
                                    event.preventDefault()
                                    chat.send()
                                }}
                            />
                        }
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

const SCROLL_THRESHOLD = 24
const tokenFormat = new Intl.NumberFormat('en')

const ERROR_TITLES: Partial<Record<ChatTurn['status'], string>> = {
    failed: "Couldn't generate an answer",
    interrupted: 'Connection interrupted',
}

function turnError(turn: ChatTurn) {
    if (turn.status === 'interrupted') return 'The answer stopped before it was complete.'
    return turn.status === 'failed' ? turn.error?.message : undefined
}

function AnswerDetails({ turn }: { turn: ChatTurn }) {
    const tokens = turn.result?.usage?.total_tokens
    const details = [
        turn.result?.model,
        tokens != null && `${tokenFormat.format(tokens)} ${tokens === 1 ? 'token' : 'tokens'}`,
    ].filter(Boolean)
    return (
        <div className="text-muted-foreground flex min-w-0 items-center gap-1 text-xs">
            {details.length > 0 ? (
                <span title={details.join(' · ')} className="min-w-0 truncate">
                    {details.join(' · ')}
                </span>
            ) : null}
            <CopyButton
                value={answerToCopy(turn.answer, turn.activities)}
                label="Copy answer"
                copiedLabel="Answer copied"
                className="shrink-0"
            />
        </div>
    )
}

function Turn({ turn, history, retry }: { turn: ChatTurn; history: ChatTurn[]; retry: ReactNode }) {
    const errorTitle = ERROR_TITLES[turn.status]
    const isCompleted = turn.status === 'completed'
    const [isLive] = useState(() => turn.status === 'pending')
    return (
        <ChatAnswerContext value={{ turn, history }}>
            <Bubble
                align="end"
                className={cn(
                    isLive &&
                        'animate-in fade-in slide-in-from-bottom-1 duration-200 motion-reduce:animate-none',
                )}
            >
                <BubbleContent className="wrap-anywhere whitespace-pre-wrap">
                    <span className="sr-only">You: </span>
                    {turn.question}
                </BubbleContent>
            </Bubble>
            <div className="grid min-w-0 gap-2 py-2.5 text-sm">
                <span className="sr-only">Assistant: </span>
                <ChatActivities turn={turn} isLive={isLive} />
                {turn.answer.trim() ? <ChatAnswer isLive={isLive} /> : null}
                {turn.status === 'pending' && visibleActivities(turn.activities).length === 0 ? (
                    <p className="text-muted-foreground flex items-center gap-2">
                        <Spinner className="[animation-duration:600ms]" aria-hidden />
                        Generating the answer…
                    </p>
                ) : null}
                {errorTitle ? (
                    <Alert variant="destructive">
                        <HugeiconsIcon icon={Alert02Icon} strokeWidth={2} />
                        <AlertTitle className="wrap-anywhere">{errorTitle}</AlertTitle>
                        <AlertDescription className="wrap-anywhere">
                            {turnError(turn)}
                        </AlertDescription>
                        {retry ? <div className="col-start-2 mt-2">{retry}</div> : null}
                    </Alert>
                ) : null}
                {turn.status === 'cancelled' ? (
                    <div className="flex flex-wrap items-center gap-2">
                        <p className="text-muted-foreground">Stopped.</p>
                        {retry}
                    </div>
                ) : null}
                {isCompleted && turn.result?.finishReason === 'length' ? (
                    <Alert>
                        <HugeiconsIcon icon={Alert02Icon} strokeWidth={2} />
                        <AlertTitle>Answer truncated</AlertTitle>
                        <AlertDescription>
                            The answer reached the model's length limit.
                        </AlertDescription>
                    </Alert>
                ) : null}
                {isCompleted ? <AnswerDetails turn={turn} /> : null}
            </div>
        </ChatAnswerContext>
    )
}

function ChatAnswer({ isLive }: { isLive: boolean }) {
    const { turn, history } = useChatAnswer()
    const citations = useCitationNumbers(turn.answer, history)
    return (
        <CitationContext value={citations}>
            <Markdown className={cn(isLive && 'reveal-children')} components={answerComponents}>
                {turn.answer}
            </Markdown>
        </CitationContext>
    )
}
