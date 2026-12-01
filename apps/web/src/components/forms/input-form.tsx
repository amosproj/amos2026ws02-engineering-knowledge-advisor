import * as React from 'react'
import { Input } from '../atomic/atoms'
import { Field, FieldDescription, FieldError } from '../atomic/molecules'
import { FormLabel } from './form-label'
import { useFormField } from './use-form-field'

export type InputFormProps = Omit<
    React.ComponentProps<typeof Input>,
    'value' | 'defaultValue' | 'name' | 'onBlur' | 'onChange' | 'aria-invalid'
> & {
    label: string
    description?: string
    info?: string
    labelAction?: React.ReactNode
    onValueBlur?: (value: string) => void
}

export function InputForm({
    id,
    label,
    description,
    info,
    labelAction,
    onValueBlur,
    'aria-describedby': ariaDescribedBy,
    ...props
}: InputFormProps) {
    const { field, controlId, errors, invalid, descriptionId, infoId, errorId, describedBy } =
        useFormField<string>({ id, description, info, 'aria-describedby': ariaDescribedBy })

    return (
        <Field data-invalid={invalid}>
            <FormLabel
                htmlFor={controlId}
                label={label}
                required={props.required}
                info={info}
                infoId={infoId}
                action={labelAction}
            />
            <Input
                {...props}
                id={controlId}
                name={field.name}
                value={field.state.value}
                onBlur={() => {
                    field.handleBlur()
                    onValueBlur?.(field.state.value)
                }}
                onChange={(event) => field.handleChange(event.target.value)}
                aria-invalid={invalid}
                aria-describedby={describedBy}
            />
            {description ? (
                <FieldDescription id={descriptionId}>{description}</FieldDescription>
            ) : null}
            <FieldError id={errorId} errors={errors} />
        </Field>
    )
}
