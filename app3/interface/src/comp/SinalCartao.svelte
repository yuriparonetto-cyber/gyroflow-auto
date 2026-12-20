<script>
  // O painel da tela Início: tudo num lugar só (o que está acontecendo, as etapas, a porcentagem, os ajustes do
  // cartão e os botões da fila), e a borda que diz se pode tirar o cartão.
  // Vermelha: o app está usando. Verde: já ejetado, pode tirar. Os textos e as etapas saem de lib/sinal.js.
  import { app, clipesAtuais, ejetar, faltaTempo, projetoAtivo, toast } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import { montar } from '../lib/sinal.js'
  import Icone from './Icone.svelte'
  import Botao from './Botao.svelte'
  import CartaoModo from './CartaoModo.svelte'
  import CartaoEjetar from './CartaoEjetar.svelte'
  import CartaoAviso from './CartaoAviso.svelte'
  let { acabou = false } = $props()
  const proj = $derived(projetoAtivo())
  const v = $derived(montar({ sinais: app.sinais, clipes: app.clipes, prefs: app.prefs, fila: app.fila, entregas: app.entregas,
    cartoes: app.cartoes, acabou, agora: clipesAtuais(), projeto: proj?.nome || '' }))
  let foco = $state(null)        // etapa sob o mouse: a linha de baixo do título explica o que ela faz
  const sub = $derived((foco && v.etapas.find((e) => e.k === foco)?.d) || v.sub)
  const agir = (a) => (a.rota === 'ejetar' ? ejetar(v.id)
    : post(`cartoes/${a.rota}`, { id: v.id }).catch((e) => toast(e.message, 'erro')))
  const ICONE = { ejetar: 'ejetar', importar: 'play', dispensar: 'ok' }
  // contagem para começar sozinho: a hora certa vem do núcleo
  let resta = $state(0)
  $effect(() => {
    const fim = v.conta
    if (!fim) return
    const anda = () => (resta = Math.max(0, Math.ceil(fim - Date.now() / 1000)))
    anda()
    const t = setInterval(anda, 100)
    return () => clearInterval(t)
  })
  const aviso = $derived(app.cartoes.find((c) => c.id === v.id))
  const naFila = $derived(clipesAtuais().length + app.fila.ordem.length)
  const rapida = $derived(app.prefs.velocidade === 'rapida')
  const trocarVelocidade = () => post('prefs', { prefs: { velocidade: rapida ? 'padrao' : 'rapida' } }).then(() => toast(rapida
    ? 'Exportação padrão: um vídeo por vez.' : 'Exportação rápida: dois vídeos ao mesmo tempo.', 'ok', null, 3))
  const C = 2 * Math.PI * 29
</script>

<section class="sinal {v.tom}" class:corre={v.corre} class:pausada={v.pausada} style:--n={v.etapas.length} aria-label="Cartão e etapas">
  <div class="brilho" aria-hidden="true"></div>
  <!-- a luz que dá a volta na borda: quatro faixas em sequência, só com transform -->
  <div class="volta" aria-hidden="true"><i class="t"></i><i class="r"></i><i class="b"></i><i class="l"></i></div>

  <div class="cima">
    <div class="arte" aria-hidden="true">
      <svg viewBox="0 0 140 150">
        <defs>
          <linearGradient id="sn-sd" x1="0" y1="0" x2="1" y2="1"><stop class="c1" offset="0" /><stop class="c2" offset="1" /></linearGradient>
          <linearGradient id="sn-lei" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2b3240" /><stop offset="1" stop-color="#171c25" /></linearGradient>
          <clipPath id="sn-corpo"><path d="M44 8h40l16 16v66a6 6 0 0 1-6 6H44a6 6 0 0 1-6-6V14a6 6 0 0 1 6-6z" /></clipPath>
        </defs>
        <g class="cart">
          <path d="M44 8h40l16 16v66a6 6 0 0 1-6 6H44a6 6 0 0 1-6-6V14a6 6 0 0 1 6-6z" fill="url(#sn-sd)" />
          <path d="M44 8.75h39.7L99.25 24.3" fill="none" stroke="#fff" stroke-opacity=".5" stroke-width="1.5" />
          <g class="pinos">{#each [0, 1, 2, 3, 4] as i}<rect x={46 + i * 8} y="14" width="4.5" height="13" rx="1.5" />{/each}</g>
          <rect x="46" y="35" width="46" height="38" rx="7" fill="#080a10" fill-opacity=".46" />
          <g clip-path="url(#sn-corpo)"><rect class="varre" x="38" y="-34" width="62" height="30" /></g>
          <!-- o símbolo do cartão: seta (esperando), cadeado (não tire), visto (pode) -->
          <g class="simbolo">
            {#if v.tom === 'pode' || v.feito}<path class="visto" d="M58.5 54.5l7.5 7.5 14-15" pathLength="1" />
            {:else if v.tom === 'nao'}<g class="cadeado"><path class="arco" d="M62.5 53v-5a6.5 6.5 0 0 1 13 0v5" /><rect x="58.5" y="52.5" width="21" height="15" rx="3.5" /></g>
            {:else if v.tom === 'livre'}<path d="M69 45l9 11H60zM60 63h18" />
            {:else if v.tom === 'solto'}<path d="M63.5 44.5v19l15-9.5z" fill="#fff" />
            {:else}<path class="desce" d="M69 45v17m-7-7 7 7 7-7" />{/if}
          </g>
        </g>
        <g class="leitor">
          <rect x="16" y="102" width="108" height="38" rx="11" fill="url(#sn-lei)" stroke="#3a4456" />
          <rect x="33" y="107" width="72" height="5" rx="2.5" fill="#05070b" />
          <rect x="30" y="122" width="34" height="4" rx="2" fill="#3a4456" />
          <circle class="led" cx="108" cy="124" r="4.5" />
        </g>
      </svg>
    </div>

    <div class="fala" aria-live="polite">
      {#key v.titulo}<h1>{v.titulo}</h1>{/key}
      {#key sub.replace(/[\d.,]+/g, '')}<p>{sub}</p>{/key}
    </div>

    {#if v.conta}<div class="total num">{#key resta}<span class="bate">{resta}</span>{/key}<i>s</i></div>
    {:else if v.pct != null || v.quem}
      <div class="quanto">
        {#if v.pct != null}<div class="total num">{v.pct}<i>%</i></div>{/if}
        {#if v.quem}<div class="quem num"><b>{v.quem.nome}</b>{#if v.quem.falta}<span>{faltaTempo(v.quem.falta)}</span>{/if}</div>{/if}
      </div>
    {/if}
    {#if v.acao}
      <button class="acao" onclick={() => agir(v.acao)}><Icone nome={ICONE[v.acao.rota]} tam={20} traco={2} /><span>{v.acao.txt}</span></button>
    {/if}
  </div>

  <ol class="trilho">
    {#each v.etapas as e, i (e.k)}
      <li class="et {e.st}" style:--i={i} onpointerenter={() => (foco = e.k)} onpointerleave={() => (foco = null)}>
        {#if i < v.etapas.length - 1}
          <span class="fio" aria-hidden="true"><i style:transform="scaleX({e.st === 'feito' ? 1 : e.st === 'agora' ? e.pct ?? 0 : 0})"></i><em></em></span>
        {/if}
        <span class="no">
          <svg class="anel" viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="29" />
            <circle class="ando" class:solto={e.st === 'agora' && e.pct == null} cx="32" cy="32" r="29" stroke-dasharray={C}
              stroke-dashoffset={e.st === 'agora' ? C * (1 - (e.pct ?? 0.28)) : C} /></svg>
          <span class="ic a"><Icone nome={e.st === 'erro' ? 'alerta' : e.icone} tam={26} traco={1.7} /></span>
          <span class="ic b"><Icone nome="ok" tam={28} traco={2.4} /></span>
        </span>
        <b>{e.t}</b>
        <small class="num">{e.st === 'agora' ? e.info : e.st === 'erro' ? e.info || 'Parou' : ''}</small>
      </li>
    {/each}
  </ol>

  <div class="pe">
    <div class="aj">
      <CartaoModo />
      {#if app.prefs.modo !== 'manual'}<CartaoEjetar />{/if}
      {#each v.outros as o (o.id)}<span class="outro {o.tom}"><i></i><b>{o.nome}</b> {o.txt}</span>{/each}
    </div>
    <div class="bt">
      {#if aviso && !v.conta}<CartaoAviso cartao={aviso} noPainel />{/if}
      {#if v.acao2}<Botao tipo="fantasma" onclick={() => agir(v.acao2)}>{v.acao2.txt}</Botao>{/if}
      {#if naFila}
        <Botao tipo="fantasma" onclick={trocarVelocidade}
          titulo={rapida ? 'Dois vídeos ao mesmo tempo. Clique para um por vez.' : 'Um vídeo por vez. Clique para dois ao mesmo tempo.'}>{rapida ? 'Rápida' : 'Padrão'}</Botao>
        <Botao tipo={app.fila.pausada ? 'primario' : 'fantasma'} icone={app.fila.pausada ? 'play' : 'pausa'} onclick={() => post('fila/pausar', { sim: !app.fila.pausada })}>{app.fila.pausada ? 'Continuar' : 'Pausar'}</Botao>
        <Botao tipo="perigo" icone="x" onclick={() => post('clipes/cancelar', {})}>Cancelar tudo</Botao>
      {:else if proj && !v.acao2}
        <Botao tipo="fantasma" icone="abrir" onclick={() => post('mostrar', { caminho: proj.exportar || proj.pasta })}>Abrir pasta</Botao>
      {/if}
    </div>
  </div>

</section>

<style>
  .sinal {
    --tom: 109, 124, 247; --c1: #22d3ee; --c2: #8b5cf6; --borda: .38; --fundo: .1;
    --u: min(1vw, 1.75vh); --arte: max(100px, calc(var(--u) * 9.2)); --no: max(46px, calc(var(--u) * 3.9));
    position: relative; isolation: isolate; overflow: hidden; flex: 1 0 auto; display: flex; flex-direction: column; justify-content: space-between;
    gap: max(18px, calc(var(--u) * 1.7)); padding: max(20px, calc(var(--u) * 2.2)) max(20px, calc(var(--u) * 2.6)) max(16px, calc(var(--u) * 1.2));
    border-radius: 24px; background: var(--bg2); box-shadow: inset 0 0 0 3px rgba(var(--tom), var(--borda));
    transition: box-shadow 600ms var(--suave);
  }
  .nao { --tom: 255, 72, 88; --c1: #ff8a70; --c2: #f0284a; --borda: .78; --fundo: .17; }
  .pode { --tom: 46, 230, 150; --c1: #5ff2b4; --c2: #10b981; --borda: 1; --fundo: .2; }
  .livre { --tom: 34, 211, 238; --borda: .5; }

  .brilho { position: absolute; inset: 0; z-index: -1; pointer-events: none; border-radius: inherit;
    background: radial-gradient(90% 130% at 16% 0%, rgba(var(--tom), var(--fundo)), transparent 62%), radial-gradient(70% 120% at 100% 100%, rgba(var(--tom), calc(var(--fundo) * .55)), transparent 60%);
    box-shadow: inset 0 0 70px -18px rgba(var(--tom), .75); animation: respira 3.6s ease-in-out infinite; }
  /* verde: pulsa umas vezes para chamar a atenção e fica aceso */
  .pode .brilho { animation: chama 2.6s ease-in-out 4; }
  @keyframes chama { 50% { opacity: .5; } }
  @keyframes respira { 0%, 100% { opacity: .62; } 50% { opacity: 1; } }

  /* a luz correndo pela borda */
  .volta { position: absolute; inset: 0; border-radius: inherit; overflow: hidden; pointer-events: none; opacity: .55; transition: opacity 500ms;
    --v: 5.2s; }
  .volta i { position: absolute; overflow: hidden; }
  .volta i::before { content: ''; position: absolute; opacity: 0; }
  .volta .t, .volta .b { left: 0; right: 0; height: 3px; }
  .volta .l, .volta .r { top: 0; bottom: 0; width: 3px; }
  .volta .t { top: 0; } .volta .b { bottom: 0; } .volta .l { left: 0; } .volta .r { right: 0; }
  .volta .t::before, .volta .b::before { inset: 0; background: linear-gradient(90deg, transparent 10%, rgba(var(--tom), 1) 62%, #fff 86%, transparent 100%); }
  .volta .l::before, .volta .r::before { inset: 0; background: linear-gradient(180deg, transparent 10%, rgba(var(--tom), 1) 62%, #fff 86%, transparent 100%); }
  .volta .t::before { animation: v-t var(--v) linear infinite; }
  .volta .r::before { animation: v-r var(--v) linear infinite; }
  .volta .b::before { animation: v-b var(--v) linear infinite; }
  .volta .l::before { animation: v-l var(--v) linear infinite; }
  @keyframes v-t { 0% { opacity: 1; transform: translateX(-100%); } 38% { opacity: 1; transform: translateX(100%); } 38.1%, 100% { opacity: 0; transform: translateX(100%); } }
  @keyframes v-r { 0%, 26% { opacity: 0; transform: translateY(-100%); } 26.1% { opacity: 1; transform: translateY(-100%); } 52% { opacity: 1; transform: translateY(100%); } 52.1%, 100% { opacity: 0; transform: translateY(100%); } }
  @keyframes v-b { 0%, 43% { opacity: 0; transform: translateX(100%) scaleX(-1); } 43.1% { opacity: 1; transform: translateX(100%) scaleX(-1); } 81% { opacity: 1; transform: translateX(-100%) scaleX(-1); } 81.1%, 100% { opacity: 0; transform: translateX(-100%) scaleX(-1); } }
  @keyframes v-l { 0%, 70% { opacity: 0; transform: translateY(100%) scaleY(-1); } 70.1% { opacity: 1; transform: translateY(100%) scaleY(-1); } 97% { opacity: 1; transform: translateY(-100%) scaleY(-1); } 97.1%, 100% { opacity: 0; transform: translateY(-100%) scaleY(-1); } }
  .corre .volta { opacity: 1; --v: 3.2s; }
  .pode .volta, .nao:not(.corre) .volta { opacity: 0; }

  .cima { flex: 1; display: flex; align-items: center; gap: max(18px, calc(var(--u) * 2.4)); }
  .fala { flex: 1; min-width: 0; }
  h1 { margin: 0; font-size: max(27px, calc(var(--u) * 3)); line-height: 1.08; letter-spacing: -.02em; font-weight: 760; text-wrap: balance; animation: chega 460ms var(--suave); }
  p { margin: clamp(6px, .6vw, 14px) 0 0; font-size: max(14px, calc(var(--u) * 1.12)); line-height: 1.4; color: #b7c0cf; font-variant-numeric: tabular-nums; text-wrap: balance; animation: chega 380ms var(--suave); }
  .nao h1 { color: #ffd9dc; } .pode h1 { color: #d9ffee; }
  @keyframes chega { from { opacity: 0; transform: translateY(8px); filter: blur(3px); } }

  .quanto { flex: none; max-width: 42%; display: flex; flex-direction: column; align-items: flex-end; gap: max(6px, calc(var(--u) * .5)); }
  .quem { max-width: 100%; display: flex; gap: .7em; font-size: max(13px, calc(var(--u) * .92)); color: #b7c0cf; white-space: nowrap; }
  .quem b { min-width: 0; overflow: hidden; text-overflow: ellipsis; color: var(--texto); font-weight: 650; }
  .bate { display: inline-block; animation: bate 320ms var(--mola); }
  @keyframes bate { from { transform: scale(1.2); opacity: .4; } }
  .total { flex: none; font-size: max(46px, calc(var(--u) * 5)); font-weight: 800; letter-spacing: -.05em; line-height: 1; color: #fff; }
  .total i { font-style: normal; font-size: .46em; letter-spacing: 0; margin-left: .08em; color: rgb(var(--tom)); }

  .acao { flex: none; display: flex; align-items: center; justify-content: center; gap: 10px; height: max(50px, calc(var(--u) * 3.6)); padding: 0 max(20px, calc(var(--u) * 1.8));
    border: none; border-radius: 16px; font-size: max(15px, calc(var(--u) * 1.08)); font-weight: 750; letter-spacing: -.01em; white-space: nowrap; color: #06110d; background: rgb(var(--tom));
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, .45), 0 16px 34px -18px rgba(var(--tom), .95);
    transition: transform var(--rapido) var(--suave), filter var(--rapido); }
  .acao :global(svg) { width: 1.35em; height: 1.35em; }
  .acao:hover { transform: translateY(-2px); filter: brightness(1.08); }
  .acao:active { transform: scale(.97); }
  .nao .acao { color: #fff; }

  /* o cartão entrando e saindo do leitor */
  .arte { flex: none; width: var(--arte); }
  .arte svg { display: block; width: 100%; overflow: visible; }
  .arte .c1 { stop-color: var(--c1); transition: stop-color 600ms; } .arte .c2 { stop-color: var(--c2); transition: stop-color 600ms; }
  .pinos rect { fill: rgba(8, 10, 16, .5); }
  .cart { transform: translateY(22px); transition: transform 900ms var(--mola); filter: drop-shadow(0 10px 14px rgba(0, 0, 0, .5)); }
  .simbolo { fill: none; stroke: #fff; stroke-width: 4; stroke-linecap: round; stroke-linejoin: round; }
  .cadeado rect { fill: #fff; stroke: none; }
  .cadeado .arco { stroke-width: 3.6; animation: tranca 520ms var(--mola); }
  @keyframes tranca { from { transform: translateY(-6px); } }
  .visto { stroke-width: 5; stroke-dasharray: 1; animation: desenha 520ms var(--suave) 420ms backwards; }
  @keyframes desenha { from { stroke-dashoffset: 1; } }
  .varre { fill: #fff; opacity: 0; }
  .corre .varre { opacity: .2; animation: varre 1.9s ease-in-out infinite; }
  @keyframes varre { to { transform: translateY(150px); } }
  .led { fill: rgb(var(--tom)); filter: drop-shadow(0 0 5px rgb(var(--tom))); transition: fill 400ms; }
  .corre .led { animation: pisca .7s steps(2, jump-none) infinite; }
  @keyframes pisca { 50% { opacity: .25; } }
  .pode .cart { transform: translateY(-8px); animation: flutua 2.8s ease-in-out 900ms 4; }
  @keyframes flutua { 50% { transform: translateY(-14px); } }
  .espera .cart { animation: encaixa calc(var(--n) * 1.15s) var(--suave) infinite; }
  @keyframes encaixa { 0%, 4% { transform: translateY(-10px); } 14%, 84% { transform: translateY(22px); } 94%, 100% { transform: translateY(-10px); } }

  /* etapas */
  .trilho { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(var(--n), minmax(0, 1fr)); }
  .et { position: relative; display: flex; flex-direction: column; align-items: center; text-align: center; color: var(--dim); min-width: 0; }
  .et b { margin-top: clamp(9px, .75vw, 16px); padding: 0 4px; font-size: max(12.5px, calc(var(--u) * .95)); font-weight: 680; line-height: 1.2; color: var(--muted); transition: color var(--medio); }
  .et small { min-height: 1.4em; margin-top: 2px; font-size: max(12px, calc(var(--u) * .85)); font-weight: 600; color: rgb(var(--cor, 152, 162, 179)); }
  .no { position: relative; z-index: 1; width: var(--no); height: var(--no); display: grid; place-items: center; border-radius: 50%; background: var(--surf);
    transition: background 400ms, transform 500ms var(--mola); }
  .no .ic { grid-area: 1 / 1; display: flex; width: 42%; transition: opacity 240ms, transform 420ms var(--mola); }
  .no .ic :global(svg) { width: 100%; height: auto; }
  .ic.b { opacity: 0; transform: scale(.4) rotate(-30deg); }
  .anel { position: absolute; inset: 0; width: 100%; height: 100%; transform: rotate(-90deg); }
  .anel circle { fill: none; stroke: var(--linha2); stroke-width: 3; transition: stroke 400ms; }
  .anel .ando { stroke: rgb(var(--cor, 109, 124, 247)); stroke-width: 4; stroke-linecap: round; opacity: 0; transition: stroke-dashoffset 700ms var(--suave), opacity 240ms; }

  .agora { --cor: 168, 148, 255; color: #fff; }
  .agora b { color: #fff; }
  .agora .no { background: rgba(var(--cor), .16); transform: scale(1.08); }
  .agora .ando { opacity: 1; }
  .agora .ando.solto { transform-origin: 32px 32px; animation: gira 1.1s linear infinite; }
  .agora .no::after { content: ''; position: absolute; inset: 0; border-radius: 50%; border: 2px solid rgba(var(--cor), .8); animation: onda 1.9s ease-out infinite; }
  @keyframes onda { from { transform: scale(1); opacity: .8; } to { transform: scale(1.5); opacity: 0; } }
  @keyframes gira { to { transform: rotate(360deg); } }
  .feito { --cor: 52, 211, 153; color: rgb(var(--cor)); }
  .feito b { color: var(--texto); }
  .feito .no { background: rgba(var(--cor), .15); }
  .feito .anel circle:first-child { stroke: rgba(var(--cor), .75); }
  .feito .ic.a { opacity: 0; transform: scale(.4) rotate(30deg); } .feito .ic.b { opacity: 1; transform: none; }
  .erro { --cor: 251, 191, 36; color: rgb(var(--cor)); }
  .erro b { color: var(--texto); }
  .erro .no { background: rgba(var(--cor), .13); }
  .erro .anel circle:first-child { stroke: rgba(var(--cor), .8); }

  .fio { position: absolute; top: calc(var(--no) / 2 - 1.5px); left: calc(50% + var(--no) / 2 + 8px); right: calc(-50% + var(--no) / 2 + 8px); height: 3px; border-radius: 3px; background: var(--linha2); }
  .fio i { position: absolute; inset: 0; border-radius: inherit; background: linear-gradient(90deg, #a894ff, #22d3ee); transform-origin: left; transition: transform 700ms var(--suave); }
  .feito .fio i { background: rgb(var(--cor)); }
  .fio em { position: absolute; inset: -4px 0; opacity: 0; }
  .fio em::before { content: ''; position: absolute; left: -5px; top: 0; width: 11px; height: 11px; border-radius: 50%; background: #fff; box-shadow: 0 0 14px 4px rgba(var(--cor, 34, 211, 238), .9); }
  .agora .fio em { animation: viaja 1.7s var(--suave) infinite; }
  @keyframes viaja { 0% { opacity: 0; transform: translateX(0); } 15% { opacity: 1; } 80% { opacity: 1; } 100% { opacity: 0; transform: translateX(100%); } }

  /* esperando: as etapas acendem uma a uma, em laço */
  .espera .et { --cor: 34, 211, 238; --ciclo: calc(var(--n) * 1.15s); --d: calc(var(--i) * 1.15s); }
  .espera .no::before { content: ''; position: absolute; inset: 0; border-radius: 50%; background: rgba(var(--cor), .16); box-shadow: inset 0 0 0 2.5px rgb(var(--cor)), 0 0 34px -6px rgba(var(--cor), .9);
    opacity: 0; animation: acende var(--ciclo) linear var(--d) infinite; }
  .espera .et:last-child { --cor: 52, 211, 153; }
  @keyframes acende { 0% { opacity: 0; } 4%, 15% { opacity: 1; } 24%, 100% { opacity: 0; } }
  .espera .fio em { animation: passa var(--ciclo) linear var(--d) infinite; }
  @keyframes passa { 0%, 5% { opacity: 0; transform: translateX(0); } 8% { opacity: 1; } 16% { opacity: 1; transform: translateX(100%); } 18%, 100% { opacity: 0; transform: translateX(100%); } }

  /* modo leve, enquanto exporta ou com a janela em segundo plano: nada se mexe sem parar (ver App.svelte); o que muda de valor só troca */
  :global(html.leve) .sinal:not(.pode) :is(.brilho, .cart), :global(html.leve) .sinal :is(.varre, .led, .ando, .fio em), :global(html.leve) .sinal :is(.volta i, .no)::before, :global(html.leve) .sinal .no::after { animation: none; }
  :global(html.leve) .sinal :is(.varre, .volta) { opacity: 0; }
  :global(html.leve) .sinal .agora .no::after { opacity: 1; transform: scale(1.14); border-width: 1px; border-color: rgba(var(--cor), .45); }
  :global(html.leve) .sinal :is(.ando, .fio i) { transition: none; }

  .pausada .et *, .pausada .et *::before, .pausada .et *::after { animation: none !important; }

  /* pé: os ajustes do cartão de um lado, os botões do outro */
  .pe { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px 16px;
    padding-top: max(14px, calc(var(--u) * 1.1)); border-top: 1px solid rgba(255, 255, 255, .08); }
  .aj { display: flex; flex-wrap: wrap; align-items: center; gap: 10px max(16px, calc(var(--u) * .95)); }
  .bt { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 8px; margin-left: auto; }
  .bt:has(:global(.lista)) { flex-basis: 100%; }

  /* estes botões e chaves têm tamanho fixo no resto do app; aqui crescem com o painel */
  .pe { --alt: max(38px, calc(var(--u) * 2.1)); --let: max(13px, calc(var(--u) * .74)); --ch: calc(var(--alt) * .64); }
  .pe :global(.b) { height: var(--alt); padding: 0 calc(var(--alt) * .35); font-size: var(--let); border-radius: calc(var(--alt) * .3); gap: .55em; }
  .pe :global(.b .ic svg) { width: 1.25em; height: 1.25em; }
  .pe :global(.seg) { border-radius: calc(var(--alt) * .3 + 3px); }
  .pe :global(.seg button) { height: calc(var(--alt) - 8px); padding: 0 calc(var(--alt) * .32); font-size: var(--let); border-radius: calc(var(--alt) * .25); }
  .pe :global(.seg .pil) { border-radius: calc(var(--alt) * .25); }
  .pe :global(.ch) { font-size: var(--let); }
  .pe :global(.t) { height: var(--ch); width: calc(var(--ch) * 1.75); --curso: calc(var(--ch) * .75); }
  .pe :global(.t i) { width: calc(var(--ch) - 6px); height: calc(var(--ch) - 6px); }
  .pe :global(.reg), .pe :global(.arq) { font-size: var(--let); }

  /* outro cartão plugado ao mesmo tempo */
  .outro { --tom: 34, 211, 238; display: flex; align-items: center; gap: 6px; height: calc(var(--alt) * .86); padding: 0 .95em; border-radius: 99px; font-size: var(--let); white-space: nowrap;
    color: var(--muted); box-shadow: inset 0 0 0 1.5px rgba(var(--tom), .6); }
  .outro.nao { --tom: 255, 72, 88; } .outro.pode { --tom: 46, 230, 150; }
  .outro i { width: 8px; height: 8px; border-radius: 50%; background: rgb(var(--tom)); }
  .outro b { color: var(--texto); }

  /* janela grande: o conteúdo cresce junto, sem deixar o painel vazio por dentro */
  @media (min-width: 1400px) and (min-height: 860px) { .sinal { --u: min(1.22vw, 2.14vh); } .fala, .trilho { --u: min(1.16vw, 2.04vh); } }
  @media (max-width: 1120px) { .cima { flex-wrap: wrap; } .fala { flex-grow: 1000; min-width: 220px; } .acao { flex-grow: 1; } .pe { gap: 12px 18px; justify-content: flex-start; } .aj, .bt { display: contents; } }
  @media (prefers-reduced-motion: reduce) {
    .sinal *, .sinal *::before, .sinal *::after { animation: none !important; transition: none !important; }
    .volta { display: none; }
  }
</style>
