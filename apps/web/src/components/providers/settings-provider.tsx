import * as React from 'react'

import {
    DEFAULT_SETTINGS,
    parseStoredSettings,
    type Settings,
} from '@pages/settings/models/settings-model'

const STORAGE_KEY = 'settings'

type SettingsContextValue = {
    settings: Omit<Settings, 'sidebarOpen'>
    update: (partial: Partial<Settings>) => void
    reset: () => void
}

const SettingsContext = React.createContext<SettingsContextValue | undefined>(undefined)
const SidebarOpenContext = React.createContext<
    { open: boolean; setOpen: (open: boolean) => void } | undefined
>(undefined)

function readStoredSettings() {
    try {
        return parseStoredSettings(localStorage.getItem(STORAGE_KEY))
    } catch {
        return DEFAULT_SETTINGS
    }
}

export function SettingsProvider({ children }: { children: React.ReactNode }) {
    const [settings, setSettings] = React.useState(readStoredSettings)

    React.useEffect(() => {
        try {
            localStorage.setItem(STORAGE_KEY, JSON.stringify(settings))
        } catch {
            // Storage unavailable: settings stay in memory for this session
        }
    }, [settings])

    React.useEffect(() => {
        const handleStorage = (event: StorageEvent) => {
            if (event.storageArea !== localStorage) return
            if (event.key !== STORAGE_KEY && event.key !== null) return
            setSettings(parseStoredSettings(event.newValue))
        }
        window.addEventListener('storage', handleStorage)
        return () => window.removeEventListener('storage', handleStorage)
    }, [])

    const update = React.useCallback((partial: Partial<Settings>) => {
        setSettings((current) => ({ ...current, ...partial }))
    }, [])

    const reset = React.useCallback(
        () =>
            setSettings(({ userName, userEmail }) => ({
                ...DEFAULT_SETTINGS,
                userName,
                userEmail,
            })),
        [],
    )

    // Keep sidebar visibility in a separate context so toggling it does not
    // rerender settings consumers such as the machine page and 3D viewer.
    const {
        theme,
        mouseProfile,
        navigationSpeed,
        invertZoom,
        zoomToCursor,
        showViewCube,
        focusOnSelect,
        selectionStyle,
        userName,
        userEmail,
    } = settings
    const generalSettings = React.useMemo(
        () => ({
            theme,
            mouseProfile,
            navigationSpeed,
            invertZoom,
            zoomToCursor,
            showViewCube,
            focusOnSelect,
            selectionStyle,
            userName,
            userEmail,
        }),
        [
            theme,
            mouseProfile,
            navigationSpeed,
            invertZoom,
            zoomToCursor,
            showViewCube,
            focusOnSelect,
            selectionStyle,
            userName,
            userEmail,
        ],
    )
    const value = React.useMemo(
        () => ({ settings: generalSettings, update, reset }),
        [generalSettings, update, reset],
    )
    const sidebarValue = React.useMemo(
        () => ({
            open: settings.sidebarOpen,
            setOpen: (open: boolean) =>
                setSettings((current) => ({ ...current, sidebarOpen: open })),
        }),
        [settings.sidebarOpen],
    )

    return (
        <SidebarOpenContext.Provider value={sidebarValue}>
            <SettingsContext.Provider value={value}>{children}</SettingsContext.Provider>
        </SidebarOpenContext.Provider>
    )
}

export function useSettings() {
    const context = React.useContext(SettingsContext)
    if (!context) throw new Error('useSettings must be used within a SettingsProvider')
    return context
}

export function useSidebarOpen() {
    const context = React.useContext(SidebarOpenContext)
    if (!context) throw new Error('useSidebarOpen must be used within a SettingsProvider')
    return context
}
