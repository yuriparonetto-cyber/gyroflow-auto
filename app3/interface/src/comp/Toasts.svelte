<script>
  import { app, fecharToast } from '../lib/estado.svelte.js'
  import { fly } from 'svelte/transition'
  import { flip } from 'svelte/animate'
  import Icone from './Icone.svelte'
  const ICONE = { info: 'brilho', ok: 'ok', erro: 'alerta', aviso: 'alerta' }
</script>
<div class="pilha">
  {#each app.toasts as t (t.id)}
    <div class="toast {t.tipo}" in:fly={{ y: 16, duration: 260 }} out:fly={{ x: 40, duration: 200 }} animate:flip={{ duration: 220 }}>
      <Icone nome={ICONE[t.tipo] || 'brilho'} tam={16} />
      <span>{t.msg}</span>
      {#if t.acao}<button class="acao" onclick={() => { t.acao.fn(); fecharToast(t.id) }}>{t.acao.txt}</button>{/if}
      <button class="x" onclick={() => fecharToast(t.id)} aria-label="Fechar"><Icone nome="x" tam={14} /></button>
    </div>
  {/each}
</div>
<style>
  .pilha { position: fixed; left: 252px; bottom: 84px; display: flex; flex-direction: column; gap: 10px; z-index: 50; max-width: 420px; }
  .toast { display: flex; align-items: center; gap: 10px; padding: 12px 12px 12px 14px; border-radius: var(--r3);
    background: rgba(26, 34, 48, .92); backdrop-filter: blur(14px); border: 1px solid var(--linha2); box-shadow: var(--sombra); }
  .ok { color: var(--ok); } .erro { color: var(--erro); } .aviso { color: var(--aviso); } .info { color: var(--ciano); }
  span { color: var(--texto); flex: 1; }
  .acao { background: none; border: none; color: var(--ciano); font-weight: 700; padding: 4px 6px; border-radius: 6px; }
  .acao:hover { background: var(--surf3); }
  .x { background: none; border: none; color: var(--dim); padding: 4px; display: flex; border-radius: 6px; }
  .x:hover { color: var(--texto); background: var(--surf3); }
</style>
