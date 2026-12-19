import { QueryClientProvider } from '@tanstack/react-query'
import { RouterProvider } from '@tanstack/react-router'
import {
    ChatProvider,
    SettingsProvider,
    ThemeProvider,
    Toaster,
    TooltipProvider,
} from '@components'
import { VoiceProvider } from '@components/voice/voice-provider'
import { CadFileImportProvider } from '@pages/machines/components/cad-file-import-provider'
import { queryClient } from '@queries/query-config'
import { router } from '@pages/router'

export function App() {
    return (
        <SettingsProvider>
            <ThemeProvider>
                <TooltipProvider>
                    <QueryClientProvider client={queryClient}>
                        <Toaster>
                            <VoiceProvider>
                                <CadFileImportProvider>
                                    <ChatProvider>
                                        <RouterProvider
                                            router={router}
                                            context={{
                                                queryClient,
                                            }}
                                        />
                                    </ChatProvider>
                                </CadFileImportProvider>
                            </VoiceProvider>
                        </Toaster>
                    </QueryClientProvider>
                </TooltipProvider>
            </ThemeProvider>
        </SettingsProvider>
    )
}
