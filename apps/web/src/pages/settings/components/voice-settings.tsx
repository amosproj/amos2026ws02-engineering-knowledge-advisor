import { useId } from 'react'

import { Button, InfoTip, Switch, useSettings } from '@components'
import { downloadPercent } from '@components/voice/model/voice-protocol'
import { useVoice } from '@components/voice/voice-context'

import type { VoiceLanguage } from '../models/settings-model'
import { SettingsRow, SettingsSection } from './settings-layout'

const languageOptions: readonly { value: VoiceLanguage; label: string }[] = [
    { value: 'auto', label: 'Automatic' },
    { value: 'de', label: 'German' },
    { value: 'en', label: 'English' },
]

const STATE_TEXT = {
    checking: 'Checking this computer...',
    'not-downloaded': 'Not downloaded (about 566 MB)',
    downloading: 'Downloading...',
    cached: 'Downloaded',
    loading: 'Loading...',
    'warming-up': 'Loading...',
    ready: 'Ready',
    error: 'Failed',
} as const

export function VoiceSettings() {
    const { settings, update } = useSettings()
    const { status, download, cancelDownload, removeModel } = useVoice()
    const languageInfoId = useId()

    if (status.state === 'unsupported') {
        return (
            <SettingsSection title="Voice input">
                <SettingsRow title="Voice model" description={status.unsupportedReason}>
                    <span className="text-muted-foreground text-sm">Not available</span>
                </SettingsRow>
            </SettingsSection>
        )
    }

    const downloaded = ['cached', 'loading', 'warming-up', 'ready'].includes(status.state)

    return (
        <SettingsSection title="Voice input">
            <SettingsRow
                title="Voice model"
                description={
                    status.state === 'downloading'
                        ? `Downloading · ${downloadPercent(status)} %`
                        : status.state === 'error'
                          ? status.error
                          : STATE_TEXT[status.state]
                }
            >
                {status.state === 'downloading' ? (
                    <Button type="button" variant="ghost" onClick={cancelDownload}>
                        Cancel
                    </Button>
                ) : downloaded ? (
                    <Button
                        type="button"
                        variant="ghost"
                        disabled={status.session !== undefined}
                        onClick={removeModel}
                    >
                        Remove model
                    </Button>
                ) : (
                    <Button
                        type="button"
                        variant="secondary"
                        disabled={status.state === 'checking'}
                        onClick={download}
                    >
                        Download
                    </Button>
                )}
            </SettingsRow>
            <SettingsRow
                title="Download the voice model automatically"
                description="Skipped on connections that save data."
            >
                <Switch
                    aria-label="Download the voice model automatically"
                    checked={settings.voiceAutoDownload}
                    onCheckedChange={(checked) => update({ voiceAutoDownload: checked })}
                />
            </SettingsRow>
            <SettingsRow
                title="Dictation language"
                info={
                    <InfoTip label="About dictation language" descriptionId={languageInfoId}>
                        Automatic detects the language from the first sentence and keeps it for the
                        rest of the dictation.
                    </InfoTip>
                }
            >
                <div
                    role="radiogroup"
                    aria-label="Dictation language"
                    aria-describedby={languageInfoId}
                    className="flex items-center gap-1"
                >
                    {languageOptions.map((option) => {
                        const selected = settings.voiceLanguage === option.value
                        return (
                            <Button
                                key={option.value}
                                type="button"
                                role="radio"
                                aria-checked={selected}
                                variant={selected ? 'secondary' : 'ghost'}
                                className={selected ? '' : 'text-muted-foreground'}
                                onClick={() => update({ voiceLanguage: option.value })}
                            >
                                {option.label}
                            </Button>
                        )
                    })}
                </div>
            </SettingsRow>
        </SettingsSection>
    )
}
