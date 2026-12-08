<script>
  // Marca do FlowFPV: hélice de três pás
  let { tam = 36 } = $props()
  const PA = 'M-5-8C-14-24-6-44 12-47C16-34 12-18 5-8Z'
</script>
<svg class="logo" width={tam} height={tam} viewBox="0 0 120 120" aria-hidden="true">
  <rect x="1" y="1" width="118" height="118" rx="27" fill="#0d121a" stroke="rgba(255,255,255,.09)" stroke-width="2" />
  <circle cx="60" cy="60" r="49" fill="none" stroke="#eef1f7" stroke-opacity=".12" stroke-width="2" />
  <g transform="translate(60,60) rotate(18)">
    <path d={PA} fill="#22d3ee" />
    <path d={PA} fill="#6d7cf7" transform="rotate(120)" />
    <path d={PA} fill="#8b5cf6" transform="rotate(240)" />
  </g>
  <circle cx="60" cy="60" r="10" fill="#0d121a" stroke="#eef1f7" stroke-width="3" />
  <circle cx="60" cy="60" r="2.6" fill="#eef1f7" />
</svg>
<style>
  .logo { flex: none; display: block; filter: drop-shadow(0 6px 18px rgba(109, 124, 247, .28)); }
</style>
