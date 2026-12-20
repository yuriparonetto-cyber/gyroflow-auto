<script>
  import { ESTADOS } from '../lib/estado.svelte.js'
  let { estado } = $props()
  const e = $derived(ESTADOS[estado] || { txt: estado, cor: 'var(--muted)' })
  const vivo = $derived(['copiando', 'juntando', 'analisando', 'estabilizando', 'aplicando_cor'].includes(estado))
</script>
<span class="et" style:--c={e.cor}><i class:vivo></i>{e.txt}</span>
<style>
  .et {
    display: inline-flex; align-items: center; gap: 6px; padding: 3px 9px 3px 7px; border-radius: 99px;
    font-size: 11.5px; font-weight: 600; color: var(--c);
    background: color-mix(in srgb, var(--c) 12%, transparent);
    border: 1px solid color-mix(in srgb, var(--c) 28%, transparent);
  }
  i { width: 6px; height: 6px; border-radius: 50%; background: var(--c); }
  i.vivo { animation: pulsa 1.4s ease-in-out infinite; box-shadow: 0 0 0 0 var(--c); }
  :global(html.leve) i.vivo { animation: none; box-shadow: 0 0 0 3px color-mix(in srgb, var(--c) 28%, transparent); }
  @keyframes pulsa {
    0% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--c) 60%, transparent); }
    70% { box-shadow: 0 0 0 6px transparent; }
    100% { box-shadow: 0 0 0 0 transparent; }
  }
</style>
