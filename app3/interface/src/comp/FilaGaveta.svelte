<script>
  // Fila sempre à mão: barra embaixo com o que está rodando; abre para ver/cancelar/pausar
  import { app, clipeAtual, ESTADOS, tempo } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import { slide, fade } from 'svelte/transition'
  import Progresso from './Progresso.svelte'
  import Botao from './Botao.svelte'
  import Icone from './Icone.svelte'
  let aberta = $state(false)
  const atual = $derived(clipeAtual())
  const espera = $derived(app.fila.ordem.map((id) => app.clipes[id]).filter(Boolean))
  const temAlgo = $derived(!!atual || espera.length > 0)
  const p = $derived(atual?.progresso)
</script>
{#if temAlgo}
  <div class="gaveta" transition:slide={{ duration: 280 }}>
    {#if aberta}
      <div class="lista" transition:slide={{ duration: 240 }}>
        {#each espera as c, i (c.id)}
          <div class="item" in:fade={{ duration: 160 }}>
            <span class="pos num">{i + 1}</span>
            <span class="nome">{c.nome}</span>
            <span class="muted">{c.ajustes?.estab?.proporcao}{c.ajustes?.cor?.ativa ? ' · com cor' : ''}</span>
            <Botao tipo="sutil" tam="p" icone="x" onclick={() => post('clipes/cancelar', { id: c.id })}>Tirar</Botao>
          </div>
        {/each}
        {#if !espera.length}<div class="muted vazio">Nada esperando depois deste.</div>{/if}
      </div>
    {/if}
    <div class="barra">
      <button class="abre" onclick={() => (aberta = !aberta)} title="Ver a fila">
        <Icone nome="fila" /><b class="num">{espera.length + (atual ? 1 : 0)}</b>
      </button>
      <div class="agora">
        {#if atual}
          <div class="t">
            <b>{atual.nome}</b>
            <span class="muted">{ESTADOS[atual.estado]?.txt}{p?.pct != null ? ` · ${Math.round(p.pct)}%` : ''}{p?.eta ? ` · falta ${tempo(p.eta)}` : ''}</span>
          </div>
          <Progresso pct={p?.pct ?? null} alto={5} />
        {:else}
          <div class="t"><span class="muted">{app.fila.pausada ? 'Fila pausada' : 'Preparando…'}</span></div>
        {/if}
      </div>
      <Botao tipo="fantasma" tam="p" icone={app.fila.pausada ? 'play' : 'pausa'} onclick={() => post('fila/pausar', { sim: !app.fila.pausada })}>
        {app.fila.pausada ? 'Continuar' : 'Pausar'}
      </Botao>
      <Botao tipo="perigo" tam="p" icone="x" onclick={() => post('clipes/cancelar', {})}>Cancelar tudo</Botao>
    </div>
  </div>
{/if}
<style>
  .gaveta { border-top: 1px solid var(--linha); background: rgba(13, 18, 26, .92); backdrop-filter: blur(16px); }
  .barra { display: flex; align-items: center; gap: 14px; padding: 12px 20px; }
  .abre { display: flex; align-items: center; gap: 8px; height: 36px; padding: 0 12px; border-radius: 10px; border: 1px solid var(--linha);
    background: var(--surf2); color: var(--texto); }
  .abre:hover { background: var(--surf3); }
  .agora { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
  .t { display: flex; gap: 10px; align-items: baseline; white-space: nowrap; overflow: hidden; }
  .lista { max-height: 260px; overflow: auto; padding: 8px 20px 0; }
  .item { display: flex; align-items: center; gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--linha); }
  .pos { width: 22px; color: var(--dim); }
  .nome { font-weight: 600; flex: 1; }
  .vazio { padding: 10px 0; }
</style>
