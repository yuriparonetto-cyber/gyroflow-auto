<script>
  import { app, fecharToast } from '../lib/estado.svelte.js'
  import { surge } from '../lib/efeitos.js'
  import { flip } from 'svelte/animate'
  import Icone from './Icone.svelte'
  const ICONE = { info: 'brilho', ok: 'ok', erro: 'alerta', aviso: 'alerta' }
</script>
<div class="pilha">
  {#each app.toasts as t (t.id)}
    <div class="toast {t.tipo}" in:surge={{ duration: 350 }} out:surge={{ duration: 250, y: 8 }} animate:flip={{ duration: 250 }}>
      <Icone nome={ICONE[t.tipo] || 'brilho'} tam={16} />
      <span>{t.msg}</span>
      {#key t.vezes}{#if t.vezes > 1}<b class="vezes num" in:surge={{ duration: 250 }}>×{t.vezes}</b>{/if}{/key}
      {#if t.acao}<button class="acao" onclick={() => { t.acao.fn(); fecharToast(t.id) }}>{t.acao.txt}</button>{/if}
      <button class="x" onclick={() => fecharToast(t.id)} aria-label="Fechar"><Icone nome="x" tam={14} /></button>
    </div>
  {/each}
</div>
<style>
  .pilha { position: fixed; left: 252px; bottom: 84px; display: flex; flex-direction: column; gap: 10px; z-index: 50; max-width: 420px; }
  .toast { display: flex; align-items: center; gap: 10px; padding: 12px 12px 12px 14px; border-radius: var(--r2);
    background: rgba(26, 31, 40, .94); backdrop-filter: blur(14px); border: 1px solid var(--linha2); box-shadow: var(--sombra); }
  .ok { color: var(--ok); } .erro { color: var(--erro); } .aviso { color: var(--aviso); } .info { color: var(--ciano); }
  span { color: var(--texto); flex: 1; }
  .vezes { font-size: 11px; font-weight: 800; color: var(--muted); background: var(--surf3); border-radius: 99px; padding: 2px 7px; }
  .acao { background: none; border: none; color: var(--ciano); font-weight: 700; padding: 4px 6px; border-radius: 6px; }
  .acao:hover { background: var(--surf3); }
  .x { background: none; border: none; color: var(--dim); padding: 4px; display: flex; border-radius: 6px; }
  .x:hover { color: var(--texto); background: var(--surf3); }
</style>
