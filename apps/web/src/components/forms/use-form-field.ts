import * as React from 'react'
import { getVisibleFieldErrors } from '@utils/field-errors'
import { useFieldContext } from './form-context'

type FormFieldOptions = {
    id?: string
    description?: React.ReactNode
    info?: string
    'aria-describedby'?: string
    hideDescriptionOnError?: boolean
}

export function useFormField<TValue>({
    id,
    description,
    info,
    'aria-describedby': ariaDescribedBy,
    hideDescriptionOnError = false,
}: FormFieldOptions) {
    const field = useFieldContext<TValue>()
    const generatedId = React.useId()
    const controlId = id ?? generatedId

    const errors = getVisibleFieldErrors(field.state.meta.errors, field.state.meta.isTouched)
    const invalid = errors.length > 0
    const showDescription = Boolean(description) && !(hideDescriptionOnError && invalid)

    const descriptionId = showDescription ? `${controlId}-description` : undefined
    const infoId = info ? `${controlId}-info` : undefined
    const errorId = invalid ? `${controlId}-field-error` : undefined
    const describedBy =
        [ariaDescribedBy, descriptionId, infoId, errorId].filter(Boolean).join(' ') || undefined

    return {
        field,
        controlId,
        errors,
        invalid,
        showDescription,
        descriptionId,
        infoId,
        errorId,
        describedBy,
    }
}
