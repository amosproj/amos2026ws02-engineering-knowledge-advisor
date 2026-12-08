import { useSelector } from '@tanstack/react-form'

import { Button, useAppForm, useSettings } from '@components'
import { SubscribeForm } from '@components/forms/subscribe-form'

import { userIdentitySchema, type UserIdentity } from '../models/settings-model'

type UserIdentityFormProps = {
    submitLabel?: string
    onSaved?: (identity: UserIdentity) => void | Promise<void>
    onCancel?: () => void
}

export function UserIdentityForm({
    submitLabel = 'Save',
    onSaved,
    onCancel,
}: UserIdentityFormProps) {
    const { settings, update } = useSettings()

    const form = useAppForm({
        defaultValues: { name: settings.userName, email: settings.userEmail },
        validators: { onSubmit: userIdentitySchema },
        onSubmit: async ({ value }) => {
            const identity = userIdentitySchema.parse(value)
            update({ userName: identity.name, userEmail: identity.email })
            await onSaved?.(identity)
        },
    })

    const changed = useSelector(
        form.store,
        ({ values }) =>
            values.name.trim() !== settings.userName || values.email.trim() !== settings.userEmail,
    )

    return (
        <form.AppForm>
            <form
                noValidate
                aria-label="Your identity"
                className="grid gap-3"
                onSubmit={(event) => {
                    event.preventDefault()
                    void form.handleSubmit()
                }}
            >
                <form.AppField name="name">
                    {(field) => (
                        <field.InputForm
                            label="Name"
                            required
                            autoComplete="name"
                            placeholder="e.g. Max Muster"
                        />
                    )}
                </form.AppField>
                <form.AppField name="email">
                    {(field) => (
                        <field.InputForm
                            label="Email"
                            type="email"
                            autoComplete="email"
                            placeholder="e.g. max.muster@example.com"
                        />
                    )}
                </form.AppField>
                <p className="text-muted-foreground text-xs">
                    Others see your name and email as the last editor of the knowledge you save.
                    This browser remembers them for you.
                </p>
                <div className="flex justify-end gap-2">
                    {onCancel ? (
                        <form.Subscribe selector={(state) => state.isSubmitting}>
                            {(isSubmitting) => (
                                <Button
                                    type="button"
                                    variant="outline"
                                    size="sm"
                                    disabled={isSubmitting}
                                    onClick={onCancel}
                                >
                                    Cancel
                                </Button>
                            )}
                        </form.Subscribe>
                    ) : null}
                    <SubscribeForm size="sm" disabled={!changed}>
                        {submitLabel}
                    </SubscribeForm>
                </div>
            </form>
        </form.AppForm>
    )
}
