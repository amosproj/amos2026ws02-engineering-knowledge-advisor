import { queryOptions } from '@tanstack/react-query'
import { z } from 'zod'

import { queryMaker } from '@queries/rest/query-maker'

import { machinesQueryKey } from './machine-api'

const knowledgeCollections = z.object({
    buckets: z.array(z.string()),
    appliesTo: z.array(z.string()),
    appliesToMachine: z.array(z.string()),
    appliesToInstance: z.array(z.string()),
})

const knowledgeItemSchema = z.looseObject({
    '@id': z.string(),
    statement: z.string().optional(),
    source: z.string().optional(),
    reference: z.string().optional(),
    editorName: z.string().optional(),
    editorEmail: z.string().optional(),
    ...knowledgeCollections.shape,
})

const knowledgeItemViewSchema = z.object({
    record: knowledgeItemSchema,
    version: z.string(),
})

const writtenSchema = z.object({
    id: z.string(),
    warnings: z.array(z.string()),
    version: z.string(),
})

const knowledgeItemBody = z.object({
    '@type': z.literal('KnowledgeItem'),
    statement: z.string(),
    source: z.string().optional(),
    reference: z.string().optional(),
    editorName: z.string().optional(),
    editorEmail: z.string().optional(),
    ...knowledgeCollections.partial().shape,
})

const knowledgeItemChanges = z.object({
    statement: z.string().optional(),
    source: z.string().nullish(),
    reference: z.string().nullish(),
    editorName: z.string().nullish(),
    editorEmail: z.string().nullish(),
    ...knowledgeCollections.partial().shape,
})

export type KnowledgeItemView = z.output<typeof knowledgeItemViewSchema>
export type KnowledgeItemBody = z.input<typeof knowledgeItemBody>
export type KnowledgeItemChanges = z.input<typeof knowledgeItemChanges>

const idParams = z.object({ id: z.string() })

export const listKnowledgeItems = queryMaker({
    method: 'GET',
    path: '/v1/records',
    search: z.object({
        cls: z.literal('KnowledgeItem'),
        parentId: z.string(),
        include: z.literal('children'),
    }),
    response: z.array(knowledgeItemViewSchema),
})

export const createKnowledgeItem = queryMaker({
    method: 'POST',
    path: '/v1/records',
    body: knowledgeItemBody,
    response: writtenSchema,
})

export const updateKnowledgeItem = queryMaker({
    method: 'PATCH',
    path: '/v1/records/:id',
    params: idParams,
    body: knowledgeItemChanges,
    response: writtenSchema,
})

export const deleteKnowledgeItem = queryMaker({
    method: 'DELETE',
    path: '/v1/records/:id',
    params: idParams,
    response: z.object({ deletedIds: z.array(z.string()), markedIds: z.array(z.string()) }),
})

const bucket = z.object({ id: z.string(), displayName: z.string(), comment: z.string() })
export type Bucket = z.output<typeof bucket>

const listBuckets = queryMaker({
    method: 'GET',
    path: '/v1/ontology/buckets',
    response: z.array(bucket),
})

export const bucketsQuery = queryOptions({
    queryKey: ['ontology', 'buckets'],
    queryFn: ({ signal }) => listBuckets({ signal }),
    staleTime: Infinity,
    gcTime: Infinity,
})

export const knowledgeItemsQueryKey = [...machinesQueryKey, 'knowledge'] as const

export const knowledgeItemsQuery = (instanceId: string, groupId?: string) =>
    queryOptions({
        queryKey: [...knowledgeItemsQueryKey, instanceId, groupId],
        queryFn: async ({ signal }) => {
            const load = (parentId: string) =>
                listKnowledgeItems({
                    search: { cls: 'KnowledgeItem', parentId, include: 'children' },
                    signal,
                })
            if (!groupId) return load(instanceId)
            const [direct, shared] = await Promise.all([load(instanceId), load(groupId)])
            const ids = new Set(direct.map((item) => item.record['@id']))
            return [...direct, ...shared.filter((item) => !ids.has(item.record['@id']))]
        },
    })
