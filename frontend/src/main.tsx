import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryCache, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter } from 'react-router-dom'
import { ApiError } from './api/client'
import { sessionKey } from './auth/session'
import './index.css'
import App from './App.tsx'

const client = new QueryClient({
  defaultOptions: { queries: { retry: false, gcTime: 0 } },
  queryCache: new QueryCache({
    onError: (error, query) => {
      if (query.queryKey[0] !== 'session' && error instanceof ApiError &&
        (error.status === 401 || error.code === 'password_change_required')) {
        void client.invalidateQueries({ queryKey: sessionKey })
      }
    },
  }),
})

createRoot(document.getElementById('root')!).render(
  <StrictMode><QueryClientProvider client={client}><BrowserRouter><App /></BrowserRouter></QueryClientProvider></StrictMode>,
)
