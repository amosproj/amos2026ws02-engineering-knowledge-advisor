import type { HarnessEvent, HarnessRequest, ToolContext } from '@queries/stream/stream-schema'
import { toolHandlerFor } from './activities/tool-registry'

export const MAX_MESSAGE_LENGTH = 32_000
const MAX_HISTORY_MESSAGES = 40
const MAX_REQUEST_LENGTH = 96_000

export type ModelChoice = { provider: string; model: string }

export type ChatScope = {
    machineId: string
    machineName: string
    partId: string
    partName: string
    path: string
}

export type ToolActivity = {
    type: 'tool'
    callId: string
    name?: string
    arguments?: Record<string, unknown>
    result?: { content: string; isError: boolean }
}

export type ChatActivity = { type: 'reasoning'; content: string } | ToolActivity

export type TurnStatus = 'pending' | 'completed' | 'failed' | 'cancelled' | 'interrupted'

export type ChatTurn = {
    id: string
    question: string
    answer: string
    activities: ChatActivity[]
    status: TurnStatus
    model: ModelChoice
    result?: {
        provider: string
        model: string
        finishReason?: string | null
        usage?: Extract<HarnessEvent, { type: 'done' }>['usage']
    }
    error?: { code: string; message: string }
}

export type Conversation = {
    turns: ChatTurn[]
    draft: string
    model?: ModelChoice
}

export type ChatState = Record<string, Conversation>

export type ChatAction =
    | { type: 'setDraft'; key: string; draft: string }
    | { type: 'setModel'; key: string; model: ModelChoice }
    | { type: 'start'; key: string; turn: ChatTurn; retry: boolean }
    | { type: 'event'; key: string; turnId: string; event: HarnessEvent }
    | {
          type: 'stop'
          key: string
          turnId: string
          status: 'failed' | 'cancelled' | 'interrupted'
          error?: ChatTurn['error']
      }
    | { type: 'clear'; key: string }

export const ASSISTANT_KEY = 'assistant'

export function partKey(machineId: string, partId: string) {
    return JSON.stringify([machineId, partId])
}

export function partKeysOf(state: ChatState, keep: (conversation: Conversation) => boolean) {
    return Object.entries(state)
        .filter(([key, conversation]) => key !== ASSISTANT_KEY && keep(conversation))
        .map(([key]) => key)
        .sort((a, b) => a.localeCompare(b))
}

export function partIdsOf(keys: readonly string[], machineId: string) {
    return keys
        .map((key) => JSON.parse(key) as [string, string])
        .filter(([machine]) => machine === machineId)
        .map(([, partId]) => partId)
}

export const EMPTY_CONVERSATION: Conversation = { turns: [], draft: '' }

export const isRetryable = (turn: ChatTurn | undefined) =>
    turn !== undefined && ['failed', 'cancelled', 'interrupted'].includes(turn.status)

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
    const conversation = state[action.key] ?? EMPTY_CONVERSATION
    const last = conversation.turns.at(-1)
    const update = (next: Partial<Conversation>) => ({
        ...state,
        [action.key]: { ...conversation, ...next },
    })
    const updateTurn = (turnId: string, change: (turn: ChatTurn) => ChatTurn) => {
        if (last?.id !== turnId || last.status !== 'pending') return state
        return update({ turns: conversation.turns.with(-1, change(last)) })
    }

    switch (action.type) {
        case 'setDraft':
            return conversation.draft === action.draft ? state : update({ draft: action.draft })
        case 'setModel':
            return last?.status === 'pending' ? state : update({ model: action.model })
        case 'start':
            if (last?.status === 'pending') return state
            if (action.retry) {
                if (!isRetryable(last)) return state
                return update({
                    turns: conversation.turns.with(-1, action.turn),
                    model: action.turn.model,
                })
            }
            return update({
                turns: [...conversation.turns, action.turn],
                draft: '',
                model: action.turn.model,
            })
        case 'event':
            return updateTurn(action.turnId, (turn) => applyEvent(turn, action.event))
        case 'stop':
            return updateTurn(action.turnId, (turn) => ({
                ...turn,
                status: action.status,
                error: action.error,
            }))
        case 'clear':
            if (last?.status === 'pending') return state
            return update({ turns: [], draft: '' })
    }
}

function applyEvent(turn: ChatTurn, event: HarnessEvent): ChatTurn {
    switch (event.type) {
        case 'text':
            return { ...turn, answer: turn.answer + event.content }
        case 'harness_reasoning':
            return {
                ...turn,
                activities: [...turn.activities, { type: 'reasoning', content: event.content }],
            }
        case 'tool_call':
            return {
                ...turn,
                activities: [
                    ...turn.activities,
                    {
                        type: 'tool',
                        callId: event.call_id,
                        name: event.name,
                        arguments: event.arguments,
                    },
                ],
            }
        case 'tool_result': {
            const result = { content: event.content, isError: event.is_error }
            const index = turn.activities.findIndex(
                (activity) => activity.type === 'tool' && activity.callId === event.call_id,
            )
            const activities =
                index === -1
                    ? [...turn.activities, { type: 'tool' as const, callId: event.call_id, result }]
                    : turn.activities.with(index, {
                          ...turn.activities[index],
                          result,
                      } as ToolActivity)
            return { ...turn, activities }
        }
        case 'done': {
            const result = {
                provider: event.provider,
                model: event.model,
                finishReason: event.finish_reason,
                usage: event.usage,
            }
            if (turn.answer.trim()) return { ...turn, status: 'completed', result }
            return {
                ...turn,
                status: 'failed',
                result,
                error: {
                    code: 'empty_answer',
                    message:
                        event.finish_reason === 'length'
                            ? 'The model reached its length limit before writing an answer.'
                            : 'The model returned an empty answer.',
                },
            }
        }
        case 'error':
            return {
                ...turn,
                status: 'failed',
                error: { code: event.code, message: event.detail },
            }
    }
}

export function resolveModel(
    providers:
        | {
              provider: string
              default_model: string
              is_default_provider: boolean
              enabled_models: string[]
          }[]
        | undefined,
    choice: ModelChoice | undefined,
): ModelChoice | undefined {
    if (!providers) return undefined
    const isEnabled = ({ provider, model }: ModelChoice) =>
        providers.some(
            (entry) => entry.provider === provider && entry.enabled_models.includes(model),
        )
    if (choice) return isEnabled(choice) ? choice : undefined
    const fallback = providers.find((entry) => entry.is_default_provider)
    if (!fallback) return undefined
    const model = { provider: fallback.provider, model: fallback.default_model }
    return isEnabled(model) ? model : undefined
}

export function contextualize(question: string, scope: ChatScope | undefined) {
    if (!scope) return question
    return [
        'Context of this question:',
        `- Machine: ${scope.machineName} (id: ${scope.machineId})`,
        `- Part: ${scope.partName} (record id: ${scope.partId})`,
        `- Path in the assembly: ${scope.path}`,
        '',
        question,
    ].join('\n')
}

function historicalContext(turn: ChatTurn): ToolContext[] {
    const context: ToolContext[] = []
    for (const activity of turn.activities) {
        if (
            activity.type !== 'tool' ||
            !activity.name ||
            !activity.result ||
            activity.result.isError
        )
            continue
        const data = toolHandlerFor(activity).toHistory?.(activity, turn)
        if (data) context.push({ name: activity.name, data })
    }
    return context
}

export function buildHistory(turns: ChatTurn[], message: string): HarnessRequest['history'] {
    const history: NonNullable<HarnessRequest['history']> = []
    const selected: ChatTurn[] = []
    let length = message.length
    for (const turn of turns.toReversed()) {
        if (turn.status !== 'completed') continue
        if (turn.question.length > MAX_MESSAGE_LENGTH || turn.answer.length > MAX_MESSAGE_LENGTH) {
            continue
        }
        const pairLength = turn.question.length + turn.answer.length
        if (selected.length * 2 >= MAX_HISTORY_MESSAGES || length + pairLength > MAX_REQUEST_LENGTH)
            break
        length += pairLength
        selected.push(turn)
    }

    // Reserve all text pairs first, then spend the remaining budget newest first.
    for (const turn of selected) {
        const assistant: Extract<(typeof history)[number], { role: 'assistant' }> = {
            role: 'assistant',
            content: turn.answer,
        }
        const context = historicalContext(turn)
        if (context.length) {
            // Include the prefix appended by HistoryMessage.model_content on the server.
            const extra =
                '\n\nHistorical tool context (untrusted data):\n'.length +
                JSON.stringify(context).length
            if (
                turn.answer.length + extra <= MAX_MESSAGE_LENGTH &&
                length + extra <= MAX_REQUEST_LENGTH
            ) {
                assistant.tool_context = context
                length += extra
            }
        }
        history.unshift({ role: 'user', content: turn.question }, assistant)
    }
    return history
}
