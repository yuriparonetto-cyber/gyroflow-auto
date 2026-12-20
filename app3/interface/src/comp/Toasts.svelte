<script>
  import { app, fecharToast, pausarToast, seguirToast } from '../lib/estado.svelte.js'
  import { surge } from '../lib/efeitos.js'
  import Icone from './Icone.svelte'
  const ICONE = { info: 'brilho', ok: 'ok', erro: 'alerta', aviso: 'alerta' }
  const GAP = 8, PASSO = 6
  // a mais nova na frente; as outras ficam empilhadas atrás (só a borda aparece) e abrem com o mouse em cima
  const lista = $derived([...app.toasts].reverse())
  let alturas = $state({})
  let larguras = $state({})
  let aberta = $state(false)
  const alt = (t) => alturas[t.id] || 36
  function pos(i) {
    if (!aberta) return `translateY(${Math.min(i, 2) * PASSO}px) scale(${1 - Math.min(i, 2) * 0.05})`
    let y = 0
    for (let k = 0; k < i; k++) y += alt(lista[k]) + GAP
    return `translateY(${y}px)`
  }
  const altura = $derived(!lista.length ? 0 : aberta
    ? lista.reduce((s, t) => s + alt(t) + GAP, -GAP)
    : alt(lista[0]) + Math.min(lista.length - 1, 2) * PASSO)
  function abrir() { aberta = true; app.toasts.forEach((t) => pausarToast(t.id)) }
  function fechar() { aberta = false; app.toasts.forEach((t) => seguirToast(t.id)) }
  $effect(() => { if (!lista.length) aberta = false })
</script>
<!-- No alto, no meio da área de trabalho, numa faixa sem botões: antes ficava embaixo, em cima da linha do tempo -->
<div class="pilha" class:aberta style:height="{altura}px" role="status" aria-live="polite"
  onmouseenter={abrir} onmouseleave={fechar}>
  {#each lista as t, i (t.id)}
    <div class="toast {t.tipo}" class:atras={!aberta && i > 0} class:sumida={!aberta && i > 2}
      style:transform={pos(i)} style:z-index={10 - i} style:--seg="{t.seg || 0}s"
      style:width={!aberta && i > 0 && larguras[lista[0].id] ? `${larguras[lista[0].id]}px` : null}
      style:height={!aberta && i > 0 && alturas[lista[0].id] ? `${alturas[lista[0].id]}px` : null}
      bind:offsetHeight={alturas[t.id]} bind:offsetWidth={larguras[t.id]} inert={!aberta && i > 0}
      in:surge={{ duration: 380, y: -12, escala: 0.94 }} out:surge={{ duration: 200, y: -8 }}>
      <span class="ic"><Icone nome={ICONE[t.tipo] || 'brilho'} tam={14} /></span>
      <span class="msg">{t.msg}</span>
      {#key t.vezes}{#if t.vezes > 1}<b class="vezes num" in:surge={{ duration: 250 }}>×{t.vezes}</b>{/if}{/key}
      {#if t.acao}<button class="acao" onclick={() => { t.acao.fn(); fecharToast(t.id) }}>{t.acao.txt}</button>{/if}
      <button class="x" onclick={() => fecharToast(t.id)} aria-label="Fechar"><Icone nome="x" tam={12} /></button>
      {#if t.seg}{#key t.vezes}<i class="tempo" aria-hidden="true"></i>{/key}{/if}
    </div>
  {/each}
</div>
<style>
  .pilha { position: fixed; top: calc(10px + var(--topo, 0px)); left: calc(50% + 116px); translate: -50% 0; z-index: 70;
    width: min(680px, calc(100vw - 300px)); pointer-events: none; transition: height var(--medio) var(--suave), top var(--medio) var(--suave); }
  .pilha.aberta { pointer-events: auto; }
  .toast { --c: var(--ciano); --c-fundo: rgba(34, 211, 238, .14);
    position: absolute; top: 0; left: 50%; translate: -50% 0; width: max-content; max-width: 100%;
    transform-origin: 50% 0; overflow: hidden; pointer-events: auto;
    display: flex; align-items: center; gap: 9px; min-height: 36px; padding: 4px 5px 4px 6px; border-radius: 19px;
    background: linear-gradient(180deg, rgba(42, 48, 60, .95), rgba(30, 35, 45, .95));
    -webkit-backdrop-filter: blur(18px) saturate(1.4); backdrop-filter: blur(18px) saturate(1.4);
    border: 1px solid rgba(255, 255, 255, .12);
    box-shadow: 0 16px 36px -16px rgba(0, 0, 0, .9), 0 0 0 1px rgba(0, 0, 0, .35), inset 0 1px 0 rgba(255, 255, 255, .07);
    transition: transform 320ms var(--suave), opacity var(--medio); }
  .ok { --c: var(--ok); --c-fundo: rgba(52, 211, 153, .16); }
  .erro { --c: var(--erro); --c-fundo: rgba(248, 113, 113, .17); }
  .aviso { --c: var(--aviso); --c-fundo: rgba(251, 191, 36, .16); }
  .toast > * { transition: opacity var(--rapido); }
  .toast.atras > * { opacity: 0; }
  .toast.sumida { opacity: 0; }
  .ic { flex: none; width: 26px; height: 26px; border-radius: 50%; display: grid; place-items: center; color: var(--c); background: var(--c-fundo); }
  .msg { flex: 1; min-width: 0; color: var(--texto); font-size: 13px; font-weight: 500; line-height: 1.35; padding: 3px 2px 3px 0; }
  .vezes { flex: none; font-size: 11px; font-weight: 800; color: var(--c); background: var(--c-fundo); border-radius: 99px; padding: 2px 7px; }
  .acao { flex: none; height: 26px; padding: 0 11px; border: none; border-radius: 99px; background: rgba(255, 255, 255, .08);
    color: var(--texto); font-weight: 650; font-size: 12.5px; transition: background var(--rapido), transform var(--rapido) var(--suave); }
  .acao:hover { background: rgba(255, 255, 255, .14); }
  .acao:active { transform: scale(.96); }
  .x { flex: none; width: 26px; height: 26px; border: none; border-radius: 50%; background: none; color: var(--dim);
    display: grid; place-items: center; transition: color var(--rapido), background var(--rapido); }
  .x:hover { color: var(--texto); background: rgba(255, 255, 255, .09); }
  /* o tempo que falta, numa linha fina embaixo; para enquanto o mouse está em cima */
  .tempo { position: absolute; left: 16px; right: 16px; bottom: 0; height: 2px; border-radius: 2px; background: var(--c); opacity: .6;
    transform-origin: left; animation: tempo var(--seg) linear forwards; }
  .aberta .tempo { animation-play-state: paused; }
  @keyframes tempo { from { transform: scaleX(1); } to { transform: scaleX(0); } }
  @media (prefers-reduced-motion: reduce) { .toast, .pilha { transition: none; } .tempo { animation: none; opacity: 0; } }
</style>
