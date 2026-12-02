import { Field, FieldDescription, FieldError } from '../atomic/molecules'
import { FileUpload, type FileUploadProps } from '../atomic/organisms/file-upload'
import { FormLabel } from './form-label'
import { useFormField } from './use-form-field'

type FileUploadFieldProps = Pick<
    FileUploadProps,
    'id' | 'accept' | 'maxSize' | 'disabled' | 'aria-describedby'
> & {
    label: string
    description?: string
    required?: boolean
    info?: string
}

export type FileUploadFormProps = FileUploadFieldProps &
    ({ mode: 'single'; maxFiles?: never } | { mode: 'multiple'; maxFiles?: number })

export function FileUploadForm({
    id,
    label,
    description,
    required,
    info,
    mode,
    maxFiles,
    'aria-describedby': ariaDescribedBy,
    ...props
}: FileUploadFormProps) {
    const { field, controlId, errors, invalid, descriptionId, infoId, errorId, describedBy } =
        useFormField<File | File[] | null>({
            id,
            description,
            info,
            'aria-describedby': ariaDescribedBy,
        })
    const { value } = field.state

    const uploadProps = {
        ...props,
        id: controlId,
        invalid,
        onBlur: field.handleBlur,
        'aria-describedby': describedBy,
    }

    return (
        <Field data-invalid={invalid}>
            <FormLabel
                htmlFor={controlId}
                label={label}
                required={required}
                info={info}
                infoId={infoId}
            />
            {mode === 'multiple' ? (
                <FileUpload
                    {...uploadProps}
                    mode="multiple"
                    maxFiles={maxFiles}
                    value={Array.isArray(value) ? value : value ? [value] : []}
                    onChange={(files) => field.handleChange(files)}
                />
            ) : (
                <FileUpload
                    {...uploadProps}
                    mode="single"
                    value={Array.isArray(value) ? (value[0] ?? null) : value}
                    onChange={(file) => field.handleChange(file)}
                />
            )}
            {description ? (
                <FieldDescription id={descriptionId}>{description}</FieldDescription>
            ) : null}
            <FieldError id={errorId} errors={errors} />
        </Field>
    )
}
