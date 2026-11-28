import * as React from 'react'
import { ViewIcon, ViewOffIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import {
    Field,
    FieldDescription,
    FieldError,
    InputGroup,
    InputGroupAddon,
    InputGroupButton,
    InputGroupInput,
} from '../atomic/molecules'
import { FormLabel } from './form-label'
import { useFormField } from './use-form-field'

export type PasswordFormProps = Omit<
    React.ComponentProps<typeof InputGroupInput>,
    'type' | 'value' | 'defaultValue' | 'name' | 'onBlur' | 'onChange' | 'aria-invalid'
> & {
    label: string
    description?: React.ReactNode
    info?: string
    labelAction?: React.ReactNode
    groupClassName?: string
}

export function PasswordForm({
    id,
    label,
    description,
    info,
    labelAction,
    groupClassName,
    'aria-describedby': ariaDescribedBy,
    ...props
}: PasswordFormProps) {
    const [visible, setVisible] = React.useState(false)
    const {
        field,
        controlId,
        errors,
        invalid,
        showDescription,
        descriptionId,
        infoId,
        errorId,
        describedBy,
    } = useFormField<string>({
        id,
        description,
        info,
        'aria-describedby': ariaDescribedBy,
        hideDescriptionOnError: true,
    })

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
            <InputGroup className={groupClassName}>
                <InputGroupInput
                    {...props}
                    id={controlId}
                    name={field.name}
                    type={visible ? 'text' : 'password'}
                    value={field.state.value}
                    onBlur={field.handleBlur}
                    onChange={(event) => field.handleChange(event.target.value)}
                    aria-invalid={invalid}
                    aria-describedby={describedBy}
                />
                <InputGroupAddon align="inline-end">
                    <InputGroupButton
                        size="icon-sm"
                        className="text-muted-foreground hover:text-foreground"
                        aria-label={visible ? 'Hide password' : 'Show password'}
                        aria-pressed={visible}
                        aria-controls={controlId}
                        onClick={() => setVisible((current) => !current)}
                    >
                        <HugeiconsIcon
                            icon={visible ? ViewOffIcon : ViewIcon}
                            aria-hidden
                            data-slot="icon"
                        />
                    </InputGroupButton>
                </InputGroupAddon>
            </InputGroup>
            {showDescription ? (
                <FieldDescription id={descriptionId}>{description}</FieldDescription>
            ) : null}
            <FieldError id={errorId} errors={errors} />
        </Field>
    )
}
