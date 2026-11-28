import * as React from 'react'
import { Textarea } from '../atomic/atoms'
import { Field, FieldDescription, FieldError } from '../atomic/molecules'
import { FormLabel } from './form-label'
import { useFormField } from './use-form-field'

export type TextareaFormProps = Omit<
    React.ComponentProps<typeof Textarea>,
    'value' | 'defaultValue' | 'name' | 'onBlur' | 'onChange' | 'aria-invalid'
> & {
    label: string
    description?: string
    info?: string
    labelAction?: React.ReactNode
}

export function TextareaForm({
    id,
    label,
    description,
    info,
    labelAction,
    'aria-describedby': ariaDescribedBy,
    ...props
}: TextareaFormProps) {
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
            <Textarea
                {...props}
                id={controlId}
                name={field.name}
                value={field.state.value}
                onBlur={field.handleBlur}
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
