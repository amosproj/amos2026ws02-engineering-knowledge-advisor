import { createContext, useContext } from 'react'
import type { ChatTurn } from '../chat-model'

export const ChatAnswerContext = createContext<ChatTurn | null>(null)

export function useChatAnswer() {
    const turn = useContext(ChatAnswerContext)
    if (!turn) throw new Error('Missing chat answer context')
    return turn
}
