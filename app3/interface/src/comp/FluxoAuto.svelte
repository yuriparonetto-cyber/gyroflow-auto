<script>
  // Tela de espera do modo automático: cartão → estabiliza → pronto, animado e ligado ao que está acontecendo.
  // fase: 'espera' (demonstração em laço) | 'cartao' (cartão plugado) | 'trabalhando' | 'pronto'
  let { fase = 'espera', pct = null, nome = '', motor = 'Gyroflow', entrega = null } = $props()
  let foco = $state(null)          // etapa sob o mouse (0, 1, 2)
  let caixa = $state()
  let rx = $state(0), ry = $state(0)
  const ETAPAS = [
    { t: 'Plugue o cartão', d: 'GoPro ou DJI O4 Pro. O app reconhece sozinho e cria o projeto do dia.' },
    { t: 'Estabiliza sozinho', d: 'Junta os arquivos, acha a decolagem e o pouso e estabiliza com os seus ajustes.' },
    { t: 'Sai pronto na pasta', d: 'O vídeo estabilizado vai para a pasta do projeto, já com a cor se você ligou.' },
  ]
  const ativa = $derived(foco ?? (fase === 'cartao' ? 0 : fase === 'trabalhando' ? 1 : fase === 'pronto' ? 2 : null))
  const demo = $derived(fase === 'espera' && foco === null)
  const legenda = $derived(foco !== null ? ETAPAS[foco].d
    : entrega ? `Copiando para o cartão · ${entrega.n} de ${entrega.total} · ${Math.round(entrega.pct)}%`
    : fase === 'cartao' ? 'Cartão conectado: preparando os vídeos…'
    : fase === 'trabalhando' ? `${nome ? nome + ' · ' : ''}${motor}${pct != null ? ` · ${Math.round(pct)}%` : ''}`
    : fase === 'pronto' ? 'Tudo pronto. Plugue outro cartão quando quiser.'
    : 'Esperando o cartão. É só plugar: o resto é com o FlowFPV.')
  function mexe(e) {
    const r = caixa.getBoundingClientRect()
    rx = ((e.clientY - r.top) / r.height - 0.5) * -5
    ry = ((e.clientX - r.left) / r.width - 0.5) * 7
  }
  const sai = () => { rx = 0; ry = 0; foco = null }
</script>

<div class="fluxo" class:demo class:f-cartao={fase === 'cartao'} class:f-trab={fase === 'trabalhando'} class:f-pronto={fase === 'pronto'}
  bind:this={caixa} onpointermove={mexe} onpointerleave={sai} role="group" aria-label="Como o modo automático funciona"
  style:--rx="{rx}deg" style:--ry="{ry}deg">
  <div class="palco">
    <!-- 1. cartão -->
    <button class="etapa e0" class:on={ativa === 0} onpointerenter={() => (foco = 0)} onfocus={() => (foco = 0)} onblur={() => (foco = null)}>
      <div class="no">
        <svg class="sd" viewBox="0 0 56 72" aria-hidden="true">
          <defs>
            <linearGradient id="fx-sd" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0" stop-color="#22d3ee" /><stop offset="1" stop-color="#8b5cf6" />
            </linearGradient>
          </defs>
          <path class="corpo" d="M12 2h30l12 12v52a4 4 0 0 1-4 4H6a4 4 0 0 1-4-4V12z" />
          <g class="pinos">{#each [0, 1, 2, 3, 4] as i}<rect x={14 + i * 7} y="6" width="4" height="11" rx="1" />{/each}</g>
          <rect class="etq" x="9" y="30" width="38" height="26" rx="4" />
          <path class="seta-sd" d="M28 36v13m-5-5 5 5 5-5" />
        </svg>
        <div class="fenda"></div>
      </div>
      <b>{ETAPAS[0].t}</b>
    </button>

    <div class="linha l1" aria-hidden="true"><svg viewBox="0 0 100 10" preserveAspectRatio="none"><path class="base" d="M0 5H100" /><path class="corre" d="M0 5H100" /></svg><i></i></div>

    <!-- 2. estabiliza -->
    <button class="etapa e1" class:on={ativa === 1} onpointerenter={() => (foco = 1)} onfocus={() => (foco = 1)} onblur={() => (foco = null)}>
      <div class="no">
        <svg class="giro" viewBox="0 0 80 80" aria-hidden="true">
          <circle class="trilha" cx="40" cy="40" r="34" />
          <circle class="arco" cx="40" cy="40" r="34" pathLength="100"
            style:stroke-dashoffset={fase === 'trabalhando' && pct != null ? 100 - pct : null} />
          <g class="helice">
            {#each [0, 120, 240] as a}<path d="M40 40c-3-9-1-17 6-21 4 7 2 15-6 21z" transform="rotate({a} 40 40)" />{/each}
            <circle cx="40" cy="40" r="3.5" />
          </g>
        </svg>
        {#if fase === 'trabalhando' && pct != null}<span class="pct num">{Math.round(pct)}%</span>{/if}
      </div>
      <b>{ETAPAS[1].t}</b>
    </button>

    <div class="linha l2" aria-hidden="true"><svg viewBox="0 0 100 10" preserveAspectRatio="none"><path class="base" d="M0 5H100" /><path class="corre" d="M0 5H100" /></svg><i></i></div>

    <!-- 3. pronto -->
    <button class="etapa e2" class:on={ativa === 2} onpointerenter={() => (foco = 2)} onfocus={() => (foco = 2)} onblur={() => (foco = null)}>
      <div class="no">
        <svg class="filme" viewBox="0 0 72 56" aria-hidden="true">
          <rect class="quadro" x="3" y="3" width="66" height="50" rx="8" />
          <g class="furos">{#each [0, 1, 2, 3] as i}<rect x={12 + i * 14} y="8" width="6" height="4" rx="1" /><rect x={12 + i * 14} y="44" width="6" height="4" rx="1" />{/each}</g>
          <path class="check" d="M24 28.5l8 8 16-16" pathLength="1" />
        </svg>
      </div>
      <b>{ETAPAS[2].t}</b>
    </button>
  </div>
  <!-- só o número mudou: troca no lugar, sem animar de novo -->
  {#key legenda.replace(/\d+%/, '')}<p class="legenda" class:vivo={fase !== 'espera' || foco !== null}>{legenda}</p>{/key}
</div>

<style>
  .fluxo { --ciclo: 7s; position: relative; padding: 26px 22px 18px; border-radius: var(--r3); overflow: hidden;
    background: radial-gradient(120% 140% at 50% 0%, rgba(34, 211, 238, .08), transparent 60%), var(--bg2);
    border: 1px solid var(--linha); perspective: 900px; }
  .fluxo::before { content: ''; position: absolute; inset: 0; pointer-events: none; opacity: .5;
    background-image: radial-gradient(rgba(255, 255, 255, .07) 1px, transparent 1px); background-size: 18px 18px;
    -webkit-mask-image: radial-gradient(70% 90% at 50% 40%, #000, transparent); }
  .palco { position: relative; display: grid; grid-template-columns: 1fr minmax(40px, 1.1fr) 1fr minmax(40px, 1.1fr) 1fr; align-items: start;
    transform: rotateX(var(--rx)) rotateY(var(--ry)); transition: transform 500ms var(--suave); transform-style: preserve-3d; }

  .etapa { display: flex; flex-direction: column; align-items: center; gap: 12px; background: none; border: none; padding: 0; color: var(--muted);
    cursor: default; font: inherit; }
  .etapa b { font-size: 13px; font-weight: 650; letter-spacing: -.005em; transition: color var(--medio); text-align: center; }
  .no { position: relative; width: 96px; height: 96px; display: grid; place-items: center; border-radius: 26px;
    background: var(--surf); border: 1px solid var(--linha2); box-shadow: var(--relevo);
    transition: border-color var(--medio), box-shadow var(--medio), transform var(--medio) var(--mola); }
  .etapa.on .no { border-color: rgba(34, 211, 238, .55); transform: translateY(-3px) translateZ(20px);
    box-shadow: 0 0 0 4px rgba(34, 211, 238, .08), 0 14px 40px -12px rgba(34, 211, 238, .55); }
  .etapa.on b { color: var(--texto); }

  /* cartão SD */
  .sd { width: 44px; height: 58px; overflow: visible; }
  .sd .corpo { fill: url(#fx-sd); opacity: .9; }
  .sd .pinos rect { fill: rgba(10, 12, 20, .55); }
  .sd .etq { fill: rgba(10, 12, 20, .38); }
  .sd .seta-sd { fill: none; stroke: #fff; stroke-width: 2.6; stroke-linecap: round; stroke-linejoin: round; opacity: .9; }
  .fenda { position: absolute; bottom: 9px; left: 22px; right: 22px; height: 4px; border-radius: 3px; background: var(--bg); box-shadow: inset 0 1px 2px #000; }
  .sd { animation: flutua 3.2s ease-in-out infinite; }
  @keyframes flutua { 50% { transform: translateY(-5px); } }
  .demo .sd { animation: encaixa var(--ciclo) var(--suave) infinite; }
  @keyframes encaixa { 0%, 6% { transform: translateY(-8px); opacity: .55; } 16%, 86% { transform: translateY(4px); opacity: 1; } 96%, 100% { transform: translateY(-8px); opacity: .55; } }
  .f-cartao .sd, .f-trab .sd, .f-pronto .sd { animation: none; transform: translateY(4px); }

  /* linhas com o fluxo correndo */
  .linha { position: relative; height: 10px; margin-top: 43px; }
  .linha svg { width: 100%; height: 10px; display: block; overflow: visible; }
  .linha path { fill: none; stroke-width: 2; vector-effect: non-scaling-stroke; stroke-linecap: round; }
  .linha .base { stroke: var(--linha2); }
  .linha .corre { stroke: var(--ciano); stroke-dasharray: 2 10; opacity: 0; }
  .linha i { position: absolute; top: 50%; left: 0; width: 10px; height: 10px; margin: -5px 0 0 -5px; border-radius: 50%; opacity: 0;
    background: #fff; box-shadow: 0 0 12px 3px var(--ciano); }
  .demo .l1 i { animation: viaja var(--ciclo) linear infinite; animation-delay: calc(var(--ciclo) * .17); }
  .demo .l2 i { animation: viaja var(--ciclo) linear infinite; animation-delay: calc(var(--ciclo) * .55); }
  @keyframes viaja { 0% { left: 0; opacity: 0; } 2% { opacity: 1; } 14% { left: 100%; opacity: 1; } 16%, 100% { left: 100%; opacity: 0; } }
  .f-cartao .l1 .corre, .f-trab .l1 .corre, .f-trab .l2 .corre, .f-pronto .corre { opacity: 1; animation: corre 900ms linear infinite; }
  .f-pronto .corre { animation: none; stroke-dasharray: none; stroke: rgba(52, 211, 153, .6); }
  @keyframes corre { to { stroke-dashoffset: -12; } }

  /* estabiliza: anel + hélice */
  .giro { width: 66px; height: 66px; }
  .giro .trilha { fill: none; stroke: var(--linha2); stroke-width: 3; }
  .giro .arco { fill: none; stroke: url(#fx-sd); stroke-width: 3.5; stroke-linecap: round; stroke-dasharray: 100; stroke-dashoffset: 72;
    transform: rotate(-90deg); transform-origin: 40px 40px; transition: stroke-dashoffset 600ms var(--suave); }
  .giro .helice { fill: var(--violeta); transform-origin: 40px 40px; opacity: .85; }
  .giro .helice circle { fill: var(--texto); }
  .giro .arco { animation: gira-arco 2.4s linear infinite; }
  @keyframes gira-arco { to { transform: rotate(270deg); } }
  .f-trab .giro .arco { animation: none; }
  .f-trab .giro .helice, .e1.on .giro .helice { animation: helice 1.1s linear infinite; }
  .demo .giro .helice { animation: helice-demo var(--ciclo) var(--suave) infinite; }
  @keyframes helice { to { transform: rotate(360deg); } }
  @keyframes helice-demo { 0%, 30% { transform: rotate(0); } 58%, 100% { transform: rotate(720deg); } }
  .pct { position: absolute; bottom: -9px; padding: 1px 7px; border-radius: 8px; font-size: 11px; font-weight: 800; color: var(--texto);
    background: var(--surf3); border: 1px solid var(--linha2); }

  /* pronto: quadro de filme + check desenhado */
  .filme { width: 60px; height: 47px; }
  .filme .quadro { fill: rgba(52, 211, 153, .08); stroke: var(--linha2); stroke-width: 2; transition: stroke var(--medio); }
  .filme .furos rect { fill: var(--linha2); }
  .filme .check { fill: none; stroke: var(--ok); stroke-width: 4; stroke-linecap: round; stroke-linejoin: round; stroke-dasharray: 1; stroke-dashoffset: 1; }
  .e2.on .check, .f-pronto .check { stroke-dashoffset: 0; transition: stroke-dashoffset 500ms var(--suave) 120ms; }
  .e2.on .quadro, .f-pronto .quadro { stroke: rgba(52, 211, 153, .6); }
  .demo .check { animation: desenha var(--ciclo) var(--suave) infinite; }
  @keyframes desenha { 0%, 70% { stroke-dashoffset: 1; } 78%, 94% { stroke-dashoffset: 0; } 100% { stroke-dashoffset: 1; } }

  /* demonstração: cada etapa acende na sua vez */
  .demo .e0 .no { animation: acende var(--ciclo) infinite; }
  .demo .e1 .no { animation: acende var(--ciclo) infinite; animation-delay: calc(var(--ciclo) * .32); }
  .demo .e2 .no { animation: acende-ok var(--ciclo) infinite; animation-delay: calc(var(--ciclo) * .68); }
  @keyframes acende { 0%, 2% { border-color: var(--linha2); box-shadow: var(--relevo); }
    8%, 26% { border-color: rgba(34, 211, 238, .55); box-shadow: 0 0 0 4px rgba(34, 211, 238, .08), 0 14px 40px -12px rgba(34, 211, 238, .55); }
    34%, 100% { border-color: var(--linha2); box-shadow: var(--relevo); } }
  @keyframes acende-ok { 0%, 2% { border-color: var(--linha2); box-shadow: var(--relevo); }
    8%, 26% { border-color: rgba(52, 211, 153, .55); box-shadow: 0 0 0 4px rgba(52, 211, 153, .08), 0 14px 40px -12px rgba(52, 211, 153, .5); }
    32%, 100% { border-color: var(--linha2); box-shadow: var(--relevo); } }

  .legenda { margin: 18px 0 0; text-align: center; font-size: 12.5px; color: var(--muted); min-height: 18px;
    animation: troca 320ms var(--suave); }
  .legenda.vivo { color: var(--texto); }
  @keyframes troca { from { opacity: 0; transform: translateY(4px); filter: blur(2px); } }

  @media (max-width: 760px) { .no { width: 76px; height: 76px; border-radius: 20px; } .linha { margin-top: 33px; } .etapa b { font-size: 12px; } }
  @media (prefers-reduced-motion: reduce) {
    .fluxo *, .fluxo *::before { animation: none !important; transition: none !important; }
    .palco { transform: none; }
  }
</style>
