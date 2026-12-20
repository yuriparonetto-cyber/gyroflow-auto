<script>
  // Modo automático: contagem grande antes de começar a estabilizar o cartão (na tela Início quem conta é o painel)
  import { app } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import { fade } from 'svelte/transition'
  import { janela } from '../lib/efeitos.js'
  import Botao from './Botao.svelte'
  let agora = $state(Date.now())
  const c = $derived(app.tela === 'inicio' ? null : app.cartoes.find((x) => x.comeca && x.novos))
  $effect(() => {
    if (!c) return
    agora = Date.now()
    const t = setInterval(() => (agora = Date.now()), 100)
    return () => clearInterval(t)
  })
  const resta = $derived(c ? Math.max(0, c.comeca - agora / 1000) : 0)
  const cancelar = () => post('cartoes/segurar', { id: c.id })
  const R = 88, VOLTA = 2 * Math.PI * R
  const parte = $derived(c ? Math.min(1, resta / (c.segundos || 10)) : 0)
</script>
<svelte:window onkeydown={(e) => { if (c && e.key === 'Escape') cancelar() }} />
{#if c}
  <div class="fundo" transition:fade={{ duration: 180 }}></div>
  <div class="caixa" role="dialog" aria-label="Contagem para estabilizar" in:janela={{ duration: 250 }} out:janela={{ duration: 150 }}>
    <div class="caps">{c.camera} · {c.nome}</div>
    <h2>Estabilizar {c.novos === 1 ? '1 vídeo novo' : `${c.novos} vídeos novos`}</h2>
    <div class="anel">
      <svg viewBox="0 0 200 200" aria-hidden="true">
        <defs><linearGradient id="cont" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#8b5cf6" /><stop offset="1" stop-color="#22d3ee" /></linearGradient></defs>
        <circle cx="100" cy="100" r={R} stroke="var(--linha)" />
        <circle cx="100" cy="100" r={R} stroke="url(#cont)" stroke-linecap="round" stroke-dasharray={VOLTA} stroke-dashoffset={VOLTA * (1 - parte)} />
      </svg>
      {#key Math.ceil(resta)}<b class="num">{Math.ceil(resta)}</b>{/key}
    </div>
    <p class="muted">{resta > 0 ? 'Começa sozinho quando chegar a zero' : 'Começando…'}{c.feitos ? ` · ${c.feitos} já estabilizado${c.feitos > 1 ? 's' : ''}` : ''}</p>
    <div class="acoes">
      <Botao tam="g" tipo="perigo" icone="x" onclick={cancelar}>Cancelar</Botao>
      <Botao tam="g" tipo="primario" icone="play" onclick={() => post('cartoes/importar', { id: c.id })}>Começar já</Botao>
    </div>
  </div>
{/if}
<style>
  .fundo { position: fixed; inset: 0; z-index: 80; background: rgba(4, 6, 10, .72); backdrop-filter: blur(7px); }
  .caixa { position: fixed; z-index: 81; inset: 0; margin: auto; width: min(440px, calc(100vw - 40px)); height: fit-content; padding: 28px; text-align: center;
    background: var(--surf); border: 1px solid rgba(139, 92, 246, .45); border-radius: var(--r4); box-shadow: var(--sombra-viva); }
  h2 { font-size: 24px; margin: 6px 0 18px; }
  .anel { position: relative; width: 210px; height: 210px; margin: 0 auto; display: grid; place-items: center; }
  svg { position: absolute; inset: 0; transform: rotate(-90deg); }
  circle { fill: none; stroke-width: 12; }
  .anel b { font-size: 104px; line-height: 1; font-weight: 800; letter-spacing: -.04em; animation: bate 320ms var(--mola); }
  p { margin: 16px 0 20px; }
  .acoes { display: flex; gap: 10px; justify-content: center; }
  @keyframes bate { from { transform: scale(1.22); opacity: .4; } }
</style>
