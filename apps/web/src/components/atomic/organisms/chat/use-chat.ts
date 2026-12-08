import { useState } from 'react'

import type { ChatMessage } from './chat'

export function useChat() {
    const [messages, setMessages] = useState<ChatMessage[]>([])

    const send = (content: string) =>
        setMessages((current) => [
            ...current,
            { id: String(current.length), role: 'user', content },
        ])

    return { messages, send }
}
