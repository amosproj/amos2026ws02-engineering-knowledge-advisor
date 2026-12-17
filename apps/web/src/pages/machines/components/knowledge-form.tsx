import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { useQueryClient } from '@tanstack/react-query'
import { useSelector } from '@tanstack/react-form'
import { Alert02Icon, ArrowDown01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

import {
    Alert,
    AlertDescription,
    AlertTitle,
    Button,
    Collapsible,
    CollapsibleContent,
    CollapsibleTrigger,
    DropdownMenu,
    DropdownMenuContent,
    DropdownMenuGroup,
    DropdownMenuItem,
    DropdownMenuLabel,
    DropdownMenuTrigger,
    FieldGroup,
    toast,
    useAppForm,
    useSettings,
} from '@components'
import { SubscribeForm } from '@components/forms/subscribe-form'
import { UserIdentityForm } from '@pages/settings/components/user-identity-form'
import type { UserIdentity } from '@pages/settings/models/settings-model'

import {
    FIELD_INFO,
    FIELD_LABELS,
    FIELD_PLACEHOLDERS,
    knowledgeFormSchema,
    newKnowledgeForm,
    toKnowledgeBody,
    toKnowledgeChanges,
    toKnowledgeForm,
    type KnowledgeForm as KnowledgeFormValues,
    type Topic,
} from '../models/knowledge-model'
import {
    clearKnowledgeDraft,
    isDraftChanged,
    readKnowledgeDraft,
    saveKnowledgeDraft,
} from '../models/knowledge-draft-model'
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
import { LastEditedBy } from './last-edited-by'

const ITEM_TYPE_ITEMS = [
    { value: '', label: 'No type' },
    ...ITEM_TYPES.map((type) => ({ value: type, label: type })),
]

const CONFIDENCE_ITEMS = [
    { value: '', label: 'Not set' },
    ...CONFIDENCE_LEVELS.map((level) => ({ value: level, label: level })),
]

const HIDDEN_FIELDS = [...DETAIL_FIELDS, 'confidence', 'reference'] as const

type KnowledgeFormProps = {
    instanceId: string
    machineId: string
    item?: KnowledgeItemView
    topics: Topic[]
    onDone: () => void
}

export function KnowledgeForm({ instanceId, machineId, item, topics, onDone }: KnowledgeFormProps) {
    const queryClient = useQueryClient()
    const { settings } = useSettings()
    const itemId = item?.record['@id']
    const [draft] = useState(() => {
        const stored = readKnowledgeDraft(instanceId)
        return stored?.itemId === itemId ? stored : undefined
    })
    const [base] = useState(() => toKnowledgeForm(item))
    const [error, setError] = useState<string | null>(null)
    const [topic, setTopic] = useState<Topic>()
    const [identityOpen, setIdentityOpen] = useState(false)
    const formRef = useRef<HTMLFormElement>(null)
    const [detailsOpen, setDetailsOpen] = useState(
        item !== undefined || HIDDEN_FIELDS.some((key) => draft?.values[key]),
    )
    // Version of the form values: a refetch while editing must not hide a concurrent save
    const [version] = useState(draft ? draft.version : item?.version)

    const refresh = () =>
        void queryClient.invalidateQueries({ queryKey: knowledgeItemsQueryKey(instanceId) })

    const save = async (value: KnowledgeFormValues, identity: UserIdentity) => {
        if (item) {
            await updateKnowledgeItem({
                params: { id: item.record['@id'] },
                headers: { 'If-Match': `"${version}"` },
                body: toKnowledgeChanges(value, identity),
            })
        } else {
            await createKnowledgeItem({ body: toKnowledgeBody(value, instanceId, identity) })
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
        if (changed) saveKnowledgeDraft(instanceId, { machineId, itemId, version, values })
        else clearKnowledgeDraft(instanceId)
    }, [changed, instanceId, machineId, itemId, version, values])

    const applyTopic = (next: Topic) => {
        const preset = newKnowledgeForm(next)
        setTopic(next)
        form.setFieldValue('name', preset.name)
        form.setFieldValue('itemType', preset.itemType)
    }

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
                            <div className="flex min-h-8 items-center justify-between gap-2">
                                <h3 className="shrink-0 text-sm font-medium">
                                    {item ? 'Edit knowledge' : 'Add knowledge'}
                                </h3>
                                {item?.record.editorName ? (
                                    <LastEditedBy
                                        name={item.record.editorName}
                                        email={item.record.editorEmail}
                                    />
                                ) : !item && topics.length > 0 ? (
                                    <TopicMenu topics={topics} onSelect={applyTopic} />
                                ) : null}
                            </div>
                            <form.AppField name="statement">
                                {(field) => (
                                    <field.TextareaForm
                                        label={FIELD_LABELS.statement}
                                        required
                                        autoFocus={item !== undefined}
                                        placeholder={
                                            topic?.example ||
                                            'e.g. Chamfer the nest so parts slide in without jamming.'
                                        }
                                        rows={3}
                                    />
                                )}
                            </form.AppField>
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
                            <Collapsible open={detailsOpen} onOpenChange={setDetailsOpen}>
                                <CollapsibleTrigger
                                    render={
                                        <Button
                                            type="button"
                                            variant="ghost"
                                            size="sm"
                                            className="group -ml-2"
                                        />
                                    }
                                >
                                    <HugeiconsIcon
                                        icon={ArrowDown01Icon}
                                        strokeWidth={2}
                                        data-icon="inline-start"
                                        className="-rotate-90 transition-transform group-data-panel-open:rotate-0"
                                    />
                                    More details
                                </CollapsibleTrigger>
                                <CollapsibleContent className="-mx-1 -mb-1 px-1">
                                    <FieldGroup className="gap-3 pt-2 pb-1">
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
                                </CollapsibleContent>
                            </Collapsible>
                            {error ? (
                                <Alert variant="destructive">
                                    <HugeiconsIcon icon={Alert02Icon} strokeWidth={2} />
                                    <AlertTitle>That did not work</AlertTitle>
                                    <AlertDescription>{error}</AlertDescription>
                                </Alert>
                            ) : null}
                            <div className="bg-card dark:bg-sidebar sticky bottom-0 z-10 -mx-3 flex items-center justify-end gap-2 border-t px-3 py-2.5">
                                {settings.userName ? (
                                    <p
                                        className="text-muted-foreground mr-auto min-w-0 truncate text-xs"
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
                                <SubscribeForm size="sm">{item ? 'Save' : 'Add'}</SubscribeForm>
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

function TopicMenu({ topics, onSelect }: { topics: Topic[]; onSelect: (topic: Topic) => void }) {
    return (
        <DropdownMenu>
            <DropdownMenuTrigger
                render={<Button type="button" variant="outline" size="sm" className="group" />}
            >
                Add from topic
                <HugeiconsIcon
                    icon={ArrowDown01Icon}
                    strokeWidth={2}
                    data-icon="inline-end"
                    className="transition-transform group-data-popup-open:rotate-180"
                />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="min-w-56">
                <DropdownMenuGroup>
                    <DropdownMenuLabel>Suggested topics</DropdownMenuLabel>
                    {topics.map((topic) => (
                        <DropdownMenuItem key={topic.name} onClick={() => onSelect(topic)}>
                            {topic.name}
                        </DropdownMenuItem>
                    ))}
                </DropdownMenuGroup>
            </DropdownMenuContent>
        </DropdownMenu>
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
