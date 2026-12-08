<script>
  import Icone from './Icone.svelte'
  // tipo: primario | fantasma | perigo | sutil ; tam: p | m | g
  let { tipo = 'fantasma', tam = 'm', icone = null, onclick, desativado = false, titulo = '', children } = $props()
</script>
<button class="b {tipo} {tam}" class:so-icone={!children} {onclick} disabled={desativado} title={titulo}>
  {#if icone}<span class="ic" class:anda={icone === 'seta' || icone === 'play'}><Icone nome={icone} tam={tam === 'p' ? 14 : 16} /></span>{/if}
  {#if children}<span class="tx">{@render children()}</span>{/if}
</button>
<style>
  .b {
    position: relative; overflow: hidden; display: inline-flex; align-items: center; justify-content: center; gap: 7px; flex: none;
    border: 1px solid var(--linha2); border-radius: 10px; background: var(--surf2); color: var(--texto);
    font-weight: 600; letter-spacing: -.005em; white-space: nowrap; box-shadow: var(--relevo), 0 1px 2px rgba(0, 0, 0, .3);
    transition: transform var(--rapido) var(--suave), background var(--rapido) ease-out, border-color var(--rapido) ease-out,
      box-shadow var(--medio) var(--suave), color var(--rapido) ease-out, opacity var(--medio);
  }
  .p { height: 28px; padding: 0 10px; font-size: 12px; border-radius: 8px; gap: 6px; }
  .m { height: 34px; padding: 0 14px; font-size: 13px; }
  .g { height: 44px; padding: 0 20px; font-size: 14.5px; border-radius: 12px; gap: 9px; }
  .so-icone.p { width: 28px; padding: 0; } .so-icone.m { width: 34px; padding: 0; } .so-icone.g { width: 44px; padding: 0; }
  .ic { display: flex; transition: transform var(--medio) var(--suave); }
  .b:hover:not(:disabled) { background: var(--surf3); border-color: #3d4658; }
  .b:hover:not(:disabled) .anda { transform: translateX(2px); }
  .b:active:not(:disabled) { transform: scale(.97); }
  .b:disabled { opacity: .4; }

  /* principal: degradê da marca, relevo em cima e um reflexo que atravessa no hover */
  .primario { background: var(--grad); border-color: transparent; color: #fff;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, .28), inset 0 -1px 0 rgba(0, 0, 0, .18), 0 10px 22px -12px rgba(109, 124, 247, .95); }
  .primario::after { content: ''; position: absolute; top: 0; bottom: 0; left: -60%; width: 45%; pointer-events: none;
    background: linear-gradient(100deg, transparent, rgba(255, 255, 255, .38), transparent); transform: skewX(-18deg) translateX(0); opacity: 0; }
  .primario:hover:not(:disabled) { background: var(--grad); border-color: transparent; transform: translateY(-1px);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, .32), inset 0 -1px 0 rgba(0, 0, 0, .18), 0 14px 26px -12px rgba(109, 124, 247, 1); }
  .primario:hover:not(:disabled)::after { animation: reflexo 700ms var(--suave); }
  .primario:active:not(:disabled) { transform: translateY(0) scale(.97); }
  @keyframes reflexo { 0% { opacity: 0; transform: skewX(-18deg) translateX(0); } 20% { opacity: 1; } 100% { opacity: 0; transform: skewX(-18deg) translateX(420%); } }

  .perigo { color: var(--erro); background: rgba(248, 113, 113, .08); border-color: rgba(248, 113, 113, .3); box-shadow: none; }
  .perigo:hover:not(:disabled) { background: rgba(248, 113, 113, .16); border-color: rgba(248, 113, 113, .55); }
  .sutil { background: transparent; border-color: transparent; color: var(--muted); box-shadow: none; }
  .sutil:hover:not(:disabled) { background: var(--surf2); color: var(--texto); border-color: transparent; }
</style>
