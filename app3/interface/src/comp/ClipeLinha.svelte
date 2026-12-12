<script>
  // O mesmo vídeo do card, numa linha da lista (modo lista do projeto)
  import { app, ATIVOS, ESTADOS, tempo } from '../lib/estado.svelte.js'
  import { post, arquivo } from '../lib/api.js'
  import Etiqueta from './Etiqueta.svelte'
  import Progresso from './Progresso.svelte'
  import Icone from './Icone.svelte'
  import Tira from './Tira.svelte'
  let { clipe, indice = 0, onabrir, selecionado = false, marcado = false, marcando = false, onmarcar } = $props()
  const ativo = $derived(ATIVOS.includes(clipe.estado) && clipe.estado !== 'na_fila')
  const pct = $derived(clipe.progresso?.pct ?? null)
  const aj = $derived(clipe.ajustes || {})
  const info = $derived(clipe.info || {})
  const podeIniciar = $derived(['novo', 'desatualizado', 'erro', 'cancelado'].includes(clipe.estado))
  const motor = $derived(aj.estab?.motor === 'hsp' ? 'HyperSmooth Pro' : 'Gyroflow')
  const cortes = $derived(aj.corte?.trechos?.length || 0)
  function clique(e) {
    if (marcando || e.metaKey || e.ctrlKey || e.shiftKey) onmarcar?.(e)
    else onabrir?.(clipe)
  }
</script>
<div class="linha" class:selecionado class:marcado role="row" tabindex="0" style:--i={indice} data-clipe={clipe.id}
  onclick={clique} onkeydown={(e) => e.key === 'Enter' && onabrir?.(clipe)}>
  <button class="marca" class:on={marcado} role="checkbox" aria-checked={marcado} aria-label="Selecionar {clipe.nome}"
    onclick={(e) => { e.stopPropagation(); onmarcar?.(e, true) }} onkeydown={(e) => e.stopPropagation()}>
    <svg viewBox="0 0 16 16" width="12" height="12"><path d="M3.5 8.5l3 3 6-7" /></svg>
  </button>
  <div class="mini" style:--c={ESTADOS[clipe.estado]?.cor}>
    {#if clipe.miniatura}<img src={arquivo(clipe.miniatura)} alt="" loading="lazy" />
    {:else}<Icone nome={clipe.camera === 'DJI' ? 'giro' : 'camera'} tam={16} traco={1.5} />{/if}
    {#if clipe.tira}<Tira src={clipe.tira} aspecto={(info.largura || 16) / (info.altura || 9)} />{/if}
  </div>
  <div class="nome">
    <b title={clipe.nome}>{clipe.nome}</b>
    {#if clipe.estado === 'erro' && clipe.erro}<span class="erro" title={clipe.erro}>{clipe.erro}</span>
    {:else}<span class="dim">{clipe.camera || ''}{info.largura ? ` · ${info.largura}×${info.altura}` : ''}{info.fps ? ` · ${Math.round(info.fps)} fps` : ''}</span>{/if}
  </div>
  <span class="col num">{tempo(info.duracao)}</span>
  <span class="col">
    {aj.estab?.proporcao && aj.estab.proporcao !== 'original' ? aj.estab.proporcao : 'Original'}
    {#if aj.cor?.ativa}<i class="tag cor">COR</i>{/if}
    {#if cortes > 1}<i class="tag">{cortes} cortes</i>{/if}
  </span>
  <span class="col dim motor">{motor}</span>
  <div class="est">
    <Etiqueta estado={clipe.estado} />
    {#if ativo}<div class="prog"><Progresso pct={pct} alto={3} /></div>{/if}
  </div>
  <div class="acoes">
    {#if clipe.saida && clipe.estado === 'pronto'}
      <button class="ir" title="Mostrar o arquivo" onclick={(e) => { e.stopPropagation(); post('mostrar', { caminho: clipe.saida }) }}><Icone nome="pasta" tam={14} /></button>
    {/if}
    {#if podeIniciar}
      <button class="ir" title="Estabilizar" onclick={(e) => { e.stopPropagation(); post('clipes/estabilizar', { ids: [clipe.id] }) }}>
        <Icone nome={clipe.estado === 'novo' ? 'play' : 'refazer'} tam={14} />
      </button>
    {/if}
    <button class="ir lixo" title="Excluir do projeto" aria-label="Excluir {clipe.nome}" onkeydown={(e) => e.stopPropagation()}
      onclick={(e) => { e.stopPropagation(); app.excluir = { tipo: 'clipe', id: clipe.id, nome: clipe.nome } }}>
      <Icone nome="lixo" tam={14} />
    </button>
  </div>
</div>
<style>
  .linha { display: grid; grid-template-columns: var(--colunas); align-items: center; gap: 14px;
    padding: 8px 12px; border-radius: var(--r2); border: 1px solid transparent; cursor: default;
    transition: background var(--rapido), border-color var(--rapido); animation: entra 320ms var(--suave) backwards;
    animation-delay: calc(min(var(--i), 20) * 18ms); }
  .linha:hover { background: var(--surf); border-color: var(--linha); }
  .selecionado { border-color: var(--violeta); background: var(--surf); }
  .marcado { background: rgba(34, 211, 238, .07); border-color: rgba(34, 211, 238, .45); }
  .mini { position: relative; width: 100%; aspect-ratio: 16 / 10; border-radius: 7px; overflow: hidden; display: grid; place-items: center; color: var(--dim);
    background: var(--surf2); box-shadow: 0 0 0 1px var(--linha); }
  .mini img { width: 100%; height: 100%; object-fit: cover; }
  .nome { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .nome b { font-size: 13.5px; font-weight: 650; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .nome span { font-size: 11.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .erro { color: var(--erro); }
  .col { font-size: 12.5px; color: var(--muted); display: flex; align-items: center; gap: 6px; white-space: nowrap; }
  :global(.estreita) .motor { display: none; }
  .tag { font-style: normal; font-size: 10px; font-weight: 800; padding: 1px 6px; border-radius: 5px; background: var(--surf3); color: var(--texto); }
  .tag.cor { background: var(--grad); color: #fff; }
  .est { display: flex; flex-direction: column; gap: 6px; align-items: flex-start; }
  .prog { width: 100%; }
  .acoes { display: flex; gap: 4px; justify-content: flex-end; }
  .ir { width: 28px; height: 28px; border-radius: 8px; border: 1px solid var(--linha2); background: var(--surf2); color: var(--texto);
    display: grid; place-items: center; transition: background var(--medio), transform var(--rapido); }
  .ir:hover { background: var(--violeta); border-color: transparent; }
  .lixo { color: var(--muted); background: transparent; border-color: transparent; }
  .lixo:hover { background: rgba(248, 113, 113, .16); color: var(--erro); }
  .ir:active { transform: scale(.9); }
  .marca { width: 20px; height: 20px; border-radius: 6px; padding: 0; display: grid; place-items: center; border: 1.5px solid var(--linha2);
    background: transparent; transition: background var(--rapido), border-color var(--rapido); }
  .linha:hover .marca { border-color: var(--muted); }
  .marca svg { fill: none; stroke: #fff; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round;
    stroke-dasharray: 16; stroke-dashoffset: 16; transition: stroke-dashoffset 220ms var(--suave); }
  .marca.on { background: var(--violeta); border-color: transparent; }
  .marca.on svg { stroke-dashoffset: 0; }
  @keyframes entra { from { opacity: 0; transform: translateY(6px); } }
  @media (prefers-reduced-motion: reduce) { .linha { animation: none; } .marca svg { transition: none; } }
</style>
