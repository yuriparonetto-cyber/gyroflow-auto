<script>
  // Carregando: hélice de drone (três pás) girando no próprio eixo.
  // Quem gira é o desenho inteiro, pelo centro da caixa, então nada sai do lugar nem corta.
  let { tam = 26, cor = 'var(--ciano)', seg = 0.62 } = $props()
  const PA = 'M-5-8C-14-24-6-44 12-47C16-34 12-18 5-8Z'
  const PAS = [0, 120, 240]
</script>
<span class="helice" style:width="{tam}px" style:height="{tam}px" aria-hidden="true">
  <svg class="aro" viewBox="-50 -50 100 100">
    <circle r="47" fill="none" stroke={cor} stroke-opacity=".16" stroke-width="2" />
  </svg>
  <svg class="pas" viewBox="-50 -50 100 100" fill={cor} style:animation-duration="{seg}s">
    <!-- rastro: o borrão que a pá deixa quando gira rápido -->
    <g opacity=".13" transform="rotate(-34)">{#each PAS as a}<path d={PA} transform="rotate({a})" />{/each}</g>
    <g opacity=".26" transform="rotate(-17)">{#each PAS as a}<path d={PA} transform="rotate({a})" />{/each}</g>
    {#each PAS as a}<path d={PA} transform="rotate({a})" />{/each}
  </svg>
  <svg class="cubo" viewBox="-50 -50 100 100">
    <circle r="10" fill="var(--bg2)" stroke={cor} stroke-width="3.5" />
    <circle r="2.6" fill={cor} />
  </svg>
</span>
<style>
  .helice { position: relative; flex: none; display: block; }
  .helice svg { position: absolute; inset: 0; width: 100%; height: 100%; display: block; overflow: visible; }
  .pas { transform-origin: 50% 50%; animation: gira linear infinite; will-change: transform; }
  @keyframes gira { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .pas { animation-duration: 3s !important; } }
</style>
