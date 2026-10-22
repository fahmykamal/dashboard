import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { AppProviders } from './app/providers'
// The grid ships the styles that size and position the resize handles. Without
// them the handle is a zero-sized span and the chart cannot be resized.
import 'react-grid-layout/css/styles.css'
import './styles/global.css'

const container = document.getElementById('root')
if (!container) {
  throw new Error('The #root element is missing from index.html.')
}

createRoot(container).render(
  <StrictMode>
    <AppProviders />
  </StrictMode>,
)
