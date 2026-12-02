import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useSelector } from '@tanstack/react-form'

import { FieldGroup, toast, useAppForm } from '@components'

import {
    FIELD_INFO,
    FIELD_LABELS,
    FIELD_PLACEHOLDERS,
    knowledgeFormSchema,
    newKnowledgeForm,
    toKnowledgeBody,
    toKnowledgeChanges,
    toKnowledgeForm,
    type KnowledgeForm,
    type Topic,
} from '../models/knowledge-model'
import { errorMessage, isStale } from '../models/machine-errors'
import {
    CONFIDENCE_LEVELS,
    DETAIL_FIELDS,
    ITEM_TYPES,
    createKnowledgeItem,
    knowledgeItemsQueryKey,
    updateKnowledgeItem,
    type KnowledgeItemView,
} from '../query/knowledge-api'
import { DialogForm, FormDialog, FormDialogFooter, type FormDialogControls } from './form-dialog'

const ITEM_TYPE_ITEMS = [
    { value: '', label: 'No type' },
    ...ITEM_TYPES.map((type) => ({ value: type, label: type })),
]

const CONFIDENCE_ITEMS = [
    { value: '', label: 'Not set' },
    ...CONFIDENCE_LEVELS.map((level) => ({ value: level, label: level })),
]

type KnowledgeFormDialogProps = {
    instanceId: string
    item?: KnowledgeItemView
    topic?: Topic
    open: boolean
    onOpenChange: (open: boolean) => void
}

export function KnowledgeFormDialog({
    instanceId,
    item,
    topic,
    open,
    onOpenChange,
}: KnowledgeFormDialogProps) {
    return (
        <FormDialog
            title={item ? 'Edit knowledge' : 'Add knowledge'}
            description="Write the knowledge in one or two sentences, as you would tell a colleague."
            open={open}
            onOpenChange={onOpenChange}
            wide
        >
            {(dialog) => (
                <KnowledgeFormBody
                    instanceId={instanceId}
                    item={item}
                    topic={item ? undefined : topic}
                    dialog={dialog}
                />
            )}
        </FormDialog>
    )
}

type KnowledgeFormBodyProps = {
    instanceId: string
    item?: KnowledgeItemView
    topic?: Topic
    dialog: FormDialogControls
}

function KnowledgeFormBody({ instanceId, item, topic, dialog }: KnowledgeFormBodyProps) {
    const queryClient = useQueryClient()
    const [error, setError] = useState<string | null>(null)
    // Version of the form values: a refetch while editing must not hide a concurrent save
    const [version] = useState(item?.version)

    const refresh = () =>
        void queryClient.invalidateQueries({ queryKey: knowledgeItemsQueryKey(instanceId) })

    const save = async (value: KnowledgeForm) => {
        if (item) {
            await updateKnowledgeItem({
                params: { id: item.record['@id'] },
                headers: { 'If-Match': `"${version}"` },
                body: toKnowledgeChanges(value),
            })
        } else {
            await createKnowledgeItem({ body: toKnowledgeBody(value, instanceId) })
        }
    }

    const form = useAppForm({
        defaultValues: item ? toKnowledgeForm(item) : newKnowledgeForm(topic),
        validators: { onSubmit: knowledgeFormSchema },
        onSubmit: async ({ value }) => {
            setError(null)
            dialog.setBusy(true)
            try {
                await save(knowledgeFormSchema.parse(value))
                refresh()
                dialog.close()
                toast.add({ type: 'success', title: item ? 'Knowledge saved' : 'Knowledge added' })
            } catch (saveError) {
                if (isStale(saveError)) {
                    refresh()
                    setError('Someone changed this knowledge meanwhile. Close and open it again.')
                } else {
                    setError(errorMessage(saveError))
                }
            } finally {
                dialog.setBusy(false)
            }
        },
    })

    const unsaved = useSelector(form.store, (state) => !state.isDefaultValue)
    const { setUnsaved } = dialog
    useEffect(() => setUnsaved(unsaved), [unsaved, setUnsaved])

    return (
        <form.AppForm>
            <form.Subscribe selector={(state) => state.isSubmitting}>
                {(isSubmitting) => (
                    <DialogForm
                        onSubmit={() => form.handleSubmit()}
                        submitting={isSubmitting}
                        footer={
                            <FormDialogFooter
                                error={error}
                                submitLabel={item ? 'Save' : 'Add'}
                                onCancel={dialog.cancel}
                            />
                        }
                    >
                        <FieldGroup className="grid items-start gap-x-6 sm:grid-cols-2">
                            <div className="sm:col-span-2">
                                <form.AppField name="statement">
                                    {(field) => (
                                        <field.TextareaForm
                                            label={FIELD_LABELS.statement}
                                            required
                                            placeholder={
                                                topic?.example ??
                                                'e.g. Chamfer the nest so parts slide in without jamming.'
                                            }
                                            rows={3}
                                        />
                                    )}
                                </form.AppField>
                            </div>
                            <form.AppField name="name">
                                {(field) => (
                                    <field.InputForm label={FIELD_LABELS.name} autoComplete="off" />
                                )}
                            </form.AppField>
                            <form.AppField name="itemType">
                                {(field) => (
                                    <field.SelectForm
                                        label={FIELD_LABELS.itemType}
                                        items={ITEM_TYPE_ITEMS}
                                    />
                                )}
                            </form.AppField>
                            {DETAIL_FIELDS.map((key) => (
                                <form.AppField key={key} name={key}>
                                    {(field) => (
                                        <field.TextareaForm
                                            label={FIELD_LABELS[key]}
                                            info={FIELD_INFO[key]}
                                            placeholder={FIELD_PLACEHOLDERS[key]}
                                            rows={2}
                                        />
                                    )}
                                </form.AppField>
                            ))}
                            <form.AppField name="confidence">
                                {(field) => (
                                    <field.SelectForm
                                        label={FIELD_LABELS.confidence}
                                        info={FIELD_INFO.confidence}
                                        items={CONFIDENCE_ITEMS}
                                    />
                                )}
                            </form.AppField>
                            <form.AppField name="reference">
                                {(field) => (
                                    <field.InputForm
                                        label={FIELD_LABELS.reference}
                                        placeholder={FIELD_PLACEHOLDERS.reference}
                                        autoComplete="off"
                                    />
                                )}
                            </form.AppField>
                        </FieldGroup>
                    </DialogForm>
                )}
            </form.Subscribe>
        </form.AppForm>
    )
}
