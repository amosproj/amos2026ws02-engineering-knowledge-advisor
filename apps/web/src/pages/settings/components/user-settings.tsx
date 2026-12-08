import { toast, useSettings } from '@components'

import { SettingsSection } from './settings-layout'
import { UserIdentityForm } from './user-identity-form'

export function UserSettings() {
    const { settings } = useSettings()

    return (
        <SettingsSection title="Identity">
            <div className="px-5 py-4">
                <UserIdentityForm
                    key={`${settings.userName}\n${settings.userEmail}`}
                    onSaved={() => {
                        toast.add({ type: 'success', title: 'Identity saved' })
                    }}
                />
            </div>
        </SettingsSection>
    )
}
