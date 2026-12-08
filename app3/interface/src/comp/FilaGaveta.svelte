<script>
  // Fila sempre à mão: barra embaixo com o que está rodando; abre para ver/cancelar/pausar
  import { app, clipesAtuais, ESTADOS, tempo, toast } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import { slide, fade } from 'svelte/transition'
  import Progresso from './Progresso.svelte'
  import Botao from './Botao.svelte'
  import Icone from './Icone.svelte'
  import Helice from './Helice.svelte'
  let aberta = $state(false)
  const atuais = $derived(clipesAtuais())
  const espera = $derived(app.fila.ordem.map((id) => app.clipes[id]).filter(Boolean))
  const temAlgo = $derived(atuais.length > 0 || espera.length > 0)
  const rapida = $derived(app.prefs.velocidade === 'rapida')
  const trocarVelocidade = () => post('prefs', { prefs: { velocidade: rapida ? 'padrao' : 'rapida' } }).then(() => toast(rapida
    ? 'Exportação padrão: um vídeo por vez.'
    : 'Exportação rápida: dois vídeos ao mesmo tempo.', 'ok', null, 3))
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
        <Icone nome="fila" /><b class="num">{espera.length + atuais.length}</b>
      </button>
      <div class="agora">
        {#each atuais as a (a.id)}
          {@const p = a.progresso}
          <div class="um">
            <div class="t">
              <b>{a.nome}</b>
              <span class="brilha">{ESTADOS[a.estado]?.txt}</span><span class="muted num">{[p?.pct != null ? `${Math.round(p.pct)}%` : '', p?.eta ? `falta ${tempo(p.eta)}` : ''].filter(Boolean).join(' · ')}</span>
            </div>
            <Progresso pct={p?.pct ?? null} alto={5} />
          </div>
        {:else}
          <div class="t prep">{#if !app.fila.pausada}<Helice tam={16} />{/if}<span class="muted">{app.fila.pausada ? 'Fila pausada' : 'Preparando…'}</span></div>
        {/each}
      </div>
      <button class="vel" class:on={rapida} onclick={trocarVelocidade}
        title={rapida ? 'Exportação rápida ligada: dois vídeos ao mesmo tempo. Clique para voltar à padrão.' : 'Exportação padrão: um vídeo por vez. Clique para a rápida (dois ao mesmo tempo).'}>
        {rapida ? 'Rápida' : 'Padrão'}
      </button>
      <Botao tipo="fantasma" tam="p" icone={app.fila.pausada ? 'play' : 'pausa'} onclick={() => post('fila/pausar', { sim: !app.fila.pausada })}>
        {app.fila.pausada ? 'Continuar' : 'Pausar'}
      </Botao>
      <Botao tipo="perigo" tam="p" icone="x" onclick={() => post('clipes/cancelar', {})}>Cancelar tudo</Botao>
    </div>
  </div>
{/if}
<style>
  .gaveta { border-top: 1px solid var(--linha); box-shadow: 0 -12px 30px -18px #000; background: rgba(13, 16, 21, .94); backdrop-filter: blur(16px); }
  .barra { display: flex; align-items: center; gap: 14px; padding: 12px 20px; }
  .abre { display: flex; align-items: center; gap: 8px; height: 36px; padding: 0 12px; border-radius: 10px; border: 1px solid var(--linha);
    background: var(--surf2); color: var(--texto); }
  .abre:hover { background: var(--surf3); }
  .agora { flex: 1; min-width: 0; display: flex; gap: 18px; }
  .um { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
  .vel { height: 28px; padding: 0 11px; border-radius: 8px; border: 1px solid var(--linha); background: var(--surf2); color: var(--muted);
    font-weight: 650; font-size: 12px; white-space: nowrap; transition: all var(--medio); }
  .vel:hover { background: var(--surf3); color: var(--texto); }
  .vel.on { background: var(--grad); color: #fff; border-color: transparent; }
  .t { display: flex; gap: 10px; align-items: baseline; white-space: nowrap; overflow: hidden; }
  .t.prep { align-items: center; gap: 8px; }
  .lista { max-height: 260px; overflow: auto; padding: 8px 20px 0; }
  .item { display: flex; align-items: center; gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--linha); }
  .pos { width: 22px; color: var(--dim); }
  .nome { font-weight: 600; flex: 1; }
  .vazio { padding: 10px 0; }
</style>
