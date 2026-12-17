import {
    createContext,
    use,
    useEffect,
    useMemo,
    useReducer,
    useRef,
    useState,
    type ReactNode,
} from 'react'
import { useQuery } from '@tanstack/react-query'
import { providersQueryOptions } from '@queries/rest/providers-api'

import {
    ASSISTANT_KEY,
    buildHistory,
    chatReducer,
    contextualize,
    EMPTY_CONVERSATION,
    isRetryable,
    MAX_MESSAGE_LENGTH,
    partIdsOf,
    partKey,
    partKeysOf,
    resolveModel,
    type ChatAction,
    type ChatScope,
    type ChatState,
    type Conversation,
    type ModelChoice,
} from './chat-model'
import { createChatRunner, type ChatRunner } from './chat-runner'
import { loadConversations, saveConversations } from './chat-storage'

type ChatActions = ChatRunner & { dispatch: (action: ChatAction) => void }
type ChatPartKeys = { dirty: readonly string[]; started: readonly string[] }

const ChatStateContext = createContext<ChatState | null>(null)
const ChatActionsContext = createContext<ChatActions | null>(null)
const ChatPartKeysContext = createContext<ChatPartKeys | null>(null)

const hasDraft = (conversation: Conversation) => conversation.draft.trim() !== ''
const isStarted = (conversation: Conversation) =>
    hasDraft(conversation) || conversation.turns.length > 0

export function ChatProvider({ children }: { children: ReactNode }) {
    const [state, dispatch] = useReducer(chatReducer, undefined, loadConversations)
    const saved = useRef(state)
    const [actions] = useState<ChatActions>(() => ({ ...createChatRunner(dispatch), dispatch }))
    const dirty = partKeysOf(state, hasDraft).join('\n')
    const started = partKeysOf(state, isStarted).join('\n')
    const partKeys = useMemo(
        () => ({
            dirty: dirty ? dirty.split('\n') : [],
            started: started ? started.split('\n') : [],
        }),
        [dirty, started],
    )

    const isPending = Object.values(state).some(
        (conversation) => conversation.turns.at(-1)?.status === 'pending',
    )

    useEffect(() => actions.cancelAll, [actions])

    useEffect(() => {
        saveConversations(saved.current, state)
        saved.current = state
    }, [state])

    useEffect(() => {
        if (!isPending) return
        const onBeforeUnload = (event: BeforeUnloadEvent) => event.preventDefault()
        window.addEventListener('beforeunload', onBeforeUnload)
        return () => window.removeEventListener('beforeunload', onBeforeUnload)
    }, [isPending])

    return (
        <ChatActionsContext value={actions}>
            <ChatPartKeysContext value={partKeys}>
                <ChatStateContext value={state}>{children}</ChatStateContext>
            </ChatPartKeysContext>
        </ChatActionsContext>
    )
}

function useRequired<T>(context: React.Context<T | null>) {
    const value = use(context)
    if (value === null) throw new Error('Chat hooks must be used within a ChatProvider')
    return value
}

export function useChat(scope?: ChatScope) {
    const actions = useRequired(ChatActionsContext)
    const state = useRequired(ChatStateContext)
    const key = scope ? partKey(scope.machineId, scope.partId) : ASSISTANT_KEY
    const stored = state[key] ?? EMPTY_CONVERSATION
    const providers = useQuery(providersQueryOptions())
    const model = resolveModel(providers.data, stored.model)
    const last = stored.turns.at(-1)
    const isPending = last?.status === 'pending'
    const maxLength = MAX_MESSAGE_LENGTH - contextualize('', scope).length
    const question = stored.draft.trim()
    const canSend = !isPending && model !== undefined && !!question && question.length <= maxLength
    const canRetry = !isPending && model !== undefined && isRetryable(last)

    const launch = (turnQuestion: string, turns: Conversation['turns'], retry: boolean) => {
        if (!model) return
        const message = contextualize(turnQuestion, scope)
        actions.start(
            key,
            {
                question: turnQuestion,
                model,
                body: {
                    message,
                    provider: model.provider,
                    model: model.model,
                    history: buildHistory(turns, message),
                },
            },
            retry,
        )
    }

    return {
        conversation: { id: key, turns: stored.turns, draft: stored.draft, model },
        providers,
        isPending,
        canSend,
        canRetry,
        maxLength,
        setDraft: (draft: string) => actions.dispatch({ type: 'setDraft', key, draft }),
        setModel: (choice: ModelChoice) =>
            actions.dispatch({ type: 'setModel', key, model: choice }),
        send: () => {
            if (canSend) launch(question, stored.turns, false)
        },
        cancel: () => actions.cancel(key),
        retry: () => {
            if (canRetry && last) launch(last.question, stored.turns.slice(0, -1), true)
        },
        clear: () => actions.dispatch({ type: 'clear', key }),
    }
}

export type UseChatResult = ReturnType<typeof useChat>

function usePartIds(keys: readonly string[], machineId: string) {
    return useMemo<ReadonlySet<string>>(
        () => new Set(partIdsOf(keys, machineId)),
        [keys, machineId],
    )
}

export function useChatDraftPartIds(machineId: string) {
    return usePartIds(useRequired(ChatPartKeysContext).dirty, machineId)
}

export function useChatStartedPartIds(machineId: string) {
    return usePartIds(useRequired(ChatPartKeysContext).started, machineId)
}

export function useDiscardChatDraft() {
    const { dispatch } = useRequired(ChatActionsContext)
    return (machineId: string, partId: string) =>
        dispatch({ type: 'setDraft', key: partKey(machineId, partId), draft: '' })
}
