<script>
  // Seletor de opções do app todo: a pílula desliza até a opção escolhida (tabs sliding, transitions.dev).
  // opcoes: [[valor, texto, contador?, dica?], …]
  let { opcoes = [], valor, onchange, tam = 'm', viva = false, cheio = false, rotulo = '' } = $props()
  let caixa = $state()
  let pil = $state({ x: 0, y: 0, w: 0, h: 0, ok: false, anima: false })
  let mediu = false
  function medir(anima) {
    const b = caixa?.querySelector('[aria-checked="true"]')
    if (!b || !b.offsetWidth) { pil = { x: 0, y: 0, w: 0, h: 0, ok: false, anima: false }; return }
    pil = { x: b.offsetLeft, y: b.offsetTop, w: b.offsetWidth, h: b.offsetHeight, ok: true, anima }
    mediu = true
  }
  // a primeira posição (e a de quando a janela muda de tamanho) entra sem animar
  $effect(() => { valor; opcoes; if (caixa) medir(mediu) })
  $effect(() => {
    if (!caixa) return
    const ro = new ResizeObserver(() => medir(false))
    ro.observe(caixa)
    return () => ro.disconnect()
  })
</script>
<div class="seg {tam}" class:viva class:cheio bind:this={caixa} role="radiogroup" aria-label={rotulo}>
  <i class="pil" class:ok={pil.ok} class:anima={pil.anima} aria-hidden="true"
    style:width="{pil.w}px" style:height="{pil.h}px" style:transform="translate({pil.x}px, {pil.y}px)"></i>
  {#each opcoes as [v, t, n, dica] (v)}
    <button role="radio" aria-checked={v === valor} title={dica || ''} onclick={() => v !== valor && onchange?.(v)}>
      {t}{#if n != null}<span class="n num">{n}</span>{/if}
    </button>
  {/each}
</div>
<style>
  .seg { position: relative; display: inline-flex; flex-wrap: wrap; gap: 2px; padding: 3px; border-radius: 11px; flex-shrink: 0;
    background: var(--bg2); border: 1px solid var(--linha); }
  .cheio { display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; width: 100%; }
  button { position: relative; z-index: 1; display: inline-flex; align-items: center; justify-content: center; height: 30px; padding: 0 13px;
    border: 0; background: none; color: var(--muted); font-weight: 600; font-size: 12.5px; border-radius: 8px; white-space: nowrap;
    transition: color var(--medio) var(--suave); }
  .p button { height: 26px; padding: 0 10px; font-size: 12px; }
  .g button { height: 38px; padding: 0 18px; font-size: 13.5px; border-radius: 10px; }
  .g { border-radius: 13px; }
  button:hover, button[aria-checked="true"] { color: var(--texto); }
  .pil { position: absolute; left: 0; top: 0; z-index: 0; border-radius: 8px; opacity: 0; pointer-events: none; will-change: transform, width;
    background: var(--surf3); box-shadow: inset 0 1px 0 rgba(255, 255, 255, .08), 0 1px 3px rgba(0, 0, 0, .45); }
  .g .pil { border-radius: 10px; }
  .pil.ok { opacity: 1; }
  .pil.anima { transition: transform var(--medio) var(--suave), width var(--medio) var(--suave), height var(--medio) var(--suave); }
  .viva .pil { background: var(--grad); box-shadow: inset 0 1px 0 rgba(255, 255, 255, .28), 0 8px 18px -10px rgba(109, 124, 247, .95); }
  .viva button[aria-checked="true"] { color: #fff; }
  .n { margin-left: 7px; font-size: 11px; font-weight: 700; color: var(--dim); }
  button[aria-checked="true"] .n { color: var(--muted); }
  .viva button[aria-checked="true"] .n { color: rgba(255, 255, 255, .8); }
  @media (prefers-reduced-motion: reduce) { .pil, button { transition: none !important; } }
</style>
