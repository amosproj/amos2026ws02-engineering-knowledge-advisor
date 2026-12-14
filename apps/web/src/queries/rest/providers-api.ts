import { queryOptions } from '@tanstack/react-query'
import { z } from 'zod'
import { queryMaker } from './query-maker'

const providerSchema = z.object({
    provider: z.string(),
    default_model: z.string(),
    is_default_provider: z.boolean(),
    enabled_models: z.array(z.string()),
})

export const listProviders = queryMaker({
    method: 'GET',
    path: '/v1/llm/providers',
    response: z.array(providerSchema),
})

export const providersQueryOptions = () =>
    queryOptions({
        queryKey: ['llm', 'providers'],
        queryFn: ({ signal }) => listProviders({ signal }),
    })
