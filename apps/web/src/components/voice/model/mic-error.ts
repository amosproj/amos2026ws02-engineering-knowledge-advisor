/** What to tell the user when the mic could not be opened. */
export function micErrorTitle(error: unknown) {
    const name = error instanceof Error ? error.name : undefined
    if (name === 'NotAllowedError') return 'Allow the microphone in the browser to use voice input.'
    if (name === 'NotFoundError') return 'No microphone found.'
    return 'The microphone could not be started. Another app may be using it.'
}
