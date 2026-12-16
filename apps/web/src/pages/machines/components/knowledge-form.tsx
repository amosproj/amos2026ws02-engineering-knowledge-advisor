import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { useQueryClient } from '@tanstack/react-query'
import { useSelector } from '@tanstack/react-form'
import { HttpError } from '@queries/query-errors'
import { Alert02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import {
    Alert,
    AlertDescription,
    AlertTitle,
    Button,
    toast,
    useAppForm,
    useSettings,
} from '@components'
import { SubscribeForm } from '@components/forms/subscribe-form'
import { UserIdentityForm } from '@pages/settings/components/user-identity-form'
import type { UserIdentity } from '@pages/settings/models/settings-model'

import {
    scopeLabels,
    knowledgeFormSchema,
    toKnowledgeBody,
    toKnowledgeChanges,
    toKnowledgeForm,
    type KnowledgeForm as KnowledgeFormValues,
} from '../models/knowledge-model'
import {
    clearKnowledgeDraft,
    isDraftChanged,
    readKnowledgeDraft,
    saveKnowledgeDraft,
} from '../models/knowledge-draft-model'
import { errorMessage, isStale } from '../models/machine-errors'
import {
    type Bucket,
    createKnowledgeItem,
    knowledgeItemsQueryKey,
    updateKnowledgeItem,
    type KnowledgeItemView,
} from '../query/knowledge-api'
import { BucketSelect } from './bucket-select'
import { LastEditedBy } from './last-edited-by'

const scopes = [
    { value: 'instance', label: scopeLabels.instance },
    { value: 'group', label: scopeLabels.group },
]
type KnowledgeFormProps = {
    instanceId: string
    machineId: string
    item?: KnowledgeItemView
    groupId?: string
    buckets?: Bucket[]
    bucketError: boolean
    onDone: () => void
}

export function KnowledgeForm({
    instanceId,
    machineId,
    item,
    groupId,
    buckets,
    bucketError,
    onDone,
}: KnowledgeFormProps) {
    const queryClient = useQueryClient()
    const { settings } = useSettings()
    const itemId = item?.record['@id']
    const [draft] = useState(() => {
        const stored = readKnowledgeDraft(instanceId)
        if (!stored || (item && stored.itemId !== itemId)) return
        if (!item && stored.itemId) {
            const scope: KnowledgeFormValues['scope'] =
                stored.values.scope === 'group' && groupId ? 'group' : 'instance'
            return {
                ...stored,
                recovered: true,
                values: { ...stored.values, scope },
            }
        }
        return stored
    })
    const [base] = useState(() => toKnowledgeForm(item))
    const [error, setError] = useState<string | null>(null)
    const recovered = draft?.recovered
    const [identityOpen, setIdentityOpen] = useState(false)
    const formRef = useRef<HTMLFormElement>(null)
    // Version of the form values: a refetch while editing must not hide a concurrent save
    const [version] = useState(item ? (draft?.version ?? item.version) : undefined)

    const refresh = () => void queryClient.invalidateQueries({ queryKey: knowledgeItemsQueryKey })

    const save = async (value: KnowledgeFormValues, identity: UserIdentity) => {
        if (item) {
            await updateKnowledgeItem({
                params: { id: item.record['@id'] },
                headers: { 'If-Match': `"${version}"` },
                body: toKnowledgeChanges(value, base, instanceId, groupId, identity),
            })
        } else {
            await createKnowledgeItem({
                body: toKnowledgeBody(value, instanceId, groupId, identity),
            })
        }
    }

    const submit = async (value: KnowledgeFormValues, identity: UserIdentity) => {
        setError(null)
        try {
            await save(knowledgeFormSchema.parse(value), identity)
            refresh()
            toast.add({ type: 'success', title: item ? 'Knowledge saved' : 'Knowledge added' })
            const stored = readKnowledgeDraft(instanceId)
            if (stored && !isDraftChanged(stored.values, value)) {
                clearKnowledgeDraft(instanceId)
            }
            onDone()
        } catch (saveError) {
            if (saveError instanceof HttpError && saveError.status === 404) refresh()
            if (isStale(saveError)) {
                refresh()
                setError('Someone changed this knowledge meanwhile. Cancel and edit it again.')
            } else {
                setError(errorMessage(saveError))
            }
        }
    }

    const closeIdentity = () => {
        flushSync(() => setIdentityOpen(false))
        formRef.current?.querySelector<HTMLButtonElement>('button[type=submit]')?.focus()
    }

    const form = useAppForm({
        defaultValues: draft?.values ?? base,
        validators: { onSubmit: knowledgeFormSchema },
        onSubmit: async ({ value }) => {
            if (!settings.userName) {
                setIdentityOpen(true)
                return
            }
            await submit(value, { name: settings.userName, email: settings.userEmail })
        },
    })

    const values = useSelector(form.store, (state) => state.values)
    const changed = isDraftChanged(values, base)

    useEffect(() => {
        if (changed)
            saveKnowledgeDraft(instanceId, { machineId, itemId, version, values, recovered })
        else clearKnowledgeDraft(instanceId)
    }, [changed, instanceId, machineId, itemId, version, values, recovered])

    return (
        <form.AppForm>
            <form.Subscribe selector={(state) => state.isSubmitting}>
                {(isSubmitting) => (
                    <form
                        ref={formRef}
                        noValidate
                        hidden={identityOpen}
                        aria-label={item ? 'Edit knowledge' : 'Add knowledge'}
                        onSubmit={(event) => {
                            event.preventDefault()
                            void form.handleSubmit()
                        }}
                    >
                        <fieldset
                            disabled={isSubmitting}
                            className="grid grid-cols-[minmax(0,1fr)] gap-3"
                        >
                            <div className="flex min-h-8 flex-wrap items-center justify-between gap-x-2">
                                <h3 className="shrink-0 text-sm font-medium">
                                    {item ? 'Edit knowledge' : 'Add knowledge'}
                                </h3>
                                {item?.record.editorName ? (
                                    <LastEditedBy
                                        name={item.record.editorName}
                                        email={item.record.editorEmail}
                                    />
                                ) : null}
                            </div>
                            {recovered && (
                                <Alert role="status">
                                    <AlertDescription>
                                        The original knowledge is no longer available here. Saving
                                        will create a new entry.
                                    </AlertDescription>
                                </Alert>
                            )}
                            <form.AppField name="statement">
                                {(field) => (
                                    <field.TextareaForm
                                        label="Statement"
                                        className="max-h-40 overflow-y-auto"
                                        required
                                        autoFocus={!!item}
                                        placeholder="e.g. Chamfer the nest so parts slide in without jamming."
                                        rows={3}
                                    />
                                )}
                            </form.AppField>
                            <form.Field name="buckets">
                                {(field) => (
                                    <BucketSelect
                                        buckets={buckets}
                                        error={bucketError}
                                        value={field.state.value}
                                        onChange={field.handleChange}
                                        disabled={isSubmitting}
                                    />
                                )}
                            </form.Field>
                            {base.scope === 'multiple' ? (
                                <p className="text-muted-foreground text-sm">
                                    Multiple targets. Changes apply to all linked targets.
                                </p>
                            ) : (
                                groupId && (
                                    <form.AppField name="scope">
                                        {(field) => (
                                            <field.SelectForm
                                                label="Applies to"
                                                items={scopes}
                                                description={
                                                    field.state.value === 'group'
                                                        ? 'This knowledge applies to all instances of this assembly group.'
                                                        : base.scope === 'group'
                                                          ? 'Other instances will no longer show this knowledge.'
                                                          : undefined
                                                }
                                            />
                                        )}
                                    </form.AppField>
                                )
                            )}
                            <form.AppField name="source">
                                {(field) => (
                                    <field.InputForm
                                        label="Source"
                                        placeholder="e.g. Customer meeting, 12/12/2026"
                                        autoComplete="off"
                                    />
                                )}
                            </form.AppField>
                            <form.AppField name="reference">
                                {(field) => (
                                    <field.InputForm
                                        label="Reference"
                                        placeholder="e.g. DIN EN ISO 13849-1"
                                        autoComplete="off"
                                    />
                                )}
                            </form.AppField>
                            {error ? (
                                <Alert variant="destructive">
                                    <HugeiconsIcon icon={Alert02Icon} strokeWidth={2} />
                                    <AlertTitle>That did not work</AlertTitle>
                                    <AlertDescription>{error}</AlertDescription>
                                </Alert>
                            ) : null}
                            <div className="bg-card dark:bg-sidebar bottom-0 z-10 -mx-3 flex flex-wrap items-center justify-end gap-2 border-t px-3 py-2.5 [@container(height>=280px)]:sticky">
                                {settings.userName ? (
                                    <p
                                        className="text-muted-foreground mr-auto hidden min-w-0 truncate text-xs @min-[300px]:block"
                                        title={settings.userName}
                                    >
                                        Saving as{' '}
                                        <span className="text-foreground">{settings.userName}</span>
                                    </p>
                                ) : null}
                                {item || changed ? (
                                    <Button
                                        type="button"
                                        variant="outline"
                                        size="sm"
                                        onClick={() => {
                                            clearKnowledgeDraft(instanceId)
                                            onDone()
                                        }}
                                    >
                                        Cancel
                                    </Button>
                                ) : null}
                                <SubscribeForm
                                    size="sm"
                                    disabled={!changed || !values.statement.trim()}
                                >
                                    {item ? 'Save' : 'Add'}
                                </SubscribeForm>
                            </div>
                        </fieldset>
                    </form>
                )}
            </form.Subscribe>
            {identityOpen ? (
                <IdentityPanel
                    submitLabel={item ? 'Save knowledge' : 'Add knowledge'}
                    onSaved={async (identity) => {
                        await submit(form.state.values, identity)
                        closeIdentity()
                    }}
                    onCancel={closeIdentity}
                />
            ) : null}
        </form.AppForm>
    )
}

type IdentityPanelProps = {
    submitLabel: string
    onSaved: (identity: UserIdentity) => Promise<void>
    onCancel: () => void
}

function IdentityPanel({ submitLabel, onSaved, onCancel }: IdentityPanelProps) {
    const focusRef = useCallback((panel: HTMLElement | null) => {
        panel?.querySelector('input')?.focus()
    }, [])
    const titleId = useId()

    return (
        <section ref={focusRef} aria-labelledby={titleId} className="grid gap-3 pb-3">
            <h3 id={titleId} className="flex min-h-8 items-center text-sm font-medium">
                Who is editing?
            </h3>
            <UserIdentityForm submitLabel={submitLabel} onSaved={onSaved} onCancel={onCancel} />
        </section>
    )
}
