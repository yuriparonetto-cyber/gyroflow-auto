<script>
  // Bitrate do vídeo exportado: número em Mbps, ou vazio = o mesmo do original. Um valor só para o app todo.
  import { app, toast } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import Seg from './Seg.svelte'
  let { aolado = false } = $props()      // nos controles do vídeo: botões e número à esquerda
  const MIN = 5, MAX = 400
  const salvar = (v) => post('prefs', { prefs: { bitrate_mbps: v } }).then(() => toast('Bitrate salvo.', 'ok', null, 2))
  let taxa = $state(app.prefs.bitrate_mbps || 100)
  $effect(() => { if (app.prefs.bitrate_mbps) taxa = app.prefs.bitrate_mbps })
  function gravar() {
    taxa = Math.min(MAX, Math.max(MIN, Math.round(Number(taxa) || 0)))
    if (taxa !== app.prefs.bitrate_mbps) salvar(taxa)
  }
</script>
<div class="taxa" class:aolado>
  <Seg rotulo="Bitrate do vídeo exportado" opcoes={[[false, 'Igual ao original'], [true, 'Escolher']]}
    valor={!!app.prefs.bitrate_mbps} onchange={(v) => (v ? gravar() : salvar(null))} />
  {#if app.prefs.bitrate_mbps}
    <label class="campo">
      <input type="number" min={MIN} max={MAX} step="5" bind:value={taxa} onchange={gravar}
        onkeydown={(e) => e.key === 'Enter' && e.currentTarget.blur()} aria-label="Bitrate em Mbps" />
      <span>Mbps</span>
    </label>
  {/if}
</div>
<style>
  .taxa { display: flex; flex-direction: column; align-items: flex-end; gap: 8px; flex-shrink: 0; }
  .campo { display: flex; align-items: center; gap: 8px; background: var(--bg2); border: 1px solid var(--linha); border-radius: 11px; padding: 5px 14px 5px 6px; transition: border-color var(--medio); }
  .campo:focus-within { border-color: var(--violeta); }
  .campo input { width: 74px; border: none; background: none; text-align: right; font-weight: 700; font-size: 15px; font-variant-numeric: tabular-nums; outline: none; -moz-appearance: textfield; appearance: textfield; }
  .campo input::-webkit-inner-spin-button, .campo input::-webkit-outer-spin-button { -webkit-appearance: none; margin: 0; }
  .campo span { color: var(--muted); font-weight: 650; font-size: 13px; }
  .aolado { align-items: flex-start; }
</style>
