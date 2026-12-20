// Conversa com o núcleo (servidor local). A chave vem no endereço que a janela abriu.
const params = new URLSearchParams(location.search)
const chave = params.get('chave') || sessionStorage.getItem('gfa-chave') || ''
if (chave) sessionStorage.setItem('gfa-chave', chave)

export async function get(rota, q = {}) {
  const u = new URL(`/api/${rota}`, location.origin)
  Object.entries(q).forEach(([k, v]) => u.searchParams.set(k, v))
  const r = await fetch(u, { headers: { 'X-Chave': chave } })
  const d = await r.json()
  if (!r.ok) throw new Error(d.erro || r.statusText)
  return d
}

export async function post(rota, dados = {}) {
  const r = await fetch(`/api/${rota}`, {
    method: 'POST',
    headers: { 'X-Chave': chave, 'Content-Type': 'application/json' },
    body: JSON.stringify(dados),
  })
  const d = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(d.erro || r.statusText)
  return d
}

// Endereço de um arquivo local (vídeo, miniatura) servido pelo núcleo
export const arquivo = (caminho) => `/arquivo?c=${encodeURIComponent(caminho)}&chave=${encodeURIComponent(chave)}`

// Pedaço do original lido a partir da agulha (i = -1: o começo, que diz como decodificar)
export const trecho = (f, i, de, signal) =>
  fetch(`/trecho?k=${f.k}&v=${f.v}&i=${i}&de=${de}&chave=${encodeURIComponent(chave)}`, { signal })

// Eventos ao vivo: reconecta sozinho se o núcleo reiniciar
export function ouvir(aoReceber, aoMudarConexao) {
  let es
  const abrir = () => {
    es = new EventSource(`/api/eventos?chave=${encodeURIComponent(chave)}`)
    es.onopen = () => aoMudarConexao?.(true)
    es.onerror = () => aoMudarConexao?.(false)
    es.onmessage = (m) => {
      try { aoReceber(JSON.parse(m.data)) } catch (e) { console.error(e) }
    }
  }
  abrir()
  return () => es?.close()
}

// Recursos nativos da janela (pywebview): escolher pasta etc. No navegador comum não existem.
export const nativo = () => window.pywebview?.api
