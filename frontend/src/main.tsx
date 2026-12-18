
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { registerSW } from 'virtual:pwa-register'

import './index.css'
import App from './App.tsx'
import CandidateAssessment from './CandidateAssessment.tsx'
import OfferResponse from './OfferResponse.tsx'
import { resolveRoute } from './lib/routes.ts'

// Candidate pages are token-based and never require an HR login.
const route = resolveRoute(window.location.pathname)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {route.kind === 'assessment' ? (
      <CandidateAssessment token={route.token} />
    ) : route.kind === 'offer' ? (
      <OfferResponse token={route.token} />
    ) : (
      <App />
    )}
  </StrictMode>,
)

// Register the TalentOrbit PWA service worker.
const updateSW = registerSW({
  immediate: true,

  onNeedRefresh() {
    const shouldUpdate = window.confirm(
      'A new version of TalentOrbit is available. Would you like to update now?',
    )

    if (shouldUpdate) {
      void updateSW(true)
    }
  },

  onRegisterError(error) {
    console.error(
      'TalentOrbit service worker registration failed:',
      error,
    )
  },
})
