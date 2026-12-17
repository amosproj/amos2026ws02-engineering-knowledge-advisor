import { useId } from 'react'
import {
    Combobox,
    ComboboxChip,
    ComboboxChips,
    ComboboxChipsInput,
    ComboboxContent,
    ComboboxEmpty,
    ComboboxItem,
    ComboboxList,
    Field,
    FieldLabel,
    FieldDescription,
    useComboboxAnchor,
} from '@components'
import type { Bucket } from '../query/knowledge-api'

type BucketSelectProps = {
    buckets?: Bucket[]
    value: string[]
    onChange: (ids: string[]) => void
    error: boolean
    disabled: boolean
}

export function BucketSelect({ buckets, value, onChange, error, disabled }: BucketSelectProps) {
    const id = useId()
    const anchor = useComboboxAnchor()
    const label = (id: string) => buckets?.find((bucket) => bucket.id === id)?.displayName ?? id
    return (
        <Field>
            <FieldLabel htmlFor={id}>Buckets</FieldLabel>
            <Combobox
                multiple
                items={buckets?.map((bucket) => bucket.id) ?? []}
                value={value}
                onValueChange={onChange}
                itemToStringLabel={label}
                disabled={!buckets || disabled}
            >
                <ComboboxChips ref={anchor}>
                    {value.map((id) => (
                        <ComboboxChip
                            className="h-auto max-w-full wrap-anywhere whitespace-normal"
                            key={id}
                            showRemove={!!buckets && !disabled}
                        >
                            {label(id)}
                        </ComboboxChip>
                    ))}
                    <ComboboxChipsInput
                        id={id}
                        placeholder={value.length ? undefined : 'Select buckets…'}
                    />
                </ComboboxChips>
                <ComboboxContent anchor={anchor}>
                    <ComboboxEmpty>No matching buckets.</ComboboxEmpty>
                    <ComboboxList>
                        {(id: string) => (
                            <ComboboxItem key={id} value={id}>
                                <span className="grid min-w-0 gap-0.5 wrap-anywhere">
                                    <span>{label(id)}</span>
                                    <span className="text-muted-foreground text-xs">
                                        {buckets?.find((bucket) => bucket.id === id)?.comment}
                                    </span>
                                </span>
                            </ComboboxItem>
                        )}
                    </ComboboxList>
                </ComboboxContent>
            </Combobox>
            {!buckets && (
                <FieldDescription role="status">
                    {error
                        ? 'Buckets are unavailable. You can still save the other fields.'
                        : 'Loading buckets…'}
                </FieldDescription>
            )}
        </Field>
    )
}
