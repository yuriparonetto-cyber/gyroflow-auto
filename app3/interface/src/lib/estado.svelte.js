// Estado da interface: espelho do núcleo, atualizado pelos eventos ao vivo.
import { get, ouvir, post } from './api.js'

export const app = $state({
  pronto: false,
  conectado: false,
  versao: '',
  teste: false,
  plataforma: '',
  prefs: {},
  padrao: {},
  motores: {},             // últimos ajustes de estabilização de cada motor
  predef: [],              // predefinições salvas: [{id, nome, motor, estab}]
  ativo: null,
  projetos: [],
  clipes: {},
  fila: { ordem: [], atual: null, atuais: [], pausada: false },
  cartoes: [],
  historico: [],
  tela: 'inicio',          // inicio | projeto | historico | ajustes
  clipeAberto: null,       // editor aberto por cima da tela
  excluir: null,           // confirmação aberta: { tipo: 'clipe' | 'projeto', id, nome }
  toasts: [],
  sinais: [],              // pode tirar o cartão? [{ id, nome, tom: nao|livre|pode, fase, motivo, cids, copiados }]
  entregas: [],            // estabilizados indo para a raiz do cartão: [{ id, nome, fase: depois|copiando|ejetando, n, total, arquivo, pct, falta }]
  atualizacao: null,       // {v, fase: nova|baixando|esperando|instalando|erro, pct, motivo} quando há versão nova publicada
  versaoDepois: null,      // a pessoa clicou Depois nesta versão: a faixa some e fica só o botão do menu
  gyro: { achou: true, loja: false },   // Gyroflow instalado; loja = o da App Store (só lê dentro da pasta dele)
  hsp: { suporta: false, instalado: false, permissao: false },   // HyperSmooth Pro (GoPro Player)
  flowfpv: false,          // motor FlowFPV (só Mac)
  luts: [],                // LUTs carregados pela pessoa (.cube)
})

export async function carregar() {
  const f = await get('foto')
  Object.assign(app, {
    versao: f.versao, teste: !!f.teste, plataforma: f.plataforma, prefs: f.prefs, padrao: f.padrao, motores: f.motores || {}, predef: f.predef || [], ativo: f.ativo,
    projetos: f.projetos, fila: f.fila, cartoes: f.cartoes, entregas: f.entregas || [], sinais: f.sinais || [], atualizacao: f.atualizacao, hsp: f.hsp || app.hsp, flowfpv: !!f.flowfpv, luts: f.luts || [], gyro: f.gyro || app.gyro,
    clipes: Object.fromEntries(f.clipes.map((c) => [c.id, c])),
  })
  try {
    const h = await get('historico', { n: 200 })
    app.historico = h.linhas.map(linhaParaItem).filter(Boolean)
  } catch { /* sem histórico ainda */ }
  if (!app.pronto && f.veio_de) toast(`FlowFPV atualizado para a versão ${f.versao}.`, 'ok', null, 8)
  app.pronto = true
}

function linhaParaItem(l) {
  const m = l.match(/^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s+(.*)$/)
  if (!m) return null
  const t = new Date(m[1].replace(' ', 'T')).getTime() / 1000
  const nivel = /erro/i.test(m[2]) ? 'erro' : /aviso/i.test(m[2]) ? 'aviso' : 'info'
  return { t, msg: m[2], nivel }
}

const upsert = (lista, item, chave = 'id') => {
  const i = lista.findIndex((x) => x[chave] === item[chave])
  if (i >= 0) lista[i] = { ...lista[i], ...item }
  else lista.push(item)
}

export function iniciarEventos() {
  return ouvir(({ tipo, dados: d }) => {
    switch (tipo) {
      case 'clipe': {
        const ant = app.clipes[d.id]
        app.clipes[d.id] = { ...d, progresso: d.progresso ?? (ant?.estado === d.estado ? ant?.progresso : undefined) }
        break
      }
      case 'progresso':
        if (app.clipes[d.id]) app.clipes[d.id].progresso = { etapa: d.etapa, pct: d.pct, eta: d.eta }
        break
      case 'clipe_removido': delete app.clipes[d.id]; break
      case 'projeto': upsert(app.projetos, d); break
      case 'projeto_removido':
        app.projetos = app.projetos.filter((p) => p.id !== d.id)
        for (const c of Object.values(app.clipes)) if (c.projeto === d.id) delete app.clipes[c.id]
        break
      case 'ativo': app.ativo = d.id; break
      case 'padrao': app.padrao = d; break
      case 'motores': app.motores = d; break
      case 'predef': app.predef = d; break
      case 'prefs': app.prefs = d; break
      case 'fila': app.fila = d; break
      case 'atualizacao': app.atualizacao = d.v ? d : null; break
      case 'historico':
        if (d.nivel !== 'detalhe') {
          app.historico.push(d)
          if (app.historico.length > 400) app.historico.splice(0, app.historico.length - 400)
        }
        break
      case 'cartao': upsert(app.cartoes, d); break
      case 'cartao_ejetado': {
        const denovo = { txt: 'Ejetar', fn: () => ejetar(d.id) }
        if (d.ok) toast((d.copiados ? `${copiados(d.copiados)}. ` : '') + `Cartão ${d.nome} ejetado. Pode tirar.`, 'ok', null, 8)
        else if (d.faltam) toast(`O cartão ${d.nome} continua conectado: ${d.faltam} vídeo${d.faltam > 1 ? 's' : ''} dele não terminou${d.faltam > 1 ? 'ram' : ''}.`, 'info', denovo, 12)
        else toast(`Não consegui ejetar o cartão ${d.nome}: ${d.motivo}.`, 'erro', denovo, 15)
        break
      }
      case 'entregas': app.entregas = d; break
      case 'sinais': app.sinais = d; break
      case 'cartao_entregue':
        if (d.motivo) toast(`Cartão ${d.nome}: ${d.motivo}.`, 'erro', null, 15)
        else if (d.copiados && !d.ejeta) toast(`${copiados(d.copiados)} ${d.nome}.`, 'ok', { txt: 'Ejetar', fn: () => ejetar(d.id) }, 12)
        break
      case 'cartao_saiu':
      case 'cartao_ignorado':
      case 'cartao_importando':
        app.cartoes = app.cartoes.filter((c) => c.id !== d.id)
        break
    }
  }, (ok) => {
    const voltou = ok && !app.conectado && app.pronto
    app.conectado = ok
    if (voltou) carregar()   // o núcleo reiniciou: pega tudo de novo
  })
}

const copiados = (n) => `${n} vídeo${n > 1 ? 's copiados' : ' copiado'} para o cartão`
// botão Ejetar: o resultado chega pelo evento cartao_ejetado
export const ejetar = (id) => post('cartoes/ejetar', { id }).catch((e) => toast(e.message, 'erro'))

let proxToast = 1
const timersToast = new Map()
const MAX_TOASTS = 3
// a mesma mensagem de novo (clicou várias vezes) não empilha: a que já está na tela renova e mostra "×2"
export function toast(msg, tipo = 'info', acao = null, segundos = 5) {
  const igual = app.toasts.find((t) => t.msg === msg && t.tipo === tipo)
  let id
  if (igual) {
    id = igual.id
    igual.vezes = (igual.vezes || 1) + 1
    igual.acao = acao
  } else {
    id = proxToast++
    app.toasts.push({ id, msg, tipo, acao, vezes: 1, seg: segundos || 0 })
    // no máximo 3 de uma vez: sai a mais antiga
    while (app.toasts.length > MAX_TOASTS) fecharToast(app.toasts[0].id)
  }
  agendarToast(id, segundos)
  return id
}
// o relógio de cada aviso; com o mouse em cima ele para e depois segue com o tempo que faltava
function agendarToast(id, segundos) {
  const antes = timersToast.get(id)
  clearTimeout(antes?.timer)
  const t = app.toasts.find((x) => x.id === id)
  if (t) t.seg = segundos || 0
  if (!segundos) return timersToast.delete(id)
  if (antes?.pausa) return timersToast.set(id, { pausa: true, resta: segundos * 1000 })
  timersToast.set(id, { timer: setTimeout(() => fecharToast(id), segundos * 1000), fim: Date.now() + segundos * 1000 })
}
export function pausarToast(id) {
  const r = timersToast.get(id)
  if (!r || r.pausa) return
  clearTimeout(r.timer)
  timersToast.set(id, { pausa: true, resta: Math.max(0, r.fim - Date.now()) })
}
export function seguirToast(id) {
  const r = timersToast.get(id)
  if (!r?.pausa) return
  const ms = Math.max(800, r.resta)
  timersToast.set(id, { timer: setTimeout(() => fecharToast(id), ms), fim: Date.now() + ms })
}
export function fecharToast(id) {
  clearTimeout(timersToast.get(id)?.timer)
  timersToast.delete(id)
  app.toasts = app.toasts.filter((t) => t.id !== id)
}

// ---- leituras prontas para as telas
export const projetoAtivo = () => app.projetos.find((p) => p.id === app.ativo) || null
export const clipesDe = (pid) =>
  Object.values(app.clipes).filter((c) => c.projeto === pid).sort((a, b) => (a.criado || 0) - (b.criado || 0))
export const clipeAtual = () => (app.fila.atual ? app.clipes[app.fila.atual] : null)
// na exportação rápida rodam dois ao mesmo tempo
export const clipesAtuais = () =>
  (app.fila.atuais || (app.fila.atual ? [app.fila.atual] : [])).map((id) => app.clipes[id]).filter(Boolean)
// cópia dos estabilizados para o cartão acontecendo agora (ou ejetando logo depois dela)
export const entregando = () => app.entregas.filter((e) => e.fase !== 'depois')
export const trabalhando = () => app.entregas.length > 0 || Object.values(app.clipes).some((c) => ATIVOS.includes(c.estado))
export const faltaTempo = (s) => (s ? `falta ${tempo(s)}` : '')

// versão nova: baixa, instala e reabre. Vale para a faixa do alto, o menu e os Ajustes
export function atualizar() {
  app.versaoDepois = null
  return post('atualizacao/instalar').catch((e) => toast(e.message, 'erro'))
}

export const ATIVOS = ['copiando', 'na_fila', 'juntando', 'analisando', 'estabilizando', 'aplicando_cor']

const MOTORES = { flowfpv: 'FlowFPV', hsp: 'HyperSmooth Pro' }
export const nomeMotor = (m) => MOTORES[m] || 'Gyroflow'

export const ESTADOS = {
  novo: { txt: 'Não iniciado', cor: 'var(--muted)' },
  copiando: { txt: 'Copiando do cartão', cor: 'var(--azul)' },
  na_fila: { txt: 'Na fila', cor: 'var(--azul)' },
  juntando: { txt: 'Juntando partes', cor: 'var(--ciano)' },
  analisando: { txt: 'Achando decolagem e pouso', cor: 'var(--ciano)' },
  estabilizando: { txt: 'Estabilizando', cor: 'var(--violeta)' },
  aplicando_cor: { txt: 'Aplicando cor', cor: 'var(--violeta)' },
  pronto: { txt: 'Pronto', cor: 'var(--ok)' },
  desatualizado: { txt: 'Ajustes mudaram', cor: 'var(--aviso)' },
  erro: { txt: 'Deu erro', cor: 'var(--erro)' },
  cancelado: { txt: 'Cancelado', cor: 'var(--dim)' },
}

// "…/Filmes/Gyroflow Auto/Projeto" em vez do caminho inteiro
export function encurtar(p, partes = 3) {
  const v = String(p || '').split(/[\\/]/).filter(Boolean)
  return v.length > partes ? '…/' + v.slice(-partes).join('/') : String(p || '')
}

export function tempo(s) {
  s = Math.max(0, Math.round(s || 0))
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), ss = s % 60
  return h ? `${h}h${String(m).padStart(2, '0')}` : `${m}:${String(ss).padStart(2, '0')}`
}
