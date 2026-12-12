<script>
  import { app, ATIVOS, ESTADOS, tempo } from '../lib/estado.svelte.js'
  import { post, arquivo } from '../lib/api.js'
  import Etiqueta from './Etiqueta.svelte'
  import Progresso from './Progresso.svelte'
  import Icone from './Icone.svelte'
  import Tira from './Tira.svelte'
  import { luz } from '../lib/efeitos.js'
  // marcado = na seleção (vários vídeos); marcando = já há algo marcado: o clique só marca e desmarca
  let { clipe, indice = 0, onabrir, selecionado = false, marcado = false, marcando = false, onmarcar } = $props()
  function clique(e) {
    if (onmarcar && (marcando || e.metaKey || e.ctrlKey || e.shiftKey)) onmarcar(e)
    else onabrir?.(clipe)
  }
  const ativo = $derived(ATIVOS.includes(clipe.estado) && clipe.estado !== 'na_fila')
  const pct = $derived(clipe.progresso?.pct ?? null)
  const aj = $derived(clipe.ajustes || {})
  // miniatura no formato de saída (9:16, 1:1…): o quadro mostra o que vai sair, centralizado como no render
  const PROP = { '16:9': 16 / 9, '4:3': 4 / 3, '9:16': 9 / 16, '4:5': 4 / 5, '1:1': 1 }
  const razao = $derived(PROP[aj.estab?.proporcao] ?? ((clipe.info?.largura || 16) / (clipe.info?.altura || 9)))
  const CAIXA = 16 / 10
  const tamQuadro = $derived(razao >= CAIXA ? { w: 100, h: (CAIXA / razao) * 100 } : { w: (razao / CAIXA) * 100, h: 100 })
  let passando = $state(false), pos = $state(0)   // mouse correndo a miniatura
  const podeIniciar = $derived(['novo', 'desatualizado', 'erro', 'cancelado'].includes(clipe.estado))
</script>
<div class="clipe" use:luz data-clipe={clipe.id} class:selecionado class:marcado class:marcando role="button" tabindex="0" style:--i={indice}
  onclick={clique} onkeydown={(e) => e.key === 'Enter' && onabrir?.(clipe)}>
  <div class="mini" style:--c={ESTADOS[clipe.estado]?.cor}>
    {#if onmarcar}
      <button class="marca" class:on={marcado} role="checkbox" aria-checked={marcado} aria-label="Selecionar {clipe.nome}"
        title="Selecionar (⌘/Ctrl + clique; Shift + clique para um intervalo)"
        onclick={(e) => { e.stopPropagation(); onmarcar(e, true) }} onkeydown={(e) => e.stopPropagation()}>
        <svg viewBox="0 0 16 16" width="12" height="12"><path d="M3.5 8.5l3 3 6-7" /></svg>
      </button>
    {/if}
    {#if clipe.miniatura}
      <img class="fundo" src={arquivo(clipe.miniatura)} alt="" loading="lazy" />
      <div class="quadro" style:width="{tamQuadro.w}%" style:height="{tamQuadro.h}%">
        <img src={arquivo(clipe.miniatura)} alt="" loading="lazy" />
      </div>
    {:else}<div class="cam"><Icone nome={clipe.camera === 'DJI' ? 'giro' : 'camera'} tam={22} traco={1.5} /></div>{/if}
    {#if clipe.tira}<Tira src={clipe.tira} aspecto={(clipe.info?.largura || 16) / (clipe.info?.altura || 9)} caixa={tamQuadro} bind:ativo={passando} bind:pos />{/if}
    <span class="dur num" class:passando>{passando ? tempo(pos * (clipe.info?.duracao || 0)) : tempo(clipe.info?.duracao)}</span>
    {#if aj.estab?.proporcao && aj.estab.proporcao !== 'original'}<span class="prop">{aj.estab.proporcao}</span>{/if}
    {#if aj.cor?.ativa}<span class="cor">COR</span>{/if}
    {#if aj.corte?.trechos?.length > 1}<span class="cortes" title="Sai em {aj.corte.trechos.length} arquivos">{aj.corte.trechos.length} cortes</span>{/if}
  </div>
  <div class="corpo">
    <div class="nome" title={clipe.nome}>{clipe.nome}</div>
    <div class="linha">
      <Etiqueta estado={clipe.estado} />
      <button class="ir lixo" title="Excluir do projeto" aria-label="Excluir {clipe.nome}"
        onkeydown={(e) => e.stopPropagation()}
        onclick={(e) => { e.stopPropagation(); app.excluir = { tipo: 'clipe', id: clipe.id, nome: clipe.nome } }}>
        <Icone nome="lixo" tam={14} />
      </button>
      {#if podeIniciar}
        <button class="ir" title="Estabilizar" onclick={(e) => { e.stopPropagation(); post('clipes/estabilizar', { ids: [clipe.id] }) }}>
          <Icone nome={clipe.estado === 'novo' ? 'play' : 'refazer'} tam={14} />
        </button>
      {/if}
    </div>
    {#if ativo}<div class="prog"><Progresso pct={pct} alto={4} /></div>{/if}
    {#if clipe.estado === 'erro' && clipe.erro}<div class="erro" title={clipe.erro}>{clipe.erro}</div>{/if}
  </div>
</div>
<style>
  .clipe { border-radius: var(--r3); background: var(--surf); border: 1px solid var(--linha); overflow: hidden; box-shadow: var(--relevo);
    transition: transform var(--medio) var(--suave), border-color var(--medio), box-shadow var(--medio);
    animation: entra 420ms var(--suave) backwards; animation-delay: calc(var(--i) * 30ms); }
  .clipe:hover { transform: translateY(-3px); border-color: var(--linha2); box-shadow: var(--sombra); }
  .selecionado { border-color: var(--violeta); box-shadow: 0 0 0 1px var(--violeta), var(--sombra-viva); }
  .mini { position: relative; aspect-ratio: 16/10; display: grid; place-items: center; color: var(--dim);
    background: radial-gradient(120% 90% at 30% 20%, color-mix(in srgb, var(--c) 16%, var(--surf2)), var(--bg2)); }
  .cam { opacity: .7; }
  .mini { overflow: hidden; }
  img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; animation: aparece 400ms var(--suave); }
  img.fundo { filter: blur(14px) brightness(.45) saturate(1.2); transform: scale(1.15); }
  .quadro { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); overflow: hidden; border-radius: 4px;
    box-shadow: 0 0 0 1px rgba(255, 255, 255, .12), 0 8px 24px -8px #000;
    transition: width 360ms var(--suave), height 360ms var(--suave); }
  @keyframes aparece { from { opacity: 0; } }
  .dur, .prop, .cor, .cortes { z-index: 1; position: absolute; font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 6px;
    background: rgba(0, 0, 0, .55); backdrop-filter: blur(6px); color: var(--texto); }
  .dur { right: 8px; bottom: 10px; }
  .dur.passando { background: rgba(255, 255, 255, .92); color: #0b0b10; }
  .prop { left: 8px; bottom: 8px; color: var(--ciano); }
  .cor { left: 8px; top: 8px; color: #fff; background: var(--grad); }
  .cortes { right: 8px; top: 8px; color: var(--texto); }
  .marca { position: absolute; z-index: 2; left: 8px; top: 8px; width: 22px; height: 22px; border-radius: 7px; padding: 0;
    display: grid; place-items: center; border: 1.5px solid rgba(255, 255, 255, .7); background: rgba(0, 0, 0, .45); backdrop-filter: blur(6px);
    opacity: 0; transform: scale(.85); transition: opacity var(--rapido), transform var(--medio) var(--mola), background var(--rapido), border-color var(--rapido); }
  .marca svg { fill: none; stroke: #fff; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round;
    stroke-dasharray: 16; stroke-dashoffset: 16; transition: stroke-dashoffset 220ms var(--suave); }
  .clipe:hover .marca, .marcando .marca, .marca:focus-visible { opacity: 1; transform: none; }
  .marca.on { background: var(--violeta); border-color: transparent; }
  .marca.on svg { stroke-dashoffset: 0; }
  .marcado { border-color: var(--ciano); box-shadow: 0 0 0 1px var(--ciano), var(--sombra); }
  .marcando .cor { left: 38px; }
  .clipe:hover .cor { left: 38px; }
  .cor { transition: left var(--medio) var(--suave); }
  @media (prefers-reduced-motion: reduce) { .marca, .marca svg, .cor { transition: none; } }
  .corpo { padding: 10px 12px 12px; }
  .nome { font-weight: 650; font-size: 13.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-bottom: 8px; }
  .linha { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .ir { width: 28px; height: 28px; border-radius: 8px; border: 1px solid var(--linha2); background: var(--surf2); color: var(--texto);
    display: grid; place-items: center; transition: background var(--medio), transform var(--rapido); }
  .ir:hover { background: var(--violeta); border-color: transparent; }
  .lixo { margin-left: auto; color: var(--muted); background: transparent; border-color: transparent; }
  .lixo:hover { background: rgba(248, 113, 113, .16); color: var(--erro); }
  .ir:active { transform: scale(.9); }
  .prog { margin-top: 10px; }
  .erro { margin-top: 8px; font-size: 12px; color: var(--erro); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  @keyframes entra { from { opacity: 0; transform: translateY(10px) scale(.98); } }
</style>
