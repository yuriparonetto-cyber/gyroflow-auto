import { mount } from 'svelte'
import './app.css'
import App from './App.svelte'

// clique direito: sem o menu do navegador embutido (Recarregar, Voltar, Inspecionar…). Continua valendo em
// campos de texto e em texto selecionado, para copiar e colar.
document.addEventListener('contextmenu', (e) => {
  const alvo = e.target instanceof Element ? e.target : null
  if (alvo?.closest('input, textarea, [contenteditable="true"]')) return
  if (String(window.getSelection?.() || '').trim()) return
  e.preventDefault()
})

export default mount(App, { target: document.getElementById('app') })
