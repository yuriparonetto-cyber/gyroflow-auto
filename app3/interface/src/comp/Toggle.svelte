<script>
  // Chave liga/desliga: a bolinha chega com um quique (toggle, transitions.dev)
  let { ligado = $bindable(false), onchange, titulo = '', desativado = false } = $props()
  let mexeu = $state(false)
  function troca() { mexeu = true; ligado = !ligado; onchange?.(ligado) }
</script>
<button class="t" class:on={ligado} class:mexeu onclick={troca} role="switch" aria-checked={ligado} title={titulo} disabled={desativado}><i></i></button>
<style>
  .t { --curso: 18px; width: 42px; height: 24px; border-radius: 99px; border: 1px solid var(--linha2); background: var(--surf3); padding: 0;
    position: relative; flex: none; transition: background var(--rapido) ease-out, border-color var(--rapido) ease-out; }
  .t i { position: absolute; top: 2px; left: 2px; width: 18px; height: 18px; border-radius: 50%; background: var(--muted);
    box-shadow: 0 1px 3px rgba(0, 0, 0, .5); transition: background var(--rapido) ease-out; }
  .t:disabled { opacity: .4; cursor: default; }
  .t:not(:disabled):active i { width: 21px; }
  .t.on:active i { margin-left: -3px; }
  .on { background: var(--grad); border-color: transparent; box-shadow: inset 0 1px 0 rgba(255, 255, 255, .25); }
  .on i { transform: translateX(var(--curso)); background: #fff; }
  .mexeu.on i { animation: liga 350ms cubic-bezier(.34, 1.35, .64, 1) both; }
  .mexeu:not(.on) i { animation: desliga 350ms cubic-bezier(.34, 1.35, .64, 1) both; }
  @keyframes liga { 0% { transform: translateX(0); } 55% { transform: translateX(calc(var(--curso) + 1.5px)); } 100% { transform: translateX(var(--curso)); } }
  @keyframes desliga { 0% { transform: translateX(var(--curso)); } 55% { transform: translateX(-1.5px); } 100% { transform: translateX(0); } }
  @media (prefers-reduced-motion: reduce) { .t i { animation: none !important; } }
</style>
