import { createContext, useContext } from 'react'
import type { ChatTurn } from '../chat-model'

export const ChatAnswerContext = createContext<{ turn: ChatTurn; history: ChatTurn[] } | null>(null)

export function useChatAnswer() {
    const context = useContext(ChatAnswerContext)
    if (!context) throw new Error('Missing chat answer context')
    return context
}
