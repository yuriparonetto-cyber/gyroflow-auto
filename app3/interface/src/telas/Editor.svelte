<script>
  import { app, toast, tempo, ESTADOS, clipesDe } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import { fade } from 'svelte/transition'
  import { cubicOut, cubicInOut } from 'svelte/easing'
  import Botao from '../comp/Botao.svelte'
  import Etiqueta from '../comp/Etiqueta.svelte'
  import Icone from '../comp/Icone.svelte'
  import Visor from '../comp/Visor.svelte'
  import Controles from '../comp/Controles.svelte'
  let visor = $state()
  const c = $derived(app.clipes[app.clipeAberto])
  // Cada mudança vale para este clipe na hora; o aviso deixa desfazer ou levar para todos
  async function ajustar(secao, parcial, nome) {
    const antes = Object.fromEntries(Object.keys(parcial).map((k) => [k, c.ajustes[secao][k]]))
    await post('clipes/ajustar', { id: c.id, ajustes: { [secao]: parcial } })
    const id = c.id
    toast(`${nome} aplicado a ${c.nome}`, 'ok', {
      txt: 'Desfazer', fn: () => post('clipes/ajustar', { id, ajustes: { [secao]: antes } }),
    }, 4)
  }
  const fechar = () => (app.clipeAberto = null)
  // anterior / próximo vídeo do mesmo projeto (setas do cabeçalho ou Option + ← / →)
  const irmaos = $derived(c ? clipesDe(c.projeto) : [])
  const idx = $derived(c ? irmaos.findIndex((x) => x.id === c.id) : -1)
  function pular(d) {
    const alvo = irmaos[idx + d]
    if (alvo) app.clipeAberto = alvo.id
  }
  function tecla(ev) {
    if (ev.key === 'Escape') fechar()
    else if (ev.altKey && ev.key === 'ArrowLeft') { ev.preventDefault(); pular(-1) }
    else if (ev.altKey && ev.key === 'ArrowRight') { ev.preventDefault(); pular(1) }
  }

  // abre crescendo a partir do card do vídeo e fecha voltando para ele (dentro da tela do projeto)
  let ultimoId = $state(null)
  $effect(() => { if (c) ultimoId = c.id })
  function doCard(node, { id }) {
    const card = document.querySelector(`[data-clipe="${id}"]`)
    if (!card || app.tela !== 'projeto') return { duration: 220, easing: cubicOut, css: (t) => `opacity: ${t}; transform: scale(${0.97 + 0.03 * t})` }
    const a = card.getBoundingClientRect(), b = node.getBoundingClientRect()
    const sx = a.width / b.width, sy = a.height / b.height, dx = a.left - b.left, dy = a.top - b.top
    return {
      duration: 460, easing: cubicInOut,
      css: (t, u) => `transform-origin: 0 0; transform: translate(${dx * u}px, ${dy * u}px) scale(${sx + (1 - sx) * t}, ${sy + (1 - sy) * t});
        border-radius: ${14 + 6 * u}px; opacity: ${Math.min(1, 0.35 + t * 1.6)};`,
    }
  }
  const podeIniciar = $derived(c && ['novo', 'desatualizado', 'erro', 'cancelado'].includes(c.estado))
</script>
<svelte:window onkeydown={tecla} />
{#if c}
  <div class="fundo" transition:fade={{ duration: 300 }}></div>
  <div class="editor" transition:doCard={{ id: ultimoId }}>
   <div class="dentro" in:fade={{ duration: 220, delay: 260 }} out:fade={{ duration: 120 }}>
    <header>
      <div class="tit">
        <div class="caps">{c.camera} · {tempo(c.info?.duracao)} · {c.info?.largura}×{c.info?.altura}</div>
        <h2>{c.nome}</h2>
      </div>
      <Etiqueta estado={c.estado} />
      {#if irmaos.length > 1}
        <div class="navega">
          <button class="nav" onclick={() => pular(-1)} disabled={idx <= 0} title="Vídeo anterior (⌥ ←)" aria-label="Vídeo anterior">
            <span class="esq"><Icone nome="seta" tam={16} /></span>
          </button>
          <span class="num conta">{idx + 1}<span class="dim"> / {irmaos.length}</span></span>
          <button class="nav" onclick={() => pular(1)} disabled={idx >= irmaos.length - 1} title="Próximo vídeo (⌥ →)" aria-label="Próximo vídeo">
            <Icone nome="seta" tam={16} />
          </button>
        </div>
      {/if}
      <button class="x" onclick={fechar} aria-label="Fechar"><Icone nome="x" /></button>
    </header>

    <div class="corpo">
      <div class="area-visor">
        {#key c.id}<Visor clipe={c} bind:this={visor} />{/key}
      </div>
      <div class="lado">
        <Controles ajustes={c.ajustes} {ajustar} {visor} corteAuto={c.corte_auto} camera={c.camera} />
      </div>
    </div>

    <footer>
      <Botao tipo="sutil" icone="copiar" onclick={() => post('clipes/aplicar_todos', { id: c.id }).then(() => toast('Ajustes levados para todos os vídeos do projeto (e os próximos).', 'ok'))}>
        Aplicar a todos
      </Botao>
      <div class="dir">
        <Botao tipo="sutil" icone="lixo" onclick={() => (app.excluir = { tipo: 'clipe', id: c.id, nome: c.nome })}>Excluir</Botao>
        {#if c.saida}<Botao tipo="fantasma" icone="abrir" onclick={() => post('mostrar', { caminho: c.saida })}>Mostrar arquivo</Botao>{/if}
        {#if podeIniciar}
          <Botao tipo="primario" icone={c.estado === 'novo' ? 'play' : 'refazer'} onclick={() => post('clipes/estabilizar', { ids: [c.id] })}>
            {c.estado === 'novo' ? 'Estabilizar' : 'Refazer com estes ajustes'}
          </Botao>
        {:else if c.estado !== 'pronto'}
          <Botao tipo="perigo" icone="x" onclick={() => post('clipes/cancelar', { id: c.id })}>Cancelar</Botao>
        {/if}
      </div>
    </footer>
   </div>
  </div>
{/if}
<style>
  .navega { display: flex; align-items: center; gap: 6px; padding: 3px; border-radius: 999px; border: 1px solid var(--linha); background: var(--surf2); }
  .nav { width: 30px; height: 30px; border-radius: 50%; border: 0; background: transparent; color: var(--texto); display: grid; place-items: center;
    transition: background var(--rapido), transform var(--rapido), opacity var(--rapido); }
  .nav:hover:not(:disabled) { background: var(--violeta); }
  .nav:active:not(:disabled) { transform: scale(.9); }
  .nav:disabled { opacity: .3; cursor: default; }
  .esq { display: grid; transform: scaleX(-1); }
  .conta { font-size: 12px; font-weight: 700; min-width: 44px; text-align: center; }
  .conta .dim { opacity: .5; }
  .fundo { position: absolute; inset: 0; background: rgba(4, 6, 10, .6); backdrop-filter: blur(4px); z-index: 20; }
  /* janela centralizada: vídeo à esquerda, opções à direita; sai pelo X (ou Esc) */
  /* abre dentro da área do projeto (o menu lateral continua à vista) */
  .editor { position: absolute; inset: 14px; z-index: 21; will-change: transform;
    background: var(--bg2); border: 1px solid var(--linha2); border-radius: var(--r4); box-shadow: 0 30px 80px -20px #000;
    display: flex; flex-direction: column; overflow: hidden; }
  .dentro { flex: 1; min-height: 0; display: flex; flex-direction: column; }
  header { display: flex; align-items: center; gap: 14px; padding: 18px 20px 14px; }
  .tit { flex: 1; min-width: 0; }
  h2 { margin: 4px 0 0; font-size: 20px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .x { background: none; border: none; color: var(--muted); padding: 6px; border-radius: 8px; display: flex; }
  .x:hover { background: var(--surf2); color: var(--texto); }
  .corpo { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(0, 1fr) 360px; gap: 0; border-top: 1px solid var(--linha); }
  .area-visor { min-width: 0; min-height: 0; overflow: hidden; padding: 18px 20px; display: flex; flex-direction: column; justify-content: center;
    container-type: size; }
  .lado { min-height: 0; overflow: auto; border-left: 1px solid var(--linha); background: color-mix(in srgb, var(--bg2) 70%, var(--surf)); }
  .lado :global(.abas) { padding: 14px 16px 0; }
  .lado :global(.painel) { padding: 6px 16px 16px; }
  @media (max-width: 1100px) {
    .corpo { grid-template-columns: 1fr; overflow: auto; }
    .area-visor { overflow: visible; height: 62vh; flex: none; }
    .lado { border-left: none; border-top: 1px solid var(--linha); overflow: visible; }
  }
  footer { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 14px 20px; border-top: 1px solid var(--linha); }
  .dir { display: flex; gap: 8px; }
</style>
