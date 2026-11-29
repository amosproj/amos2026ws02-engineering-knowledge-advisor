import * as React from 'react'
import { FieldLabel, InfoTip } from '../atomic/molecules'

type FormLabelProps = {
    htmlFor: string
    label: string
    required?: boolean
    info?: string
    infoId?: string
    action?: React.ReactNode
}

export function FormLabel({ htmlFor, label, required, info, infoId, action }: FormLabelProps) {
    const heading = (
        <div className="flex h-5 items-center gap-1">
            <FieldLabel htmlFor={htmlFor} className="gap-0.5">
                {label}
                {required ? <span aria-hidden>*</span> : null}
            </FieldLabel>
            {info ? (
                <InfoTip label={`More about ${label}`} descriptionId={infoId}>
                    {info}
                </InfoTip>
            ) : null}
        </div>
    )

    if (!action) return heading

    return (
        <div className="flex items-center justify-between gap-3">
            {heading}
            {action}
        </div>
    )
}
