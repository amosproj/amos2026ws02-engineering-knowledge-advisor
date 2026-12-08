export function shortenTabName(name: string) {
    const NAME_EDGE = 5
    const characters = [...name]
    if (characters.length <= NAME_EDGE * 2) return name
    return `${characters.slice(0, NAME_EDGE).join('')}…${characters.slice(-NAME_EDGE).join('')}`
}

export type PartTab = { id: string; preview: boolean }

export type PartTabs = {
    tabs: PartTab[]
    activeId: string | undefined
}

export function initialPartTabs(partId: string | undefined, pinnedIds: string[] = []): PartTabs {
    const tabs = pinnedIds.map((id) => ({ id, preview: false }))
    if (partId && !pinnedIds.includes(partId)) tabs.push({ id: partId, preview: true })
    return { tabs, activeId: partId }
}

export function openPartTab(state: PartTabs, id: string, pinned: boolean): PartTabs {
    const existing = state.tabs.find((tab) => tab.id === id)
    if (existing) {
        const tabs = pinned ? pinTab(state.tabs, id) : state.tabs
        return { tabs, activeId: id }
    }
    const tab = { id, preview: !pinned }
    const previewIndex = state.tabs.findIndex((candidate) => candidate.preview)
    if (previewIndex !== -1) {
        return { tabs: state.tabs.with(previewIndex, tab), activeId: id }
    }
    const activeIndex = state.tabs.findIndex((candidate) => candidate.id === state.activeId)
    return { tabs: state.tabs.toSpliced(activeIndex + 1, 0, tab), activeId: id }
}

export function pinPartTab(state: PartTabs, id: string): PartTabs {
    return { ...state, tabs: pinTab(state.tabs, id) }
}

export function activatePartTab(state: PartTabs, id: string | undefined): PartTabs {
    return { ...state, activeId: id }
}

export function closePartTab(state: PartTabs, id: string): PartTabs {
    const index = state.tabs.findIndex((tab) => tab.id === id)
    if (index === -1) return state
    const tabs = state.tabs.toSpliced(index, 1)
    if (state.activeId !== id) return { ...state, tabs }
    return { tabs, activeId: (tabs[index] ?? tabs[index - 1])?.id }
}

export function keepPartTabs(state: PartTabs, exists: (id: string) => boolean): PartTabs {
    return state.tabs
        .filter((tab) => !exists(tab.id))
        .reduce((current, tab) => closePartTab(current, tab.id), state)
}

function pinTab(tabs: PartTab[], id: string) {
    return tabs.map((tab) => (tab.id === id ? { ...tab, preview: false } : tab))
}
