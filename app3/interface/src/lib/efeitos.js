// Movimento do app: curvas e tempos da escala transitions.dev; luz que segue o ponteiro (técnica do SpotlightCard, React Bits)
import { quintOut } from 'svelte/easing'

// entra subindo, saindo do desfoque (toast, avisos, janelas)
export function surge(node, { duration = 350, y = 16, escala = 0.97, desfoque = 2, delay = 0 } = {}) {
  return {
    duration, delay, easing: quintOut,
    css: (t, u) => `opacity: ${t}; transform: translateY(${u * y}px) scale(${escala + (1 - escala) * t}); filter: blur(${u * desfoque}px);`,
  }
}

// janela centralizada: cresce de 0,96 ao abrir e volta mais rápido ao fechar
export function janela(node, { duration = 250, delay = 0 } = {}) {
  return { duration, delay, easing: quintOut, css: (t) => `opacity: ${t}; transform: scale(${0.96 + 0.04 * t});` }
}

// use:luz — o cartão acende onde o ponteiro está (o desenho fica na classe .luz, em app.css)
export function luz(node) {
  node.classList.add('luz')
  const mover = (e) => {
    const r = node.getBoundingClientRect()
    node.style.setProperty('--lx', `${e.clientX - r.left}px`)
    node.style.setProperty('--ly', `${e.clientY - r.top}px`)
  }
  node.addEventListener('pointermove', mover)
  return { destroy: () => node.removeEventListener('pointermove', mover) }
}
