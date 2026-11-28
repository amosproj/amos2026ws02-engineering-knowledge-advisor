import * as React from 'react'
import { Checkbox } from '../atomic/atoms'
import { Field, FieldContent, FieldDescription, FieldError } from '../atomic/molecules'
import { FormLabel } from './form-label'
import { useFormField } from './use-form-field'

export type CheckboxFormProps = Omit<
    React.ComponentProps<typeof Checkbox>,
    'checked' | 'defaultChecked' | 'name' | 'onBlur' | 'onCheckedChange' | 'aria-invalid'
> & {
    label: string
    description?: string
    info?: string
}

export function CheckboxForm({
    id,
    label,
    description,
    info,
    'aria-describedby': ariaDescribedBy,
    ...props
}: CheckboxFormProps) {
    const { field, controlId, errors, invalid, descriptionId, infoId, errorId, describedBy } =
        useFormField<boolean>({ id, description, info, 'aria-describedby': ariaDescribedBy })

    return (
        <Field orientation="horizontal" data-invalid={invalid}>
            <Checkbox
                {...props}
                id={controlId}
                name={field.name}
                checked={field.state.value}
                onBlur={field.handleBlur}
                onCheckedChange={field.handleChange}
                aria-invalid={invalid}
                aria-describedby={describedBy}
            />
            <FieldContent>
                <FormLabel
                    htmlFor={controlId}
                    label={label}
                    required={props.required}
                    info={info}
                    infoId={infoId}
                />
                {description ? (
                    <FieldDescription id={descriptionId}>{description}</FieldDescription>
                ) : null}
                <FieldError id={errorId} errors={errors} />
            </FieldContent>
        </Field>
    )
}
