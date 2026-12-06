<script>
  let { ligado = $bindable(false), onchange, titulo = '' } = $props()
  function troca() { ligado = !ligado; onchange?.(ligado) }
</script>
<button class="t" class:on={ligado} onclick={troca} role="switch" aria-checked={ligado} title={titulo}><i></i></button>
<style>
  .t { width: 42px; height: 24px; border-radius: 99px; border: 1px solid var(--linha2); background: var(--surf3); padding: 0;
    position: relative; transition: background var(--medio) var(--suave), border-color var(--medio); flex: none; }
  .t i { position: absolute; top: 2px; left: 2px; width: 18px; height: 18px; border-radius: 50%; background: var(--muted);
    transition: transform var(--medio) var(--mola), background var(--medio); }
  .on { background: var(--grad); border-color: transparent; }
  .on i { transform: translateX(18px); background: #fff; }
</style>
