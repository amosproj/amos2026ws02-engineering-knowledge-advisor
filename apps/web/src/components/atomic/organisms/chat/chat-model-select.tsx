import {
    Select,
    SelectContent,
    SelectGroup,
    SelectItem,
    SelectLabel,
    SelectTrigger,
    SelectValue,
} from '../../molecules/select'
import type { ModelChoice } from './chat-model'
import type { UseChatResult } from './use-chat'

const toValue = (choice: ModelChoice) => JSON.stringify([choice.provider, choice.model])

export function ChatModelSelect({ chat }: { chat: UseChatResult }) {
    const providers = chat.providers.data ?? []
    const items = providers.flatMap(({ provider, enabled_models }) =>
        enabled_models.map((model) => ({ value: toValue({ provider, model }), label: model })),
    )
    const selected = chat.conversation.model

    return (
        <Select
            items={items}
            value={selected ? toValue(selected) : null}
            disabled={chat.isPending || items.length === 0}
            onValueChange={(value) => {
                if (!value) return
                const [provider, model] = JSON.parse(value) as [string, string]
                chat.setModel({ provider, model })
            }}
        >
            <SelectTrigger size="sm" aria-label="Model" className="max-w-48 min-w-0 bg-transparent">
                <SelectValue placeholder="Model" className="truncate" />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false} align="start" className="w-auto max-w-80">
                {providers.map(({ provider, enabled_models }) => (
                    <SelectGroup key={provider}>
                        <SelectLabel>{provider}</SelectLabel>
                        {enabled_models.map((model) => (
                            <SelectItem key={model} value={toValue({ provider, model })}>
                                <span className="truncate">{model}</span>
                            </SelectItem>
                        ))}
                    </SelectGroup>
                ))}
            </SelectContent>
        </Select>
    )
}
