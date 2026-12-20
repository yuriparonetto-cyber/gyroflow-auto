// O que o painel do cartão mostra (Início, modo automático): a cor da borda, os textos e as etapas.
// Quem decide se pode tirar o cartão é o núcleo (nucleo/cartao.py, sinais). Aqui só se conta a história.
const ATIVOS = ['copiando', 'na_fila', 'juntando', 'analisando', 'estabilizando', 'aplicando_cor']
const pl = (n, um, varios) => `${n} ${n === 1 ? um : varios}`
const ORDEM = { nao: 0, pode: 1, livre: 2 }

const ETAPAS = {
  cartao: ['Cartão', 'cartao', 'GoPro ou DJI O4 Pro. O app reconhece sozinho e cria o projeto do dia.'],
  arquivos: ['Vídeos', 'filme', 'Os vídeos que você arrastou para o app.'],
  copiar: ['Copiar originais', 'copiar', 'Os originais vão para a pasta BRUTOS do projeto.'],
  estabilizar: ['Estabilizar', 'giro', 'Junta os arquivos, acha a decolagem e o pouso e estabiliza com os seus ajustes.'],
  levar: ['Levar ao cartão', 'levar', 'Os vídeos prontos vão para a raiz do cartão.'],
  ejetar: ['Ejetar', 'ejetar', 'O app ejeta o cartão sozinho. Só depois disso a borda fica verde.'],
  pronto: ['Pronto', 'ok', 'O vídeo estabilizado está na pasta do projeto, já com a cor se você ligou.'],
}

// o cartão que manda no painel: primeiro o que não pode sair, depois o que já pode
export const principal = (sinais) => [...(sinais || [])].sort((a, b) => ORDEM[a.tom] - ORDEM[b.tom])[0] || null

export function montar({ sinais = [], clipes = {}, prefs = {}, fila = {}, entregas = [], cartoes = [], acabou = false, projeto = '', agora = [] }) {
  const s = principal(sinais), manual = prefs.modo === 'manual'
  const aviso = s && cartoes.find((c) => c.id === s.id)
  const doCartao = (s?.cids || []).map((id) => clipes[id]).filter(Boolean)
  const todos = Object.values(clipes)
  // nada de cartão nesta leva (vídeos arrastados): conta os que estão na fila
  const cl = doCartao.length ? doCartao : s ? [] : todos.filter((c) => ATIVOS.includes(c.estado))
  const solto = !s && cl.length > 0
  const n = cl.length
  const entrou = cl.filter((c) => c.estado !== 'copiando' && c.brutos?.length).length
  const prontos = cl.filter((c) => c.estado === 'pronto' || c.estado === 'desatualizado').length
  const ruins = cl.filter((c) => c.estado === 'erro' || c.estado === 'cancelado').length
  const acaba = n > 0 && prontos + ruins === n
  const direto = cl.some((c) => c.brutos?.length) ? cl.some((c) => c.direto) : !prefs.guardar_brutos
  // copiando para o projeto o cartão sai logo depois da cópia: não há para onde levar os prontos
  const leva = !manual && direto && !!prefs.entregar_no_cartao, ejeta = !manual && prefs.ejetar_auto !== false
  const barra = s && entregas.find((e) => e.id === s.id)
  const f = s?.fase, fora = s?.tom === 'pode'

  // ---- etapas, na ordem em que acontecem com estes ajustes
  const semCartao = solto || (!s && acabou)          // vídeos arrastados
  const jaFeito = n ? 0 : s?.feitos || 0             // o cartão entrou já todo estabilizado
  const ks = semCartao ? ['arquivos', 'estabilizar', 'pronto']
    : jaFeito ? ['cartao', 'estabilizar', ...(s.no_cartao ? ['levar'] : []), ...(s.tom === 'livre' ? [] : ['ejetar']), 'pronto']
    : ['cartao', ...(direto ? [] : ['copiar']),
      ...(!direto && ejeta ? ['ejetar', 'estabilizar'] : ['estabilizar', ...(leva ? ['levar'] : []), ...(ejeta ? ['ejetar'] : [])]),
      'pronto']
  const soma = (estados) => cl.reduce((t, c) => t + (estados.includes(c.estado) ? (c.progresso?.pct || 0) / 100 : 0), 0)
  const est = {}
  est.arquivos = { st: 'feito' }
  est.cartao = { st: !s ? 'falta' : f === 'contagem' ? 'agora' : 'feito' }
  est.copiar = n && entrou === n ? { st: 'feito' }
    : f === 'importar' ? { st: 'erro' }
    : f === 'entrando' ? { st: 'agora', pct: n ? (entrou + soma(['copiando'])) / n : null, info: n ? `${entrou} de ${n}` : '' } : { st: 'falta' }
  const rodando = cl.some((c) => ATIVOS.includes(c.estado) && c.estado !== 'copiando')
  const andando = cl.find((c) => c.progresso?.pct != null && c.estado !== 'copiando')
  est.estabilizar = solto ? { st: 'agora', pct: andando ? andando.progresso.pct / 100 : null, info: '' }
    : n && prontos === n ? { st: 'feito' }
    : rodando ? { st: 'agora', pct: (prontos + ruins + soma(['juntando', 'analisando', 'estabilizando', 'aplicando_cor'])) / n, info: `${prontos} de ${n}` }
    : acaba && ruins ? { st: 'erro', info: `${prontos} de ${n}` } : { st: 'falta' }
  est.levar = f === 'levando' ? { st: 'agora', pct: (barra?.pct || 0) / 100, info: barra ? `${barra.n} de ${barra.total}` : '' }
    : f === 'levar' ? { st: 'erro' }
    : (fora && s.copiados) || (f === 'ejetando' && barra) || (f === 'acabou' && acaba && !ruins) ? { st: 'feito' } : { st: 'falta' }
  est.ejetar = fora ? { st: 'feito' } : f === 'ejetando' ? { st: 'agora' } : f === 'preso' ? { st: 'erro' } : { st: 'falta' }
  const fim = n > 0 && prontos === n && (!ks.includes('levar') || est.levar.st === 'feito') && (!ks.includes('ejetar') || est.ejetar.st === 'feito')
  est.pronto = { st: fim || (!s && !solto && acabou) ? 'feito' : 'falta' }
  if (jaFeito) {
    est.estabilizar = est.levar = { st: 'feito' }
    if (f === 'completo' && s.tom === 'nao') est.ejetar = { st: 'agora' }
    est.pronto = { st: s.tom === 'nao' ? 'falta' : 'feito' }
  }
  if (!s && !solto && acabou) for (const k of ks) est[k] = { st: 'feito' }
  const etapas = ks.map((k) => ({ k, t: ETAPAS[k][0], icone: ETAPAS[k][1], d: ETAPAS[k][2], pct: null, info: '', ...est[k] }))
  // o número grande: o da cópia enquanto é ela que segura o cartão; senão, o da etapa mais adiante
  const atual = (f === 'entrando' && etapas.find((e) => e.k === 'copiar')) || [...etapas].reverse().find((e) => e.st === 'agora' && e.pct != null)

  // ---- textos
  const pausa = fila.pausada ? 'Fila pausada' : null
  const nome = sinais.length > 1 && s ? ` ${s.nome}` : ''
  const feitos = jaFeito === 1 ? 'O vídeo dele já está estabilizado' : `Os ${jaFeito} vídeos dele já estão estabilizados`
  let tom = s?.tom || 'espera', titulo, sub, acao = null, acao2 = null, conta = 0
  if (s?.tom === 'nao') {
    titulo = `Não tire o cartão${nome}`
    if (f === 'entrando') sub = !direto && n ? 'Copiando os originais para o computador' : 'Preparando os vídeos…'
    else if (f === 'estabilizando') sub = pausa || 'Estabilizando direto dele'
    else if (f === 'esperando') sub = `${pausa || 'Estabilizando'}. No fim, os prontos vão para ele.`
    else if (f === 'levando') sub = 'Copiando os vídeos prontos para ele'
    else if (f === 'ejetando') { titulo = `Só um instante${nome ? ',' + nome : ''}`; sub = 'Ejetando o cartão. Espere ficar verde.' }
    else if (f === 'completo') {
      titulo = `Só um instante${nome ? ',' + nome : ''}`
      sub = `${feitos}. Ejeto sozinho quando chegar a zero.`
      conta = aviso?.ejeta || 0
      acao = { txt: 'Ejetar já', rota: 'ejetar' }
      acao2 = { txt: 'Manter conectado', rota: 'segurar' }
    }
    else if (f === 'contagem') {
      titulo = `${pl(aviso?.novos || 0, 'vídeo novo', 'vídeos novos')} no cartão${nome}`
      sub = 'Começo sozinho quando chegar a zero. Não tire o cartão.'
      conta = aviso?.comeca || 0
      acao = { txt: 'Começar já', rota: 'importar' }
      acao2 = { txt: 'Cancelar', rota: 'segurar' }
    }
    else {
      titulo = `Ainda não tire o cartão${nome}`
      acao = { txt: f === 'preso' ? 'Tentar de novo' : 'Ejetar o cartão', rota: 'ejetar' }
      if (f === 'faltou') sub = `${pl(ruins, 'vídeo não terminou', 'vídeos não terminaram')} e ele pode ser preciso para refazer.`
      else if (f === 'preso') sub = `Não consegui ejetar: ${s.motivo || 'o sistema não deixou'}.`
      else if (f === 'levar') sub = `Não copiei os vídeos prontos para ele: ${s.motivo}.`
      else sub = `A entrada dos vídeos parou: ${s.motivo || 'erro'}.`
    }
  } else if (s?.tom === 'livre') {
    titulo = `Cartão conectado${nome}`
    acao = { txt: 'Ejetar o cartão', rota: 'ejetar' }
    if (f === 'acabou') {
      if (acaba || !direto) titulo = `Terminei com o cartão${nome}`
      sub = !acaba && n ? (direto ? 'Os vídeos são lidos direto dele: deixe conectado até exportar.' : 'Os originais já estão no computador. Ejete antes de tirar.') : `${pl(prontos, 'vídeo estabilizado', 'vídeos estabilizados')}. Ejete antes de tirar.`
    } else if (jaFeito) {
      titulo = `Tudo pronto neste cartão${nome}`
      sub = `${feitos}. Ejete antes de tirar.`
    } else if (aviso?.novos) {
      titulo = `${pl(aviso.novos, 'vídeo novo', 'vídeos novos')} no cartão${nome}`
      sub = `${aviso.camera} · ${aviso.gb} GB`
      acao = { txt: manual ? 'Trazer para o projeto' : 'Começar', rota: 'importar' }
      acao2 = { txt: 'Agora não', rota: 'ignorar' }
    }
    else sub = aviso ? 'Nenhum vídeo novo nele. Ejete antes de tirar.' : 'Ejete antes de tirar.'
  } else if (fora) {
    titulo = `Pode tirar o cartão${nome}`
    acao = { txt: 'Já tirei', rota: 'dispensar' }
    if (jaFeito) {
      titulo = `Tudo pronto, pode tirar o cartão${nome}`
      sub = `${feitos}.`
    }
    else if (!n) sub = `${s.nome} já foi ejetado.`
    else if (!acaba) sub = `${pausa ? pausa + '. ' : ''}Os originais já foram copiados.`
    else if (ruins) sub = `${pl(prontos, 'vídeo pronto', 'vídeos prontos')}, ${ruins} com erro.`
    else {
      titulo = `Tudo pronto, pode tirar o cartão${nome}`
      sub = `${pl(n, 'vídeo estabilizado', 'vídeos estabilizados')}${s.copiados ? ' e copiados para o cartão' : projeto ? ` em ${projeto}` : ''}.`
      if (s.copiados && n === 1) sub = '1 vídeo estabilizado e copiado para o cartão.'
    }
  } else if (solto) {
    tom = 'solto'
    titulo = pausa || (n > 1 ? `Estabilizando ${n} vídeos` : 'Estabilizando 1 vídeo')
    sub = 'Nenhum cartão em uso.'
  } else if (acabou) {
    tom = 'solto'
    titulo = 'Tudo pronto'
    sub = 'Plugue um cartão quando quiser.'
  } else {
    titulo = 'Plugue o cartão'
    sub = manual ? 'Ou arraste vídeos. Eles entram no projeto e esperam você.' : 'GoPro ou DJI O4 Pro. É só plugar, o resto é com o FlowFPV.'
  }
  // o que está rodando neste instante, e quanto falta: uma linha só, embaixo da porcentagem
  const copiando = cl.find((c) => c.estado === 'copiando')
  const quem = f === 'levando' && barra ? { nome: barra.arquivo, falta: barra.falta }
    : f === 'entrando' && copiando ? { nome: copiando.nome, falta: copiando.progresso?.eta }
    : agora.length ? { nome: agora.map((c) => c.nome).join(' e '), falta: Math.max(...agora.map((c) => c.progresso?.eta || 0)) } : null
  const outros = s ? sinais.filter((x) => x !== s).map((x) => ({ ...x, txt: { nao: 'não tire', pode: 'pode tirar', livre: 'conectado' }[x.tom] })) : []
  return { id: s?.id, conta, quem, acao2, pausada: !!pausa, tom, fase: f || null, titulo, sub, acao, etapas, outros, pct: atual?.pct != null ? Math.min(100, Math.round(atual.pct * 100)) : null,
    corre: s?.tom === 'nao' && (!acao || f === 'contagem' || f === 'completo') && !pausa, feito: acabou && !s && !solto }
}
