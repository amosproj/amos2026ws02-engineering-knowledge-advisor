import { z } from 'zod'
import type { UserIdentity } from '@pages/settings/models/settings-model'
import type {
    KnowledgeItemBody,
    KnowledgeItemChanges,
    KnowledgeItemView,
} from '../query/knowledge-api'

export const scopeLabels = {
    instance: 'This instance',
    group: 'All instances',
    multiple: 'Multiple targets',
}

export function knowledgeScope({ record }: KnowledgeItemView) {
    const { appliesTo, appliesToInstance, appliesToMachine } = record
    if (appliesTo.length + appliesToInstance.length + appliesToMachine.length > 1) return 'multiple'
    return appliesTo.length ? 'group' : 'instance'
}

export const draftValues = z.object({
    statement: z.string(),
    source: z.string(),
    reference: z.string(),
    buckets: z.array(z.string()),
    scope: z.enum(['instance', 'group', 'multiple']),
})

export const knowledgeFormSchema = draftValues.extend({
    statement: z
        .string()
        .trim()
        .min(1, 'Enter the statement.')
        .max(2000, 'The statement must be 2000 characters or fewer.'),
    source: z.string().trim(),
    reference: z.string().trim().max(255, 'The reference must be 255 characters or fewer.'),
})

export type KnowledgeForm = z.output<typeof knowledgeFormSchema>

export function toKnowledgeForm(item?: KnowledgeItemView): KnowledgeForm {
    return {
        statement: item?.record.statement ?? '',
        source: item?.record.source ?? '',
        reference: item?.record.reference ?? '',
        buckets: item?.record.buckets ?? [],
        scope: item ? knowledgeScope(item) : 'instance',
    }
}

export function toKnowledgeBody(
    form: KnowledgeForm,
    instanceId: string,
    groupId: string | undefined,
    identity: UserIdentity,
): KnowledgeItemBody {
    return {
        '@type': 'KnowledgeItem',
        statement: form.statement,
        ...(form.source && { source: form.source }),
        ...(form.reference && { reference: form.reference }),
        ...(identity.name && { editorName: identity.name }),
        ...(identity.email && { editorEmail: identity.email }),
        buckets: form.buckets,
        ...(form.scope === 'group' && groupId
            ? { appliesTo: [groupId] }
            : { appliesToInstance: [instanceId] }),
    }
}

export function toKnowledgeChanges(
    form: KnowledgeForm,
    base: KnowledgeForm,
    instanceId: string,
    groupId: string | undefined,
    identity: UserIdentity,
): KnowledgeItemChanges {
    const changes: KnowledgeItemChanges = {
        statement: form.statement,
        source: form.source || null,
        reference: form.reference || null,
        editorName: identity.name || null,
        editorEmail: identity.email || null,
    }
    if (!sameBuckets(form.buckets, base.buckets)) changes.buckets = form.buckets
    if (groupId && base.scope !== 'multiple' && form.scope !== base.scope) {
        changes.appliesTo = form.scope === 'group' ? [groupId] : []
        changes.appliesToInstance = form.scope === 'instance' ? [instanceId] : []
    }
    return changes
}

export function sameBuckets(a: string[], b: string[]) {
    return a.every((id) => b.includes(id)) && b.every((id) => a.includes(id))
}
