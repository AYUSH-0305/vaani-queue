import '@fontsource-variable/anek-latin/wdth.css'
import '@fontsource-variable/anek-devanagari/wdth.css'
import '@fontsource-variable/anek-tamil/wdth.css'
import '@fontsource-variable/anek-telugu/wdth.css'
import '@fontsource-variable/anek-bangla/wdth.css'
import './styles.css'

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router'

import { App } from './App'

const root = document.getElementById('root')
if (!root) throw new Error('index.html has no #root')

const client = new QueryClient({ defaultOptions: { queries: { retry: 1 } } })

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <BrowserRouter basename="/console">
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
)
