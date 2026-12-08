<script>
  // Abertura em tela cheia: a logo entra, a hélice gira, o nome aparece;
  // quando o app está pronto a logo voa para o canto e a tela se monta por baixo.
  import { onMount } from 'svelte'
  let { pronto = false, alvo = () => null, fase = $bindable('logo') } = $props()

  const PA = 'M-5-8C-14-24-6-44 12-47C16-34 12-18 5-8Z'
  const PAS = [['#22d3ee', 0], ['#6d7cf7', 120], ['#8b5cf6', 240]]
  const MIN = 1900      // tempo mínimo da logo no centro
  const VOO = 900       // viagem até o canto
  const FREIO = 1150    // a hélice para um pouco depois de pousar
  const FIM = 1600      // a tela terminou de se montar
  const GIRO = 1080     // graus por segundo em regime

  let selo, pas, r1, r2
  let tx = $state('')
  let ty = $state('')
  const t0 = performance.now()
  let saiu = 0, ang = 0, ang0 = 0, delta = 0, curva = 2
  let marcado = false
  const relogios = []
  const reduz = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches

  function sair() {
    if (fase !== 'logo') return
    if (reduz) return (fase = 'fim')
    const a = alvo()?.getBoundingClientRect()
    const d = selo?.getBoundingClientRect()
    if (!a || !d || !a.width || !d.width) return (fase = 'fim')
    tx = `translate3d(${a.left - d.left}px, 0, 0)`
    ty = `translate3d(0, ${a.top - d.top}px, 0) scale(${a.width / d.width})`
    // a hélice freia até parar exatamente na posição da logo
    saiu = performance.now()
    ang0 = ang
    delta = Math.ceil((ang0 + 360) / 360) * 360 - ang0
    curva = Math.max(1.2, (GIRO * FREIO) / 1000 / delta)
    fase = 'voa'
    relogios.push(setTimeout(() => (fase = 'pouso'), FREIO + 40), setTimeout(() => (fase = 'fim'), FIM))
  }
  function marcar() {
    if (marcado || !pronto || fase !== 'logo') return
    if (document.visibilityState === 'hidden') return   // toca quando a janela aparecer
    marcado = true
    relogios.push(setTimeout(sair, Math.max(0, MIN - (performance.now() - t0))))
  }
  $effect(() => { if (pronto) marcar() })

  onMount(() => {
    let raf, antes = performance.now()
    function quadro(agora) {
      const dt = Math.min(50, agora - antes) / 1000
      antes = agora
      let v
      if (!saiu) {
        v = GIRO * Math.min(1, ((agora - t0) / 900) ** 2)   // arranca devagar e ganha giro
        ang += v * dt
      } else {
        const u = Math.min(1, (agora - saiu) / FREIO)
        ang = ang0 + delta * (1 - (1 - u) ** curva)
        v = GIRO * (1 - u) ** Math.max(0, curva - 1)
      }
      const k = Math.min(1, v / GIRO)
      pas?.setAttribute('transform', `translate(60,60) rotate(${(18 + ang) % 360})`)
      r1?.setAttribute('opacity', (k * 0.3).toFixed(3))
      r2?.setAttribute('opacity', (k * 0.14).toFixed(3))
      raf = requestAnimationFrame(quadro)
    }
    if (!reduz) raf = requestAnimationFrame(quadro)
    document.addEventListener('visibilitychange', marcar)
    return () => {
      cancelAnimationFrame(raf)
      relogios.forEach(clearTimeout)
      document.removeEventListener('visibilitychange', marcar)
    }
  })
</script>

<div class="abertura" class:sai={fase !== 'logo'} aria-hidden="true">
  <div class="fundo"></div>
  <div class="varre"></div>
  <div class="centro">
    <div class="vx" style:transform={tx}>
      <div class="vy" style:transform={ty}>
        <div class="selo" class:trocou={fase === 'pouso'} bind:this={selo}>
          <i class="halo"></i>
          <i class="onda"></i>
          <i class="onda dois"></i>
          <svg viewBox="0 0 120 120">
            <rect x="1" y="1" width="118" height="118" rx="27" fill="#0d121a" stroke="rgba(255,255,255,.09)" stroke-width="2" />
            <circle class="anel" cx="60" cy="60" r="49" fill="none" stroke="#eef1f7" stroke-opacity=".12" stroke-width="2" />
            <g bind:this={pas} transform="translate(60,60) rotate(18)">
              <g bind:this={r2} opacity="0" transform="rotate(-30)">{#each PAS as [c, a]}<path d={PA} fill={c} transform="rotate({a})" />{/each}</g>
              <g bind:this={r1} opacity="0" transform="rotate(-15)">{#each PAS as [c, a]}<path d={PA} fill={c} transform="rotate({a})" />{/each}</g>
              {#each PAS as [c, a]}<path d={PA} fill={c} transform="rotate({a})" />{/each}
            </g>
            <circle cx="60" cy="60" r="10" fill="#0d121a" stroke="#eef1f7" stroke-width="3" />
            <circle cx="60" cy="60" r="2.6" fill="#eef1f7" />
          </svg>
        </div>
      </div>
    </div>
    <div class="nome">
      {#each 'Flow' as l, i}<b style:animation-delay="{520 + i * 55}ms">{l}</b>{/each}{#each 'FPV' as l, i}<b class="g{i}" style:animation-delay="{740 + i * 55}ms">{l}</b>{/each}
    </div>
    <div class="sub">by Paroneto</div>
    <div class="ligando">Ligando…</div>
  </div>
</div>

<style>
  .abertura { position: fixed; inset: 0; z-index: 200; overflow: hidden; }
  .abertura.sai { pointer-events: none; }
  .fundo { position: absolute; inset: 0; background:
    radial-gradient(46% 40% at 50% 40%, rgba(109, 124, 247, .2), transparent 72%),
    radial-gradient(70% 60% at 50% 110%, rgba(34, 211, 238, .08), transparent 70%), var(--bg);
    transition: opacity 720ms cubic-bezier(.4, 0, .2, 1) 60ms; }
  .sai .fundo { opacity: 0; }

  /* o brilho que passa pela tela enquanto ela se monta */
  .varre { position: absolute; top: -20%; bottom: -20%; left: 0; width: 46%; opacity: 0; transform: translateX(-120%) skewX(-14deg);
    background: linear-gradient(90deg, transparent, rgba(139, 92, 246, .16) 30%, rgba(34, 211, 238, .26) 55%, rgba(255, 255, 255, .1) 62%, transparent);
    mix-blend-mode: screen; }
  .sai .varre { animation: varre 1150ms cubic-bezier(.45, 0, .2, 1) 120ms both; }
  @keyframes varre { 0% { opacity: 0; transform: translateX(-120%) skewX(-14deg); } 18% { opacity: 1; } 82% { opacity: 1; }
    100% { opacity: 0; transform: translateX(340%) skewX(-14deg); } }

  .centro { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; padding-bottom: 4vh; }
  .vx { transition: transform 900ms cubic-bezier(.5, 0, .15, 1); will-change: transform; }
  .vy { transform-origin: 0 0; transition: transform 900ms cubic-bezier(.75, 0, .25, 1); will-change: transform; }

  .selo { position: relative; width: 136px; height: 136px; border-radius: 31px;
    box-shadow: 0 24px 70px -10px rgba(109, 124, 247, .5);
    animation: chega 950ms cubic-bezier(.2, 1.25, .3, 1) both; transition: box-shadow 700ms ease; }
  .sai .selo { box-shadow: 0 23px 110px 0 rgba(109, 124, 247, .3); }
  .selo.trocou { animation: none; opacity: 0; }
  .selo svg { position: relative; display: block; width: 100%; height: 100%; }
  @keyframes chega { 0% { opacity: 0; transform: scale(.35) rotate(-24deg); filter: blur(18px); }
    55% { opacity: 1; filter: blur(0); } 100% { opacity: 1; transform: none; filter: blur(0); } }
  .anel { stroke-dasharray: 308; stroke-dashoffset: 308; animation: anel 1100ms cubic-bezier(.3, 0, .2, 1) 260ms forwards; }
  @keyframes anel { to { stroke-dashoffset: 0; } }

  .halo { position: absolute; inset: -90px; border-radius: 50%; pointer-events: none;
    background: radial-gradient(closest-side, rgba(109, 124, 247, .38), rgba(34, 211, 238, .12) 55%, transparent 72%);
    animation: halo 2600ms ease-in-out 300ms infinite alternate both; transition: opacity 420ms ease; }
  @keyframes halo { from { opacity: .35; transform: scale(.82); } to { opacity: 1; transform: scale(1.08); } }
  .onda { position: absolute; inset: 0; border-radius: 31px; border: 1.5px solid rgba(34, 211, 238, .6); opacity: 0; pointer-events: none;
    animation: onda 1500ms cubic-bezier(.2, .7, .2, 1) 520ms both; }
  .onda.dois { border-color: rgba(139, 92, 246, .55); animation-delay: 820ms; }
  @keyframes onda { 0% { opacity: .9; transform: scale(1); } 100% { opacity: 0; transform: scale(2.5); } }
  .sai .halo, .sai .onda { opacity: 0; animation: none; }

  .nome { margin-top: 30px; display: flex; font-size: 46px; font-weight: 800; letter-spacing: -.025em; line-height: 1.1; color: var(--texto);
    transition: opacity 260ms ease, transform 320ms cubic-bezier(.4, 0, 1, 1); }
  .nome b { display: block; font-weight: 800; animation: letra 620ms cubic-bezier(.2, .9, .25, 1) both; }
  .nome .g0 { color: #8b5cf6; }
  .nome .g1 { color: #6d7cf7; }
  .nome .g2 { color: #22d3ee; }
  @keyframes letra { from { opacity: 0; transform: translateY(22px) scale(.92); filter: blur(10px); } to { opacity: 1; transform: none; filter: blur(0); } }
  .sub { margin-top: 6px; font-size: 12px; font-weight: 700; letter-spacing: .32em; text-transform: uppercase; color: var(--dim); padding-left: .32em;
    animation: sub 700ms ease 1050ms both; transition: opacity 200ms ease; }
  @keyframes sub { from { opacity: 0; letter-spacing: .6em; } to { opacity: 1; letter-spacing: .32em; } }
  .ligando { margin-top: 26px; height: 18px; font-size: 12.5px; color: var(--muted); animation: sub 500ms ease 3200ms both; transition: opacity 160ms ease; }
  .sai .nome { opacity: 0; transform: translateY(-14px) scale(.97); }
  .sai .sub, .sai .ligando { opacity: 0 !important; animation: none; }
</style>
