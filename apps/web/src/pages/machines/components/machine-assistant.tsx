import { Chat, useChat } from '@components'

export function MachineAssistant() {
    const chat = useChat()
    return (
        <Chat
            chat={chat}
            label="Chat with the assistant"
            emptyState="Ask the assistant anything about your machines and their knowledge."
        />
    )
}
