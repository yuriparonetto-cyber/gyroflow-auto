<script>
  import Icone from './Icone.svelte'
  // tipo: primario | fantasma | perigo | sutil ; tam: p | m | g
  let { tipo = 'fantasma', tam = 'm', icone = null, onclick, desativado = false, titulo = '', children } = $props()
</script>
<button class="b {tipo} {tam}" {onclick} disabled={desativado} title={titulo}>
  {#if icone}<Icone nome={icone} tam={tam === 'p' ? 14 : 16} />{/if}
  {#if children}<span>{@render children()}</span>{/if}
</button>
<style>
  .b {
    display: inline-flex; align-items: center; gap: 8px; border: 1px solid var(--linha); border-radius: 999px;
    background: var(--surf2); color: var(--texto); font-weight: 600; white-space: nowrap;
    transition: transform var(--rapido) var(--suave), background var(--medio) var(--suave),
      border-color var(--medio) var(--suave), box-shadow var(--medio) var(--suave), opacity var(--medio);
  }
  .p { height: 28px; padding: 0 12px; font-size: 12px; }
  .m { height: 36px; padding: 0 16px; font-size: 13px; }
  .g { height: 44px; padding: 0 22px; font-size: 14px; }
  .b:hover:not(:disabled) { background: var(--surf3); border-color: var(--linha2); }
  .b:active:not(:disabled) { transform: scale(.97); }
  .b:disabled { opacity: .4; }
  .primario { background: var(--grad); border-color: transparent; color: #fff; box-shadow: var(--sombra-viva); }
  .primario:hover:not(:disabled) { background: var(--grad); filter: brightness(1.08); border-color: transparent; }
  .perigo { color: var(--erro); background: rgba(248, 113, 113, .08); border-color: rgba(248, 113, 113, .3); }
  .perigo:hover:not(:disabled) { background: rgba(248, 113, 113, .16); border-color: rgba(248, 113, 113, .5); }
  .sutil { background: transparent; border-color: transparent; color: var(--muted); }
  .sutil:hover:not(:disabled) { background: var(--surf2); color: var(--texto); border-color: transparent; }
</style>
