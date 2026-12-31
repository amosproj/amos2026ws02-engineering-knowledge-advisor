import { useMemo } from 'react'
import { parser, RuleType } from 'markdown-to-jsx/react'

import {
    findMachines,
    type AncestorRecord,
    type RecordAncestors,
} from '@pages/machines/query/machine-api'

import { toolHandlerFor } from '../activities/tool-registry'
import type { ChatTurn, ToolActivity } from '../chat-model'

const CITATION = /<fact-cite>([^<]*)<\/fact-cite>/g
const PART_TYPES = ['AssemblyGroup', 'AssemblyInstance']

export const citationIds = (content: string) =>
    content
        .split(',')
        .map((id) => id.trim())
        .filter(Boolean)

function collectTexts(value: unknown, texts: string[]) {
    if (Array.isArray(value)) {
        for (const item of value) collectTexts(item, texts)
    } else if (value && typeof value === 'object') {
        if ('type' in value && value.type === RuleType.text && 'text' in value) {
            texts.push(String(value.text))
        } else {
            for (const item of Object.values(value)) collectTexts(item, texts)
        }
    }
}

export function citedIds(answer: string) {
    const texts: string[] = []
    collectTexts(parser(answer, { disableParsingRawHTML: true, forceBlock: true }), texts)
    const ids = texts.flatMap((text) =>
        [...text.matchAll(CITATION)].flatMap((match) => citationIds(match[1])),
    )
    return [...new Set(ids)]
}

const resultIds = new WeakMap<ToolActivity, ReadonlySet<string>>()

function idsOf(activity: ToolActivity) {
    const cached = resultIds.get(activity)
    if (cached) return cached
    const ids = new Set(toolHandlerFor(activity).sourceIds?.(activity))
    resultIds.set(activity, ids)
    return ids
}

export function isKnownSource(turns: ChatTurn[], id: string) {
    return turns.some((turn) =>
        turn.activities.some((activity) => activity.type === 'tool' && idsOf(activity).has(id)),
    )
}

export function describeSource(ancestors: RecordAncestors) {
    const direct = new Map(
        ancestors.parents.map(({ record }): [string, AncestorRecord] => [record['@id'], record]),
    )
    return {
        record: ancestors.record,
        machines: findMachines(ancestors).map((machine) => ({
            machine,
            isTarget: direct.has(machine['@id']),
        })),
        parts: [...direct.values()].filter((record) => PART_TYPES.includes(record['@type'])),
    }
}

export function useCitationNumbers(answer: string, history: ChatTurn[]) {
    const cited = useMemo(() => citedIds(answer), [answer])
    const known = cited.filter((id) => isKnownSource(history, id)).join(',')
    return useMemo(
        () => new Map(known ? known.split(',').map((id, index) => [id, index + 1]) : []),
        [known],
    )
}
