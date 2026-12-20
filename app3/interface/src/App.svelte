<script>
  import { onMount } from 'svelte'
  import { fade, fly } from 'svelte/transition'
  import { app, atualizar, carregar, entregando, iniciarEventos, projetoAtivo, toast, ATIVOS } from './lib/estado.svelte.js'
  import { post } from './lib/api.js'
  import Icone from './comp/Icone.svelte'
  import Seg from './comp/Seg.svelte'
  import Logo from './comp/Logo.svelte'
  import Helice from './comp/Helice.svelte'
  import Abertura from './comp/Abertura.svelte'
  import Toasts from './comp/Toasts.svelte'
  import BarraVersao from './comp/BarraVersao.svelte'
  import Contagem from './comp/Contagem.svelte'
  import Excluir from './comp/Excluir.svelte'
  import FilaGaveta from './comp/FilaGaveta.svelte'
  import Inicio from './telas/Inicio.svelte'
  import Projeto from './telas/Projeto.svelte'
  import Historico from './telas/Historico.svelte'
  import AjustesApp from './telas/AjustesApp.svelte'
  import Editor from './telas/Editor.svelte'

  let erro = $state('')
  // abertura: 'logo' (tela cheia) → 'voa' (a logo vai para o canto e a tela se monta) → 'pouso' → 'fim'
  let fase = $state('logo')
  let pouso = $state()
  onMount(() => {
    carregar().catch((e) => (erro = e.message))
    // a janela voltou para a frente: vê se saiu versão nova (o núcleo limita a uma vez a cada 2 minutos)
    const voltou = () => post('atualizacao/procurar').catch(() => {})
    window.addEventListener('focus', voltou)
    const parar = iniciarEventos()
    return () => { window.removeEventListener('focus', voltou); parar() }
  })

  const NAV = [['inicio', 'Início', 'inicio'], ['projeto', 'Projeto', 'pasta'], ['historico', 'Histórico', 'relogio'], ['ajustes', 'Ajustes do app', 'ajustes']]
  const proj = $derived(projetoAtivo())
  // troca de tela (depois da abertura): os blocos entram em cascata
  let trocou = $state(false)
  let telaVista = app.tela
  $effect(() => { if (app.tela !== telaVista) { telaVista = app.tela; trocou = true } })
  const trabalhando = $derived(Object.values(app.clipes).filter((c) => ATIVOS.includes(c.estado)).length)
  const faixa = $derived(fase === 'fim' && app.atualizacao && app.versaoDepois !== app.atualizacao.v)
  // os avisos do alto descem junto com a faixa
  $effect(() => document.documentElement.style.setProperty('--topo', faixa ? '42px' : '0px'))

  // ---- arrastar e soltar: a zona decide o que acontece
  let arrastando = $state(false)
  let zona = $state('geral')
  let saida
  const manual = $derived(app.prefs.modo === 'manual')
  const ZONAS = $derived({
    geral: manual ? ['Soltar para adicionar', 'Entram no projeto. Ajuste e clique em Exportar.']
      : ['Soltar para estabilizar', 'Os vídeos entram no projeto e começam na hora.'],
    grade: ['Soltar para adicionar', 'Entram no projeto sem começar — ajuste antes.'],
    visor: ['Soltar para abrir', 'Entra no projeto e abre para você ver antes.'],
  })
  const mudarModo = (m) => post('prefs', { prefs: { modo: m } }).then(() => toast(m === 'manual'
    ? 'Modo manual: os vídeos entram no projeto e esperam você ajustar e exportar.'
    : 'Modo automático: cartão e vídeos arrastados já saem estabilizados.', 'ok'))
  function sobre(e) {
    if (!e.dataTransfer?.types?.includes('Files')) return
    e.preventDefault()
    clearTimeout(saida)
    arrastando = true
    zona = e.target.closest?.('[data-zona]')?.dataset.zona || 'geral'
  }
  function sai() { saida = setTimeout(() => (arrastando = false), 120) }
  function solta(e) {
    e.preventDefault()
    arrastando = false
    window.gfaZona = e.target.closest?.('[data-zona]')?.dataset.zona || 'geral'
    if (!window.pywebview) toast('Arrastar e soltar funciona na janela do app.', 'info')
  }
  window.gfaAviso = (msg) => toast(msg, 'aviso', null, 9)
  // a janela nativa entrega os caminhos completos dos arquivos soltos
  window.gfaSoltou = async (caminhos) => {
    const z = window.gfaZona || 'geral'
    const r = await post('importar', { caminhos, projeto: app.ativo, iniciar: z === 'geral' && !manual })
    if (!r.arquivos) return toast('Nenhum vídeo da GoPro ou da DJI nesses arquivos.', 'aviso')
    const partes = []
    if (r.novos) partes.push(`${r.novos} novo${r.novos > 1 ? 's' : ''}`)
    if (r.existentes?.length) partes.push(`${r.existentes.length} que já estava${r.existentes.length > 1 ? 'm' : ''} no app`)
    toast(z === 'geral' && !manual ? `Na fila: ${partes.join(' e ')}.` : `Adicionados ao projeto: ${partes.join(' e ')}.`, 'ok')
    app.tela = 'projeto'
    if (z === 'visor' && r.existentes?.length) app.clipeAberto = r.existentes[0]
  }
  // o vídeo aberto pertence à tela do projeto: saiu dela (menu, atalho…), ele fecha
  $effect(() => { if (app.tela !== 'projeto' && app.clipeAberto) app.clipeAberto = null })
  // exportando ou copiando para o cartão, a placa de vídeo é do vídeo: nada na tela fica se mexendo sem parar.
  // Animação contínua, por menor que seja, faz o sistema remontar a janela inteira a cada quadro (medido: 1/4 da GPU).
  // Vale também com a pessoa em outro programa: pode ser ele que está exportando.
  let focado = $state(true)
  $effect(() => { document.documentElement.classList.toggle('leve', !focado || trabalhando > 0 || entregando().length > 0) })
</script>

<svelte:window onblur={() => (focado = false)} onfocus={() => (focado = true)} onpointerdown={() => (focado = true)} ondragover={sobre} ondragleave={sai} ondrop={solta} />

<div class="janela">
{#if faixa}<BarraVersao />{/if}
<div class="app" class:monta={fase === 'voa' || fase === 'pouso'}>
  <aside>
    <div class="marca" class:voando={fase === 'logo' || fase === 'voa'}>
      <span class="pouso" bind:this={pouso}><Logo tam={36} /></span>
      <div><b>Flow<i>FPV</i>{#if app.teste}<span class="teste">Teste</span>{/if}</b><span class="dim">by Paroneto</span></div>
    </div>
    <div class="modo">
      <Seg viva cheio rotulo="Modo de trabalho" valor={manual ? 'manual' : 'automatico'} onchange={mudarModo}
        opcoes={[['automatico', 'Automático', null, 'Plugou o cartão ou arrastou: já sai estabilizado'],
          ['manual', 'Manual', null, 'Arraste os vídeos, ajuste cada um e exporte quando quiser']]} />
    </div>
    <div class="caps rot-nav">Menu</div>
    <nav>
      {#each NAV as [k, txt, ic]}
        <button class:on={app.tela === k} onclick={() => { app.clipeAberto = null; app.tela = k }}>
          <Icone nome={ic} /><span>{txt}</span>
          {#if k === 'projeto' && trabalhando}<em class="num">{trabalhando}</em>{/if}
        </button>
      {/each}
      <i class="ind" aria-hidden="true" style:transform="translateY({Math.max(0, NAV.findIndex((n) => n[0] === app.tela)) * 40}px)"></i>
    </nav>
    {#if proj}
      <button class="proj-atual" onclick={() => { app.clipeAberto = null; app.tela = 'projeto' }} title={proj.exportar || proj.pasta}>
        <span class="pi"><Icone nome="pasta" tam={16} /></span>
        <span class="pt"><span class="caps">Salvando em</span><b>{proj.nome}</b></span>
        <span class="ps"><Icone nome="seta" tam={14} /></span>
      </button>
    {/if}
    {#if app.atualizacao && !faixa && fase === 'fim'}
      <button class="nova" onclick={atualizar} title="Baixa, instala e abre de novo sozinho">
        <Icone nome="refazer" tam={15} /><span><b>Versão {app.atualizacao.v}</b>Atualizar agora</span>
      </button>
    {/if}
    <div class="status" class:off={!app.conectado}>
      <i></i>{app.conectado ? (trabalhando ? 'Trabalhando' : entregando().length ? 'Copiando para o cartão' : 'Ligado') : 'Reconectando…'}
    </div>
  </aside>

  <main>
    {#if !app.pronto}
      <div class="carregando">{#if !erro}<Helice tam={54} />{/if}<span>{erro ? `Não conectou ao núcleo: ${erro}` : 'Ligando…'}</span></div>
    {:else}
      <div class="vistas">
        {#key app.tela}
          <div class="vista" class:troca={trocou} out:fade={{ duration: 80 }}>
            {#if app.tela === 'inicio'}<Inicio />
            {:else if app.tela === 'projeto'}<Projeto />
            {:else if app.tela === 'historico'}<Historico />
            {:else}<AjustesApp />{/if}
          </div>
        {/key}
      </div>
    {/if}
    <FilaGaveta />
    <Editor />
  </main>
</div>
</div>

{#if fase === 'fim'}<Contagem />{/if}
<Excluir />
<Toasts />

{#if fase !== 'fim'}<Abertura pronto={app.pronto || !!erro} alvo={() => pouso} bind:fase />{/if}

{#if arrastando}
  <div class="solta" transition:fade={{ duration: 120 }}>
    <div class="msg" in:fly={{ y: 10, duration: 200 }}>
      <Icone nome={zona === 'visor' ? 'filme' : zona === 'grade' ? 'mais' : 'play'} tam={26} />
      <b>{ZONAS[zona][0]}</b><span>{ZONAS[zona][1]}</span>
    </div>
  </div>
{/if}

<style>
  .teste { display: inline-block; margin-left: 6px; padding: 1px 6px; border-radius: 6px; font-size: 9.5px; font-weight: 800;
    letter-spacing: .06em; text-transform: uppercase; color: #1a1300; background: #ffcf4a; vertical-align: 1px; }
  .janela { display: flex; flex-direction: column; height: 100vh; }
  .app { flex: 1; min-height: 0; display: grid; grid-template-columns: 232px 1fr; grid-template-rows: minmax(0, 1fr); }
  aside { position: relative; display: flex; flex-direction: column; gap: 6px; padding: 18px 12px 14px; border-right: 1px solid var(--linha);
    background: linear-gradient(180deg, #0f1218, var(--bg2) 40%); }
  .marca { display: flex; align-items: center; gap: 10px; padding: 4px 8px 16px; }
  .marca div:last-child { display: flex; flex-direction: column; line-height: 1.2; }
  .marca b { font-size: 15px; letter-spacing: -.01em; }
  .marca span.dim { font-size: 11.5px; }
  .pouso { display: flex; flex: none; }
  .marca.voando .pouso { visibility: hidden; }
  .marca b i { font-style: normal; background: var(--grad); -webkit-background-clip: text; background-clip: text; color: transparent; }
  .logo { width: 36px; height: 36px; border-radius: 11px; display: grid; place-items: center; background: var(--grad); color: #fff; box-shadow: var(--sombra-viva); }
  .modo { margin: 0 2px 12px; }
  .rot-nav { padding: 6px 12px 4px; font-size: 10px; }
  nav { position: relative; display: flex; flex-direction: column; margin-bottom: auto; }
  nav button { position: relative; z-index: 1; display: flex; align-items: center; gap: 11px; height: 40px; padding: 0 12px; border: none; border-radius: 10px; background: none;
    color: var(--muted); font-weight: 600; text-align: left; transition: color var(--rapido) ease-out; }
  nav button:hover { color: var(--texto); }
  nav button.on { color: var(--texto); }
  nav button :global(svg) { transition: transform var(--medio) var(--suave), color var(--rapido); }
  nav button:hover :global(svg) { transform: scale(1.08); }
  nav button.on :global(svg) { color: var(--ciano); }
  /* o destaque do item ativo desliza de um item para o outro */
  .ind { position: absolute; left: 0; right: 0; top: 0; height: 40px; border-radius: 10px; background: var(--surf2); border: 1px solid var(--linha);
    box-shadow: var(--relevo); pointer-events: none; transition: transform var(--medio) var(--suave); }
  .ind::before { content: ''; position: absolute; left: -13px; top: 10px; bottom: 10px; width: 3px; border-radius: 0 3px 3px 0; background: var(--grad); }
  nav span { flex: 1; }
  nav em { font-style: normal; font-size: 11px; font-weight: 700; background: var(--violeta); color: #fff; border-radius: 99px; padding: 1px 7px; }
  .proj-atual { display: flex; align-items: center; gap: 10px; padding: 10px; border-radius: var(--r2); background: var(--surf); border: 1px solid var(--linha);
    color: var(--texto); text-align: left; box-shadow: var(--relevo); transition: border-color var(--rapido), background var(--rapido); }
  .proj-atual:hover { border-color: var(--linha2); background: var(--surf2); }
  .pi { width: 30px; height: 30px; flex: none; border-radius: 8px; display: grid; place-items: center; color: var(--ciano); background: rgba(34, 211, 238, .1); }
  .pt { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; }
  .pt .caps { font-size: 9.5px; }
  .pt b { font-size: 13px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .ps { display: flex; color: var(--dim); transition: transform var(--medio) var(--suave), color var(--rapido); }
  .proj-atual:hover .ps { transform: translateX(2px); color: var(--texto); }
  .nova { display: flex; align-items: center; gap: 10px; margin-top: 8px; padding: 10px 12px; border-radius: var(--r2); text-align: left;
    border: 1px solid rgba(139, 92, 246, .45); background: linear-gradient(120deg, rgba(139, 92, 246, .2), rgba(34, 211, 238, .08)); color: var(--texto);
    transition: border-color var(--medio); }
  .nova:hover { border-color: rgba(139, 92, 246, .8); }
  .nova span { display: flex; flex-direction: column; font-size: 12px; color: var(--muted); line-height: 1.3; }
  .nova b { color: var(--texto); font-size: 12.5px; }
  .status { display: flex; align-items: center; gap: 8px; padding: 10px 12px 2px; font-size: 12px; color: var(--ok); font-weight: 600; }
  .status i { width: 7px; height: 7px; border-radius: 50%; background: currentColor; box-shadow: 0 0 0 3px rgba(52, 211, 153, .18); animation: vivo 2.4s ease-in-out infinite; }
  :global(html.leve) .status i { animation: none; }
  .status.off { color: var(--aviso); }
  .status.off i { box-shadow: 0 0 0 3px rgba(251, 191, 36, .18); }
  @keyframes vivo { 50% { opacity: .45; } }
  .vista.troca :global(.tela > *) { animation: revela 500ms var(--suave) backwards; }
  .vista.troca :global(.tela > *:nth-child(2)) { animation-delay: 40ms; }
  .vista.troca :global(.tela > *:nth-child(3)) { animation-delay: 80ms; }
  .vista.troca :global(.tela > *:nth-child(4)) { animation-delay: 120ms; }
  .vista.troca :global(.tela > *:nth-child(n + 5)) { animation-delay: 160ms; }
  main { display: flex; flex-direction: column; min-width: 0; min-height: 0; position: relative; }
  /* na troca, a tela que sai e a que entra ficam uma sobre a outra: lado a lado elas dividiam a altura e abria um vão */
  .vistas { position: relative; flex: 1; min-height: 0; }
  .vista { position: absolute; inset: 0; overflow: auto; }
  .carregando { flex: 1; display: flex; flex-direction: column; gap: 16px; align-items: center; justify-content: center; color: var(--muted); }
  /* a tela se montando depois da abertura: cada peça entra acesa e assenta */
  .monta aside > :not(.marca), .monta nav button, .monta main :global(.tela > *), .monta .carregando { animation: monta 720ms var(--suave) both; }
  .monta nav { animation: none; }
  .monta .ind { animation-delay: 240ms; }
  .monta .marca > div { animation: desliza 520ms var(--suave) 620ms both; }
  .monta .modo { animation-delay: 160ms; }
  .monta nav button:nth-child(1) { animation-delay: 240ms; }
  .monta nav button:nth-child(2) { animation-delay: 310ms; }
  .monta nav button:nth-child(3) { animation-delay: 380ms; }
  .monta nav button:nth-child(4) { animation-delay: 450ms; }
  .monta .rot-nav { animation-delay: 200ms; }
  .monta .proj-atual { animation-delay: 540ms; }
  .monta .nova { animation-delay: 600ms; }
  .monta .status { animation-delay: 660ms; }
  .monta main :global(.tela > *:nth-child(1)) { animation-delay: 260ms; }
  .monta main :global(.tela > *:nth-child(2)) { animation-delay: 380ms; }
  .monta main :global(.tela > *:nth-child(3)) { animation-delay: 500ms; }
  .monta main :global(.tela > *:nth-child(n + 4)) { animation-delay: 620ms; }
  .monta main :global(.gaveta) { animation: sobe 620ms var(--suave) 700ms both; }
  .monta aside::after { content: ''; position: absolute; top: 0; right: -1px; width: 2px; height: 100%; pointer-events: none;
    background: linear-gradient(180deg, transparent, var(--ciano) 35%, var(--violeta) 65%, transparent); animation: risca 1100ms var(--suave) 120ms both; }
  @keyframes monta { 0% { opacity: 0; transform: translateY(14px) scale(.985); filter: brightness(2.4) saturate(1.5) blur(6px); }
    55% { opacity: 1; filter: brightness(1.4) saturate(1.2) blur(0); } 100% { opacity: 1; transform: none; filter: none; } }
  @keyframes sobe { from { opacity: 0; transform: translateY(100%); } to { opacity: 1; transform: none; } }
  @keyframes desliza { from { opacity: 0; transform: translateX(-10px); } to { opacity: 1; transform: none; } }
  @keyframes risca { 0% { opacity: 0; transform: scaleY(0); transform-origin: top; } 40% { opacity: 1; } 100% { opacity: 0; transform: scaleY(1); transform-origin: top; } }
  .solta { position: fixed; inset: 0; z-index: 40; pointer-events: none; display: grid; place-items: center;
    background: radial-gradient(60% 60% at 50% 50%, rgba(139, 92, 246, .18), rgba(4, 6, 10, .55)); border: 2px dashed rgba(139, 92, 246, .6); }
  .msg { display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 24px 32px; border-radius: var(--r4);
    background: rgba(18, 24, 35, .92); border: 1px solid var(--linha2); box-shadow: var(--sombra); color: var(--ciano); }
  .msg b { color: var(--texto); font-size: 18px; }
  .msg span { color: var(--muted); }
</style>
