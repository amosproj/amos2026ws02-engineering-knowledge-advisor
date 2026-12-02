import * as React from 'react'
import {
    Field,
    FieldDescription,
    FieldError,
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '../atomic/molecules'
import { FormLabel } from './form-label'
import { useFormField } from './use-form-field'

type SelectFormItem = {
    value: string
    label: string
}

export type SelectFormProps = {
    id?: string
    label: string
    items: readonly SelectFormItem[]
    description?: string
    info?: string
    labelAction?: React.ReactNode
    required?: boolean
    disabled?: boolean
    'aria-describedby'?: string
}

export function SelectForm({
    id,
    label,
    items,
    description,
    info,
    labelAction,
    required,
    disabled,
    'aria-describedby': ariaDescribedBy,
}: SelectFormProps) {
    const { field, controlId, errors, invalid, descriptionId, infoId, errorId, describedBy } =
        useFormField<string>({ id, description, info, 'aria-describedby': ariaDescribedBy })

    return (
        <Field data-invalid={invalid}>
            <FormLabel
                htmlFor={controlId}
                label={label}
                required={required}
                info={info}
                infoId={infoId}
                action={labelAction}
            />
            <Select
                id={controlId}
                name={field.name}
                items={items}
                value={field.state.value}
                required={required}
                disabled={disabled}
                onValueChange={(value) => field.handleChange(value ?? '')}
                onOpenChange={(open) => {
                    if (!open) field.handleBlur()
                }}
            >
                <SelectTrigger
                    className="w-full"
                    aria-invalid={invalid}
                    aria-describedby={describedBy}
                >
                    <SelectValue />
                </SelectTrigger>
                <SelectContent>
                    {items.map((item) => (
                        <SelectItem key={item.value} value={item.value}>
                            {item.label}
                        </SelectItem>
                    ))}
                </SelectContent>
            </Select>
            {description ? (
                <FieldDescription id={descriptionId}>{description}</FieldDescription>
            ) : null}
            <FieldError id={errorId} errors={errors} />
        </Field>
    )
}
