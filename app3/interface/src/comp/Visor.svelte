<script>
  // Visor do editor: parado/arrastando = prévia na placa de vídeo (lente + giro do Gyroflow);
  // tocando = quadros renderizados pelo próprio Gyroflow (igual ao vídeo final). Cor ao vivo por cima.
  import { onDestroy } from 'svelte'
  import { get, post, arquivo } from '../lib/api.js'
  import { Previa } from '../lib/gl.js'
  import { tempo, toast } from '../lib/estado.svelte.js'
  import Icone from './Icone.svelte'
  import Helice from './Helice.svelte'
  let { clipe } = $props()

  let canvas = $state(), video = $state()
  let gl = null
  let dados = $state(null)          // lente + quadros + saída
  let carregando = $state(true)
  let preparando = $state(false)    // esperando o Gyroflow começar a entregar
  let tocando = $state(false)
  let antes = $state(false)         // mostrar o original (sem estabilizar)
  let pos = $state(0)               // ms
  let erro = $state('')
  const dur = $derived((clipe.info?.duracao || 0) * 1000)
  const fps = $derived(clipe.info?.fps || 30)
  const corte = $derived(clipe.ajustes?.corte || {})
  // recorte automático (o núcleo apaga e recalcula os feitos com uma regra antiga)
  const autoOk = $derived(corte.auto && clipe.corte_auto?.in_ms != null)
  const inMs = $derived(corte.in_ms ?? (autoOk ? clipe.corte_auto.in_ms : 0))
  const outMs = $derived(corte.out_ms ?? (autoOk ? clipe.corte_auto.out_ms : dur))
  const marcado = $derived(corte.in_ms != null)
  const corAtiva = $derived(!!clipe.ajustes?.cor?.ativa)

  // a caixa da prévia tem o formato da saída (9:16 em pé, 1:1…) e cresce até onde a janela deixa
  const PROP = { '16:9': 16 / 9, '4:3': 4 / 3, '9:16': 9 / 16, '4:5': 4 / 5, '1:1': 1 }
  const razaoFonte = $derived((clipe.info?.largura || 16) / (clipe.info?.altura || 9))
  const razao = $derived(antes ? razaoFonte
    : PROP[clipe.ajustes?.estab?.proporcao] ?? (dados?.saida ? dados.saida[0] / dados.saida[1] : razaoFonte))
  $effect(() => { razao; requestAnimationFrame(() => desenhar()) })

  // ---- abriu o clipe: garante vídeo leve e decolagem/pouso calculados (primeiro da fila)
  // (só quando troca de clipe ou quando passa a faltar algo: pedir a cada mudança do clipe virava um laço
  //  sem fim se o cálculo falhasse — ex.: Gyroflow não encontrado)
  const idClipe = $derived(clipe.id)
  const faltaPreparar = $derived(clipe.corte_auto == null || !clipe.proxy)
  $effect(() => {
    if (faltaPreparar)
      post('previa/preparar', { id: idClipe }).catch(() => {})
  })

  // ---- dados da prévia: recarrega quando a estabilização do clipe muda
  const assinaturaEstab = $derived(JSON.stringify(clipe.ajustes?.estab || {}))
  $effect(() => {
    assinaturaEstab
    const id = clipe.id
    carregando = true
    get('previa/dados', { id }).then((d) => {
      if (id !== clipe.id) return
      dados = d
      gl?.lente(d.lente)
      carregando = false
      desenhar()
    }).catch((e) => { erro = e.message; carregando = false })
  })
  // ---- cor: LUT novo a cada ajuste (rápido; ~0,1 s no núcleo)
  const assinaturaCor = $derived(JSON.stringify(clipe.ajustes?.cor || {}))
  let lutPedido = 0
  $effect(() => {
    assinaturaCor
    const n = ++lutPedido
    if (!corAtiva) { desenhar(); return }
    get('previa/lut', { id: clipe.id, p: JSON.stringify(clipe.ajustes.cor) }).then((l) => {
      if (n !== lutPedido) return
      gl?.lut(l)
      desenhar()
    })
  })
  // cor "ao vivo" enquanto arrasta um controle (o editor chama isso sem salvar)
  export function corAoVivo(params) {
    const n = ++lutPedido
    get('previa/lut', { id: clipe.id, p: JSON.stringify(params), n: 17 }).then((l) => { if (n === lutPedido) { gl?.lut(l); desenhar(true) } })
  }

  $effect(() => {
    if (!canvas || gl) return
    try { gl = new Previa(canvas) } catch (e) { erro = 'Este computador não tem WebGL2: ' + e.message }
  })

  function quadroEm(ms) {
    if (!dados?.quadros?.length) return null
    const i = Math.max(0, Math.min(dados.quadros.length - 1, Math.round((ms / 1000) * fps)))
    return dados.quadros[i]
  }

  let pedidoDesenho = false
  function desenhar(forcar = false) {
    if (!gl || !video || tocando) return
    if (pedidoDesenho && !forcar) return
    pedidoDesenho = true
    // no próximo quadro de tela; se a janela estiver tapada/minimizada (rAF segurado), por tempo
    let feito = false
    const vai = (fn) => () => { if (!feito) { feito = true; fn() } }
    const corpo = () => {
      pedidoDesenho = false
      if (!video.videoWidth) return
      const q = quadroEm(video.currentTime * 1000)
      gl.desenhar({
        img: video, modo: antes || !q ? 2 : 0, q: q ? q.slice(1, 5) : undefined, fov: q ? q[5] : 1,
        saida: dados?.saida, fonte: dados?.fonte, cor: corAtiva,
      })
    }
    requestAnimationFrame(vai(corpo))
    setTimeout(vai(corpo), 20)
  }

  // desenha já (sem esperar o próximo quadro de tela) — usado pelos testes de fidelidade
  window.gfaDesenharAgora = () => {
    const q = quadroEm(video.currentTime * 1000)
    return gl?.desenhar({ img: video, modo: antes || !q ? 2 : 0, q: q ? q.slice(1, 5) : undefined, fov: q ? q[5] : 1,
      saida: dados?.saida, fonte: dados?.fonte, cor: corAtiva })
  }

  // ---- ir para um ponto
  function ir(ms) {
    pos = Math.max(0, Math.min(dur, ms))
    if (tocando) { parar(); }
    if (video) video.currentTime = pos / 1000
  }

  // ---- tocar
  let sessao = null
  let raf = 0
  // próximo passo: no quadro de tela se vier; senão por tempo (janela tapada/minimizada não trava)
  function agendar(fn) {
    let feito = false
    const vai = () => { if (!feito) { feito = true; fn(performance.now()) } }
    raf = requestAnimationFrame(vai)
    setTimeout(vai, 34)
  }
  async function tocar() {
    if (tocando) return parar()
    if (antes) {          // original: o próprio vídeo leve toca liso
      tocando = true
      video.currentTime = pos / 1000
      await video.play()
      const passo = () => {
        if (!tocando) return
        pos = video.currentTime * 1000
        gl?.desenhar({ img: video, modo: 2, cor: corAtiva })
        if (video.ended || pos >= outMs) return parar()
        agendar(passo)
      }
      agendar(passo)
      return
    }
    tocando = true
    preparando = true
    try {
      const r = await post('previa/tocar', { id: clipe.id, ini_ms: pos })
      if (!tocando) { post('previa/parar', { token: r.token }); return }
      sessao = { ...r, passo: Math.max(1, Math.round(r.fps / 30)), prox: 1, buffer: [], fim: false, t0: null, base: pos, mostrado: 0, buscando: 0 }
      buscar()
      agendar(passoTocar)
    } catch (e) {
      tocando = preparando = false
      toast('Não consegui tocar: ' + e.message, 'erro')
    }
  }
  async function buscar() {
    const s = sessao
    while (s === sessao && !s.fim && s.buffer.length < 10 && s.buscando < 3) {
      const n = s.prox
      s.prox += s.passo
      s.buscando++
      ;(async () => {
        try {
          for (;;) {
            if (s !== sessao) return
            const r = await fetch(arquivo('').replace('/arquivo?c=&', `/quadro?token=${s.token}&n=${n}&`))
            if (r.status === 204) { await new Promise((ok) => setTimeout(ok, 25)); continue }
            if (r.status === 410 || !r.ok) { s.fim = true; return }
            const bmp = await createImageBitmap(await r.blob(), { colorSpaceConversion: 'none', premultiplyAlpha: 'none' })
            s.buffer.push({ n, bmp })
            s.buffer.sort((a, b) => a.n - b.n)
            return
          }
        } finally { s.buscando--; if (s === sessao) buscar() }
      })()
    }
  }
  function passoTocar(agora) {
    const s = sessao
    if (!tocando || !s) return
    const prox = s.buffer[0]
    if (!prox || prox.n !== s.mostrado + (s.mostrado ? s.passo : 1)) {
      if (s.fim && !s.buffer.length) return parar()
      preparando = !s.mostrado || !prox
      s.t0 = null              // esperando o Gyroflow: o relógio para
    } else {
      if (s.t0 === null) s.t0 = agora - ((s.mostrado - 1) / s.fps) * 1000
      const devido = (prox.n - 1) / s.fps * 1000
      if (agora - s.t0 >= devido) {
        s.buffer.shift()
        preparando = false
        gl?.desenhar({ img: prox.bmp, modo: 1, cor: corAtiva })
        prox.bmp.close?.()
        s.mostrado = prox.n
        pos = s.base + devido
        if (pos >= outMs) return parar()
        buscar()
      }
    }
    agendar(passoTocar)
  }
  function parar() {
    tocando = false
    preparando = false
    cancelAnimationFrame(raf)
    if (video && !video.paused) video.pause()
    if (sessao) {
      post('previa/parar', { token: sessao.token }).catch(() => {})
      sessao.buffer.forEach((b) => b.bmp.close?.())
      sessao = null
    }
    if (video) video.currentTime = pos / 1000   // volta para a prévia parada no mesmo ponto
  }
  onDestroy(() => parar())

  // ---- linha do tempo (início / fim arrastáveis; salvam sozinhos)
  let trilho = $state()
  let arrastando = $state(null)
  const xDe = (ms) => (dur ? (ms / dur) * 100 : 0)
  function msDe(e) {
    const r = trilho.getBoundingClientRect()
    return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * dur
  }
  function aperta(e) {
    const ms = msDe(e)
    const r = trilho.getBoundingClientRect()
    const perto = (v) => Math.abs((v / dur) * r.width - (e.clientX - r.left)) < 10
    arrastando = perto(inMs) ? 'in' : perto(outMs) ? 'out' : 'agulha'
    trilho.setPointerCapture(e.pointerId)
    mexe(e, ms)
  }
  let novoIn = $state(null), novoOut = $state(null)
  function mexe(e, ms = msDe(e)) {
    if (!arrastando) return
    if (arrastando === 'agulha') ir(ms)
    else if (arrastando === 'in') { novoIn = Math.min(ms, (novoOut ?? outMs) - 500); ir(novoIn) }
    else { novoOut = Math.max(ms, (novoIn ?? inMs) + 500); ir(novoOut) }
  }
  function solta() {
    if ((arrastando === 'in' || arrastando === 'out') && (novoIn != null || novoOut != null)) {
      marcar(novoIn ?? inMs, novoOut ?? outMs)
    }
    arrastando = null; novoIn = novoOut = null
  }
  function marcar(a, b) {
    post('clipes/ajustar', { id: clipe.id, ajustes: { corte: { in_ms: Math.round(a), out_ms: Math.round(b) } } })
      .then(() => toast(`Trecho marcado: ${tempo(a / 1000)} → ${tempo(b / 1000)} (salvo)`, 'ok', null, 3))
  }
  function limparCorte() {
    post('clipes/ajustar', { id: clipe.id, ajustes: { corte: { in_ms: null, out_ms: null } } })
  }

  function tecla(e) {
    if (e.target.closest?.('input, textarea') || e.altKey || e.metaKey) return
    const passo = 1000 / fps
    if (e.code === 'Space') { e.preventDefault(); tocar() }
    else if (e.key === 'i' || e.key === 'I') marcar(pos, Math.max(pos + 500, outMs))
    else if (e.key === 'o' || e.key === 'O') marcar(Math.min(inMs, pos - 500), pos)
    else if (e.key === 'ArrowLeft') { e.preventDefault(); ir(pos - (e.shiftKey ? 1000 : passo)) }
    else if (e.key === 'ArrowRight') { e.preventDefault(); ir(pos + (e.shiftKey ? 1000 : passo)) }
    else if (e.key === 'Home') ir(inMs)
    else if (e.key === 'End') ir(outMs)
  }
</script>

<svelte:window onkeydown={tecla} onresize={() => desenhar()} />

<div class="visor" data-zona="visor" style:--r={razao}>
  <canvas bind:this={canvas}></canvas>
  {#if clipe.proxy}
    <!-- svelte-ignore a11y_media_has_caption -->
    <video bind:this={video} src={arquivo(clipe.proxy)} muted playsinline preload="auto"
      onloadeddata={() => { video.currentTime = pos / 1000; desenhar() }} onseeked={() => desenhar()}></video>
  {/if}
  {#if erro}
    <!-- o erro fica sozinho no meio: sem o aviso de carregando por cima -->
  {:else if !clipe.proxy}
    <div class="aviso"><Helice tam={34} /><span>Preparando o vídeo leve para a prévia…</span></div>
  {:else if carregando || preparando}
    <div class="aviso canto"><Helice tam={18} /><span>{preparando ? 'Gyroflow preparando…' : 'Lendo o giro…'}</span></div>
  {/if}
  {#if erro}<div class="aviso erro">{erro}</div>{/if}
  <div class="selo">{antes ? 'Original' : tocando ? 'Gyroflow ao vivo' : 'Prévia estabilizada'}{corAtiva ? ' · com cor' : ''}</div>
</div>

<div class="controles">
  <button class="play" onclick={tocar} disabled={!clipe.proxy} title="Tocar / pausar (espaço)">
    <Icone nome={tocando ? 'pausa' : 'play'} tam={18} />
  </button>
  <span class="num t">{tempo(pos / 1000)} <span class="dim">/ {tempo(dur / 1000)}</span></span>
  <div class="trilho" bind:this={trilho} onpointerdown={aperta} onpointermove={mexe} onpointerup={solta} role="slider"
    aria-valuenow={pos} tabindex="-1">
    <div class="fora" style:left="0" style:width="{xDe(novoIn ?? inMs)}%"></div>
    <div class="fora" style:left="{xDe(novoOut ?? outMs)}%" style:right="0"></div>
    <div class="trecho" class:marcado style:left="{xDe(novoIn ?? inMs)}%" style:width="{xDe((novoOut ?? outMs) - (novoIn ?? inMs))}%"></div>
    <div class="alca" style:left="{xDe(novoIn ?? inMs)}%" title="Início (I)"><i></i></div>
    <div class="alca fim" style:left="{xDe(novoOut ?? outMs)}%" title="Fim (O)"><i></i></div>
    <div class="agulha" style:left="{xDe(pos)}%"></div>
  </div>
  <button class="mini" class:on={antes} onclick={() => { antes = !antes; desenhar() }} title="Ver o original">Antes</button>
</div>
<div class="legenda dim">
  {#if marcado}Trecho marcado: {tempo(inMs / 1000)} → {tempo(outMs / 1000)} · <button class="link" onclick={limparCorte}>usar o vídeo todo</button>
  {:else if autoOk}Sem decolagem e pouso: decolou em {tempo(clipe.corte_auto.decolou_ms / 1000)}, pousou em {tempo(clipe.corte_auto.pousou_ms / 1000)}. Arraste as alças para mudar.
  {:else if corte.auto && clipe.corte_auto == null}Procurando a decolagem e o pouso…
  {:else}Arraste as alças (ou I e O) para escolher o trecho. Espaço toca.{/if}
</div>

<style>
  .visor { position: relative; aspect-ratio: var(--r, 16/9); width: min(100%, calc((100cqh - 92px) * var(--r, 1.78))); margin: 0 auto;
    transition: width 320ms var(--suave); border-radius: var(--r3); background: #000; overflow: hidden; border: 1px solid var(--linha); }
  canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
  video { display: none; }
  .aviso { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; color: var(--muted); }
  .aviso.canto { inset: auto 12px 12px auto; flex-direction: row; background: rgba(0, 0, 0, .65); backdrop-filter: blur(8px); padding: 6px 12px; border-radius: 99px; font-size: 12px; }
  .aviso.erro { color: var(--erro); padding: 0 24px; text-align: center; }
  .spin { width: 26px; height: 26px; border-radius: 50%; border: 3px solid var(--surf3); border-top-color: var(--ciano); animation: gira .8s linear infinite; }
  .spin.p { width: 14px; height: 14px; border-width: 2px; }
  @keyframes gira { to { transform: rotate(360deg); } }
  .selo { position: absolute; left: 12px; top: 12px; font-size: 11.5px; font-weight: 700; color: var(--texto); background: rgba(0, 0, 0, .55);
    backdrop-filter: blur(8px); padding: 4px 10px; border-radius: 99px; }
  .controles { display: flex; align-items: center; gap: 12px; margin-top: 12px; }
  .play { width: 40px; height: 40px; border-radius: 50%; border: none; background: var(--grad); color: #fff; display: grid; place-items: center;
    box-shadow: var(--sombra-viva); transition: transform var(--rapido) var(--mola); flex: none; }
  .play:active { transform: scale(.92); }
  .play:disabled { opacity: .4; }
  .t { font-size: 12.5px; min-width: 92px; }
  .trilho { position: relative; flex: 1; height: 34px; touch-action: none; }
  .trilho::before { content: ''; position: absolute; left: 0; right: 0; top: 13px; height: 8px; border-radius: 99px; background: var(--surf3); }
  .fora { position: absolute; top: 13px; height: 8px; background: rgba(0, 0, 0, .35); border-radius: 99px; }
  .trecho { position: absolute; top: 13px; height: 8px; border-radius: 99px; background: linear-gradient(90deg, rgba(139, 92, 246, .55), rgba(34, 211, 238, .55));
    transition: left var(--medio) var(--suave), width var(--medio) var(--suave); }
  .trecho.marcado { background: var(--grad); }
  .alca { position: absolute; top: 5px; width: 12px; height: 24px; margin-left: -6px; border-radius: 4px; background: #fff; box-shadow: 0 2px 8px rgba(0, 0, 0, .5);
    transition: left var(--medio) var(--suave), transform var(--rapido) var(--mola); display: grid; place-items: center; }
  .alca i { width: 2px; height: 10px; background: var(--violeta); border-radius: 1px; }
  .alca:hover { transform: scaleY(1.12); }
  .agulha { position: absolute; top: 2px; bottom: 2px; width: 2px; margin-left: -1px; background: var(--aviso); border-radius: 1px; pointer-events: none;
    box-shadow: 0 0 8px rgba(251, 191, 36, .6); }
  .mini { height: 30px; padding: 0 12px; border-radius: 99px; border: 1px solid var(--linha2); background: var(--surf2); color: var(--muted); font-weight: 650; font-size: 12px; }
  .mini.on { background: var(--surf3); color: var(--texto); }
  .legenda { font-size: 12px; margin-top: 6px; }
  .link { background: none; border: none; color: var(--ciano); padding: 0; font-weight: 600; }
</style>
