import * as React from 'react'
import { Toggle } from '../atomic/atoms'
import { Field, FieldDescription, FieldError } from '../atomic/molecules'
import { useFormField } from './use-form-field'

export type ToggleFormProps = Omit<
    React.ComponentProps<typeof Toggle>,
    | 'pressed'
    | 'defaultPressed'
    | 'onBlur'
    | 'onPressedChange'
    | 'aria-invalid'
    | 'children'
    | 'type'
    | 'value'
> & {
    label: string
    description?: string
    children?: React.ReactNode
}

export function ToggleForm({
    id,
    label,
    description,
    children,
    'aria-describedby': ariaDescribedBy,
    ...props
}: ToggleFormProps) {
    const { field, controlId, errors, invalid, descriptionId, errorId, describedBy } =
        useFormField<boolean>({ id, description, 'aria-describedby': ariaDescribedBy })

    return (
        <Field data-invalid={invalid}>
            <Toggle
                {...props}
                id={controlId}
                type="button"
                pressed={field.state.value}
                onBlur={field.handleBlur}
                onPressedChange={field.handleChange}
                aria-label={label}
                aria-invalid={invalid}
                aria-describedby={describedBy}
            >
                {children ?? label}
            </Toggle>
            {description ? (
                <FieldDescription id={descriptionId}>{description}</FieldDescription>
            ) : null}
            <FieldError id={errorId} errors={errors} />
        </Field>
    )
}
