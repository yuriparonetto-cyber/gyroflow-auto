<script>
  // pct = null: animação de "trabalhando"
  let { pct = null, alto = 6, cor = 'var(--grad)' } = $props()
</script>
<div class="trilho" style:height="{alto}px">
  {#if pct === null}
    <div class="vai" style:background={cor}></div>
  {:else}
    <div class="cheio" style:width="{Math.max(2, Math.min(100, pct))}%" style:background={cor}></div>
  {/if}
</div>
<style>
  .trilho { position: relative; width: 100%; background: var(--surf3); border-radius: 99px; overflow: hidden; }
  .cheio { height: 100%; border-radius: 99px; transition: width 600ms var(--suave); position: relative; overflow: hidden; }
  .cheio::after {
    content: ''; position: absolute; inset: 0;
    background: linear-gradient(90deg, transparent, rgba(255, 255, 255, .28), transparent);
    animation: brilho 1.8s infinite; transform: translateX(-100%);
  }
  :global(html.leve) .cheio { transition: none; } :global(html.leve) .cheio::after { animation: none; }
  .vai { position: absolute; top: 0; bottom: 0; width: 35%; border-radius: 99px; animation: vai 1.3s var(--suave) infinite; }
  :global(html.leve) .vai { animation: none; left: 32%; }
  @keyframes vai { from { left: -35%; } to { left: 100%; } }
  @keyframes brilho { to { transform: translateX(100%); } }
</style>
