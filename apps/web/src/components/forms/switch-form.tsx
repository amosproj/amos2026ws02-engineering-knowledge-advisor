import * as React from 'react'
import { Switch } from '../atomic/atoms'
import { Field, FieldContent, FieldDescription, FieldError } from '../atomic/molecules'
import { FormLabel } from './form-label'
import { useFormField } from './use-form-field'

export type SwitchFormProps = Omit<
    React.ComponentProps<typeof Switch>,
    'checked' | 'defaultChecked' | 'name' | 'onBlur' | 'onCheckedChange' | 'aria-invalid'
> & {
    label: string
    description?: string
    info?: string
}

export function SwitchForm({
    id,
    label,
    description,
    info,
    'aria-describedby': ariaDescribedBy,
    ...props
}: SwitchFormProps) {
    const { field, controlId, errors, invalid, descriptionId, infoId, errorId, describedBy } =
        useFormField<boolean>({ id, description, info, 'aria-describedby': ariaDescribedBy })

    return (
        <Field orientation="horizontal" data-invalid={invalid}>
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
            <Switch
                {...props}
                id={controlId}
                name={field.name}
                checked={field.state.value}
                onBlur={field.handleBlur}
                onCheckedChange={field.handleChange}
                aria-invalid={invalid}
                aria-describedby={describedBy}
            />
        </Field>
    )
}
