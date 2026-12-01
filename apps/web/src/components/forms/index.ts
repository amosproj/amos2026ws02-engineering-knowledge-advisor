import { createFormHook } from '@tanstack/react-form'
import { fieldContext, formContext } from './form-context'
import { FileUploadForm } from './file-upload-form'
import { InputForm } from './input-form'
import { SelectForm } from './select-form'
import { SubscribeForm } from './subscribe-form'
import { TextareaForm } from './textarea-form'

export { useFieldContext, useFormContext } from './form-context'
export type { FileUploadFormProps } from './file-upload-form'
export type { InputFormProps } from './input-form'
export type { SelectFormProps } from './select-form'
export type { SubscribeFormProps } from './subscribe-form'
export type { TextareaFormProps } from './textarea-form'

export const { useAppForm, withForm, withFieldGroup } = createFormHook({
    fieldComponents: {
        FileUploadForm,
        InputForm,
        SelectForm,
        TextareaForm,
    },
    formComponents: {
        SubscribeForm,
    },
    fieldContext,
    formContext,
})
