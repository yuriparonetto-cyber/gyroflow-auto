<script>
  import { onMount } from 'svelte'
  import { fade, fly } from 'svelte/transition'
  import { app, carregar, iniciarEventos, projetoAtivo, toast, ATIVOS } from './lib/estado.svelte.js'
  import { post } from './lib/api.js'
  import Icone from './comp/Icone.svelte'
  import Logo from './comp/Logo.svelte'
  import Helice from './comp/Helice.svelte'
  import Abertura from './comp/Abertura.svelte'
  import Toasts from './comp/Toasts.svelte'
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
    return iniciarEventos()
  })

  const NAV = [['inicio', 'Início', 'inicio'], ['projeto', 'Projeto', 'pasta'], ['historico', 'Histórico', 'relogio'], ['ajustes', 'Ajustes do app', 'ajustes']]
  const proj = $derived(projetoAtivo())
  const trabalhando = $derived(Object.values(app.clipes).filter((c) => ATIVOS.includes(c.estado)).length)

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
</script>

<svelte:window ondragover={sobre} ondragleave={sai} ondrop={solta} />

<div class="app" class:monta={fase === 'voa' || fase === 'pouso'}>
  <aside>
    <div class="marca" class:voando={fase === 'logo' || fase === 'voa'}>
      <span class="pouso" bind:this={pouso}><Logo tam={36} /></span>
      <div><b>Flow<i>FPV</i></b><span class="dim">by Paroneto</span></div>
    </div>
    <div class="modo" role="radiogroup" aria-label="Modo de trabalho">
      <i class="pilula" class:dir={manual}></i>
      <button class:on={!manual} onclick={() => mudarModo('automatico')} title="Plugou o cartão ou arrastou: já sai estabilizado">Automático</button>
      <button class:on={manual} onclick={() => mudarModo('manual')} title="Arraste os vídeos, ajuste cada um e exporte quando quiser">Manual</button>
    </div>
    <nav>
      {#each NAV as [k, txt, ic]}
        <button class:on={app.tela === k} onclick={() => (app.tela = k)}>
          <Icone nome={ic} /><span>{txt}</span>
          {#if k === 'projeto' && trabalhando}<em class="num">{trabalhando}</em>{/if}
        </button>
      {/each}
    </nav>
    {#if proj}
      <div class="proj-atual">
        <div class="caps">Salvando em</div>
        <b title={proj.pasta}>{proj.nome}</b>
      </div>
    {/if}
    {#if app.atualizacao}
      <button class="nova" onclick={() => post('atualizacao/baixar', {})} title="Baixa o instalador novo; abra e instale por cima">
        <Icone nome="refazer" tam={15} /><span><b>Versão {app.atualizacao.v}</b>Clique para baixar</span>
      </button>
    {/if}
    <div class="status" class:off={!app.conectado}>
      <i></i>{app.conectado ? (trabalhando ? 'Trabalhando' : 'Ligado') : 'Reconectando…'}
    </div>
  </aside>

  <main>
    {#if !app.pronto}
      <div class="carregando">{#if !erro}<Helice tam={54} />{/if}<span>{erro ? `Não conectou ao núcleo: ${erro}` : 'Ligando…'}</span></div>
    {:else}
      {#key app.tela}
        <div class="vista" in:fly={{ y: 10, duration: 260, delay: 60 }} out:fade={{ duration: 80 }}>
          {#if app.tela === 'inicio'}<Inicio />
          {:else if app.tela === 'projeto'}<Projeto />
          {:else if app.tela === 'historico'}<Historico />
          {:else}<AjustesApp />{/if}
        </div>
      {/key}
    {/if}
    <FilaGaveta />
    <Editor />
  </main>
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
  .app { display: grid; grid-template-columns: 232px 1fr; height: 100vh; }
  aside { position: relative; display: flex; flex-direction: column; gap: 6px; padding: 18px 14px; background: var(--bg2); border-right: 1px solid var(--linha); }
  .marca { display: flex; align-items: center; gap: 10px; padding: 4px 8px 18px; }
  .marca div:last-child { display: flex; flex-direction: column; line-height: 1.2; }
  .marca span.dim { font-size: 11.5px; }
  .pouso { display: flex; flex: none; }
  .marca.voando .pouso { visibility: hidden; }
  .marca b i { font-style: normal; background: var(--grad); -webkit-background-clip: text; background-clip: text; color: transparent; }
  .logo { width: 36px; height: 36px; border-radius: 11px; display: grid; place-items: center; background: var(--grad); color: #fff; box-shadow: var(--sombra-viva); }
  .modo { position: relative; display: grid; grid-template-columns: 1fr 1fr; padding: 3px; margin: 0 4px 14px; border-radius: 12px;
    background: var(--surf); border: 1px solid var(--linha); }
  .modo button { position: relative; z-index: 1; height: 30px; border: none; background: none; color: var(--muted); font-weight: 650; font-size: 12.5px;
    border-radius: 9px; transition: color var(--medio); }
  .modo button.on { color: #fff; }
  .pilula { position: absolute; top: 3px; bottom: 3px; left: 3px; width: calc(50% - 3px); border-radius: 9px; background: var(--grad);
    box-shadow: var(--sombra-viva); transition: transform 320ms var(--suave); }
  .pilula.dir { transform: translateX(100%); }
  nav { display: flex; flex-direction: column; gap: 2px; margin-bottom: auto; }
  nav button { display: flex; align-items: center; gap: 12px; height: 40px; padding: 0 12px; border: none; border-radius: 11px; background: none;
    color: var(--muted); font-weight: 600; text-align: left; position: relative; transition: background var(--medio), color var(--medio); }
  nav button:hover { background: var(--surf); color: var(--texto); }
  nav button.on { background: var(--surf2); color: var(--texto); }
  nav button.on::before { content: ''; position: absolute; left: -14px; top: 10px; bottom: 10px; width: 3px; border-radius: 0 3px 3px 0; background: var(--grad); }
  nav span { flex: 1; }
  nav em { font-style: normal; font-size: 11px; font-weight: 700; background: var(--violeta); color: #fff; border-radius: 99px; padding: 1px 7px; }
  .proj-atual { padding: 12px; border-radius: var(--r2); background: var(--surf); border: 1px solid var(--linha); display: flex; flex-direction: column; gap: 4px; }
  .proj-atual b { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .nova { display: flex; align-items: center; gap: 10px; margin-top: 8px; padding: 10px 12px; border-radius: var(--r2); text-align: left;
    border: 1px solid rgba(139, 92, 246, .45); background: linear-gradient(120deg, rgba(139, 92, 246, .2), rgba(34, 211, 238, .08)); color: var(--texto);
    transition: border-color var(--medio); }
  .nova:hover { border-color: rgba(139, 92, 246, .8); }
  .nova span { display: flex; flex-direction: column; font-size: 12px; color: var(--muted); line-height: 1.3; }
  .nova b { color: var(--texto); font-size: 12.5px; }
  .status { display: flex; align-items: center; gap: 8px; padding: 10px 12px 2px; font-size: 12.5px; color: var(--ok); font-weight: 600; }
  .status i { width: 8px; height: 8px; border-radius: 50%; background: currentColor; box-shadow: 0 0 0 3px color-mix(in srgb, currentColor 25%, transparent); }
  .status.off { color: var(--aviso); }
  main { display: flex; flex-direction: column; min-width: 0; min-height: 0; position: relative; }
  .vista { flex: 1; overflow: auto; }
  .carregando { flex: 1; display: flex; flex-direction: column; gap: 16px; align-items: center; justify-content: center; color: var(--muted); }
  /* a tela se montando depois da abertura: cada peça entra acesa e assenta */
  .monta aside > :not(.marca), .monta nav button, .monta main :global(.tela > *), .monta .carregando { animation: monta 720ms var(--suave) both; }
  .monta nav { animation: none; }
  .monta .marca > div { animation: desliza 520ms var(--suave) 620ms both; }
  .monta .modo { animation-delay: 160ms; }
  .monta nav button:nth-child(1) { animation-delay: 240ms; }
  .monta nav button:nth-child(2) { animation-delay: 310ms; }
  .monta nav button:nth-child(3) { animation-delay: 380ms; }
  .monta nav button:nth-child(4) { animation-delay: 450ms; }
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
