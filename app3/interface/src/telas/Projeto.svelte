<script>
  import { app, clipesDe, projetoAtivo, toast, encurtar } from '../lib/estado.svelte.js'
  import { post, nativo } from '../lib/api.js'
  import ClipeCard from '../comp/ClipeCard.svelte'
  import ClipeLinha from '../comp/ClipeLinha.svelte'
  import { ATIVOS } from '../lib/estado.svelte.js'
  import { fly } from 'svelte/transition'
  import Botao from '../comp/Botao.svelte'
  import Icone from '../comp/Icone.svelte'
  import Seg from '../comp/Seg.svelte'
  import PainelExportacao from '../comp/PainelExportacao.svelte'
  const proj = $derived(projetoAtivo())
  const clipes = $derived(proj ? clipesDe(proj.id) : [])
  let filtro = $state('todos')
  const FILTROS = { todos: 'Todos', esperando: 'Esperando você', trabalhando: 'Trabalhando', prontos: 'Prontos' }
  const grupo = (c) => (c.estado === 'pronto' ? 'prontos'
    : ['novo', 'desatualizado', 'erro', 'cancelado'].includes(c.estado) ? 'esperando' : 'trabalhando')
  // ordem da grade e da lista (fica lembrada)
  const ORDENS = { chegada: 'Chegada', nome: 'Nome', duracao: 'Duração', situacao: 'Situação' }
  let ordem = $state(ORDENS[localStorage.getItem('ffpv.ordem')] ? localStorage.getItem('ffpv.ordem') : 'chegada')
  $effect(() => localStorage.setItem('ffpv.ordem', ordem))
  const PESO = { erro: 0, desatualizado: 1, novo: 2, cancelado: 3, pronto: 9 }
  const ordenar = (l) => ordem === 'nome' ? [...l].sort((a, b) => a.nome.localeCompare(b.nome, 'pt', { numeric: true }))
    : ordem === 'duracao' ? [...l].sort((a, b) => (b.info?.duracao || 0) - (a.info?.duracao || 0))
    : ordem === 'situacao' ? [...l].sort((a, b) => (PESO[a.estado] ?? 5) - (PESO[b.estado] ?? 5))
    : l
  const visiveis = $derived(ordenar(filtro === 'todos' ? clipes : clipes.filter((c) => grupo(c) === filtro)))
  const esperando = $derived(clipes.filter((c) => grupo(c) === 'esperando'))
  const manual = $derived(app.prefs.modo === 'manual')
  let lateral = $state(null)   // null = segue o modo (aberta no manual)
  const mostraLateral = $derived(lateral ?? manual)
  // ---- grade ou lista (fica lembrado)
  // lista, miniaturas pequenas (grade) ou grandes
  let vista = $state(['lista', 'grande'].includes(localStorage.getItem('ffpv.vista')) ? localStorage.getItem('ffpv.vista') : 'grade')
  $effect(() => localStorage.setItem('ffpv.vista', vista))
  // ---- vários vídeos selecionados
  let marcados = $state([])          // ids
  let ancora = null                  // último marcado (para o Shift + clique)
  const marcadosSet = $derived(new Set(marcados))
  const sel = $derived(clipes.filter((c) => marcadosSet.has(c.id)))
  $effect(() => {                    // vídeo excluído ou outro projeto: sai da seleção
    const ids = new Set(clipes.map((c) => c.id))
    if (marcados.some((id) => !ids.has(id))) marcados = marcados.filter((id) => ids.has(id))
  })
  let projSel = null
  $effect(() => {                    // trocou de projeto: começa sem nada marcado
    const id = proj?.id ?? null
    if (id !== projSel) { projSel = id; marcados = []; ancora = null }
  })
  function marcar(c, e, soEste = false) {
    const ids = visiveis.map((x) => x.id)
    if (e?.shiftKey && ancora && ids.includes(ancora)) {
      const [a, b] = [ids.indexOf(ancora), ids.indexOf(c.id)].sort((x, y) => x - y)
      marcados = [...new Set([...marcados, ...ids.slice(a, b + 1)])]
    } else if (marcadosSet.has(c.id)) marcados = marcados.filter((id) => id !== c.id)
    else marcados = [...marcados, c.id]
    ancora = c.id
  }
  const tudoMarcado = $derived(visiveis.length > 0 && visiveis.every((c) => marcadosSet.has(c.id)))
  function marcarTudo() { marcados = tudoMarcado ? [] : visiveis.map((c) => c.id) }
  function tecla(e) {
    if (app.clipeAberto || app.excluir || e.target.closest?.('input, textarea')) return
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'a' && visiveis.length) { e.preventDefault(); marcados = visiveis.map((c) => c.id) }
    else if (e.key === 'Escape' && marcados.length) marcados = []
    else if ((e.key === 'Backspace' || e.key === 'Delete') && marcados.length) excluirMarcados()
  }
  const podem = $derived(sel.filter((c) => ['novo', 'desatualizado', 'erro', 'cancelado'].includes(c.estado)))
  const rodando = $derived(sel.filter((c) => ATIVOS.includes(c.estado)))
  const prontos = $derived(sel.filter((c) => c.estado === 'pronto'))
  async function estabilizarMarcados(lista) {
    await post('clipes/estabilizar', { ids: lista.map((c) => c.id) })
    toast(`${lista.length} vídeo${lista.length > 1 ? 's' : ''} na fila.`, 'ok')
    marcados = []
  }
  async function cancelarMarcados() {
    for (const c of rodando) await post('clipes/cancelar', { id: c.id }).catch(() => {})
    toast(`${rodando.length} vídeo${rodando.length > 1 ? 's' : ''} cancelado${rodando.length > 1 ? 's' : ''}.`, 'ok')
  }
  function excluirMarcados() {
    if (!sel.length) return
    app.excluir = sel.length === 1 ? { tipo: 'clipe', id: sel[0].id, nome: sel[0].nome }
      : { tipo: 'clipes', ids: sel.map((c) => c.id), nome: `${sel.length} vídeos` }
  }
  let novoNome = $state('')
  let criando = $state(false)
  async function criar() {
    if (!novoNome.trim()) return
    await post('projetos/criar', { nome: novoNome })
    novoNome = ''; criando = false
    toast('Projeto criado. Os próximos cartões entram nele.', 'ok')
  }
  // onde os estabilizados deste projeto são salvos
  const exporta = $derived(proj?.exportar || proj?.pasta)
  async function exportarEm(pasta) {
    try {
      await post('projetos/exportar', { id: proj.id, pasta })
      toast('Pronto: os próximos vídeos deste projeto saem nessa pasta. Os que já saíram continuam onde estão.', 'ok', null, 6)
    } catch (e) { toast(`Não mudei a pasta: ${e.message}`, 'erro') }
  }
  async function trocarPasta() {
    const n = nativo()
    if (!n) return toast('Disponível na janela do app.', 'info')
    const p = await n.escolher_pasta('Onde exportar os vídeos deste projeto')
    if (p) exportarEm(p)
  }
  async function adicionar() {
    const n = nativo()
    if (!n) return toast('Arraste os vídeos para esta tela.', 'info')
    const caminhos = await n.escolher_videos()
    if (caminhos?.length) {
      const r = await post('importar', { caminhos, projeto: proj?.id, iniciar: false })
      toast(`${r.novos + (r.existentes?.length || 0)} vídeo(s) no projeto. Ajuste e clique em Estabilizar.`, 'ok')
    }
  }
</script>
<svelte:window onkeydown={tecla} />
<div class="tela">
  {#if proj}
    <header>
      <div class="titulo">
        <div class="caps">Projeto</div>
        <h1>{proj.nome}</h1>
        <div class="onde">
          <span class="dim">Exporta em</span>
          <button class="pasta dim" onclick={() => post('mostrar', { caminho: exporta })} title={exporta}>
            <Icone nome="pasta" tam={14} /> {encurtar(exporta)}
          </button>
          <button class="trocar" onclick={trocarPasta}>Mudar</button>
          {#if proj.exportar}<button class="trocar" onclick={() => exportarEm(null)}>Voltar para a pasta do projeto</button>{/if}
          <span class="dim">·</span>
          <button class="trocar apagar" onclick={() => (app.excluir = { tipo: 'projeto', id: proj.id, nome: proj.nome })}>Excluir projeto</button>
        </div>
      </div>
      <div class="acoes">
        <Botao tipo="sutil" icone="mais" onclick={() => (criando = !criando)}>Novo projeto</Botao>
        <Botao tipo="fantasma" icone="filme" onclick={adicionar}>Adicionar vídeos</Botao>
        {#if esperando.length}
          <Botao tipo="primario" icone="play" onclick={() => post('clipes/estabilizar', { ids: esperando.map((c) => c.id) })}>
            {manual ? 'Exportar' : 'Estabilizar'} {esperando.length}
          </Botao>
        {/if}
      </div>
    </header>
  {:else}
    <header><div><h1>{app.projetos.length ? 'Nenhum projeto aberto' : 'Nenhum projeto ainda'}</h1><p class="muted">Crie um projeto ou plugue um cartão — ele cria um projeto com a data de hoje.</p></div></header>
  {/if}

  {#if criando || !proj}
    <form class="novo" onsubmit={(e) => { e.preventDefault(); criar() }}>
      <input placeholder="Nome do projeto (ex.: Casamento Ana e Leo)" bind:value={novoNome} />
      <Botao tipo="primario" icone="ok" onclick={criar} desativado={!novoNome.trim()}>Criar</Botao>
    </form>
  {/if}

  {#if proj}
    <div class="barra">
      <Seg rotulo="Filtro" valor={filtro} onchange={(k) => (filtro = k)}
        opcoes={Object.entries(FILTROS).map(([k, txt]) => [k, txt, k === 'todos' ? clipes.length : clipes.filter((c) => grupo(c) === k).length])} />
      <div class="dir">
      <label class="ordem" title="Ordem dos vídeos">
        <svg viewBox="0 0 16 16" width="14" height="14"><path d="M4 3v10M2 11l2 2 2-2M9 4h5M9 8h3.5M9 12h2"/></svg>
        <select bind:value={ordem} aria-label="Ordem dos vídeos">
          {#each Object.entries(ORDENS) as [k, txt]}<option value={k}>{txt}</option>{/each}
        </select>
      </label>
      <div class="vistas" role="radiogroup" aria-label="Ver como">
        <button role="radio" aria-checked={vista === 'grade'} class:on={vista === 'grade'} onclick={() => (vista = 'grade')} title="Miniaturas pequenas">
          <svg viewBox="0 0 16 16" width="15" height="15"><rect x="2" y="2" width="5" height="5" rx="1.2"/><rect x="9" y="2" width="5" height="5" rx="1.2"/><rect x="2" y="9" width="5" height="5" rx="1.2"/><rect x="9" y="9" width="5" height="5" rx="1.2"/></svg>
        </button>
        <button role="radio" aria-checked={vista === 'grande'} class:on={vista === 'grande'} onclick={() => (vista = 'grande')} title="Miniaturas grandes">
          <svg viewBox="0 0 16 16" width="15" height="15"><rect x="2" y="2.5" width="12" height="7.5" rx="1.4"/><path d="M2.5 13h11"/></svg>
        </button>
        <button role="radio" aria-checked={vista === 'lista'} class:on={vista === 'lista'} onclick={() => (vista = 'lista')} title="Lista">
          <svg viewBox="0 0 16 16" width="15" height="15"><path d="M5.5 4h8.5M5.5 8h8.5M5.5 12h8.5"/><circle cx="2.6" cy="4" r=".9"/><circle cx="2.6" cy="8" r=".9"/><circle cx="2.6" cy="12" r=".9"/></svg>
        </button>
      </div>
      <button class="painel-b" class:on={mostraLateral} aria-pressed={mostraLateral} onclick={() => (lateral = !mostraLateral)}
        title="Como os vídeos novos vão sair: estabilização, cor e corte">
        <Icone nome="ajustes" tam={16} /> Ajustes de exportação <span class="chev"><Icone nome="seta" tam={14} /></span>
      </button>
      </div>
    </div>
    <div class="corpo">
    <div class="lista">
    {#if visiveis.length}
      {#if vista === 'lista'}
        <div class="tabela" class:estreita={mostraLateral} data-zona="grade" role="table">
          <div class="cab" role="row">
            <button class="marca-tudo" class:on={tudoMarcado} class:meio={marcados.length && !tudoMarcado} role="checkbox" aria-checked={tudoMarcado}
              aria-label="Selecionar todos" onclick={marcarTudo}>
              <svg viewBox="0 0 16 16" width="12" height="12"><path d={tudoMarcado ? 'M3.5 8.5l3 3 6-7' : 'M4 8h8'} /></svg>
            </button>
            <span></span><span>Vídeo</span><span>Duração</span><span>Saída</span><span class="motor">Motor</span><span>Situação</span><span></span>
          </div>
          {#each visiveis as c, i (c.id)}
            <ClipeLinha clipe={c} indice={i} selecionado={app.clipeAberto === c.id} marcado={marcadosSet.has(c.id)} marcando={marcados.length > 0}
              onmarcar={(e) => marcar(c, e)} onabrir={(x) => (app.clipeAberto = x.id)} />
          {/each}
        </div>
      {:else}
        <div class="grade" class:grande={vista === 'grande'} data-zona="grade">
          {#each visiveis as c, i (c.id)}
            <ClipeCard clipe={c} indice={i} selecionado={app.clipeAberto === c.id} marcado={marcadosSet.has(c.id)} marcando={marcados.length > 0}
              onmarcar={(e) => marcar(c, e)} onabrir={(x) => (app.clipeAberto = x.id)} />
          {/each}
        </div>
      {/if}
    {:else}
      <div class="vazio" data-zona="grade">
        <Icone nome="filme" tam={34} traco={1.3} />
        <b>{clipes.length ? 'Nada aqui neste filtro' : 'Arraste vídeos para cá'}</b>
        <span class="muted">{clipes.length ? '' : 'Ou plugue o cartão. Soltar aqui só adiciona — nada começa sozinho.'}</span>
      </div>
    {/if}
    </div>
    {#if mostraLateral}<PainelExportacao {clipes} onfechar={() => (lateral = false)} />{/if}
    </div>
    {#if marcados.length}
      <div class="selbar" role="toolbar" aria-label="Vídeos selecionados" transition:fly={{ y: 16, duration: 260 }}>
        <span class="qtd"><b class="num">{marcados.length}</b> selecionado{marcados.length > 1 ? 's' : ''}</span>
        <button class="lk" onclick={marcarTudo}>{tudoMarcado ? 'Tirar todos' : `Todos (${visiveis.length})`}</button>
        <span class="sep"></span>
        {#if podem.length}<Botao tipo="primario" icone="play" onclick={() => estabilizarMarcados(podem)}>{manual ? 'Exportar' : 'Estabilizar'} {podem.length}</Botao>{/if}
        {#if prontos.length}<Botao tipo="sutil" icone="refazer" onclick={() => estabilizarMarcados(prontos)}>Refazer {prontos.length}</Botao>{/if}
        {#if rodando.length}<Botao tipo="sutil" icone="x" onclick={cancelarMarcados}>Cancelar {rodando.length}</Botao>{/if}
        <Botao tipo="sutil" icone="lixo" onclick={excluirMarcados}>Excluir</Botao>
        <button class="fechar" onclick={() => (marcados = [])} aria-label="Limpar seleção" title="Limpar seleção (Esc)"><Icone nome="x" tam={15} /></button>
      </div>
    {/if}
  {/if}
</div>
<style>
  .tela { padding: 28px 36px 40px; display: flex; flex-direction: column; gap: 18px; }
  header { display: flex; justify-content: space-between; align-items: flex-end; gap: 20px; flex-wrap: wrap; }
  .titulo { min-width: 0; }
  h1 { font-size: 28px; margin: 4px 0; letter-spacing: -.025em; }
  .pasta { display: inline-flex; align-items: center; gap: 6px; background: none; border: none; padding: 2px 0; font-size: 12.5px; max-width: 520px;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .onde { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12.5px; }
  .trocar { background: none; border: none; padding: 2px 0; color: var(--ciano); font-size: 12.5px; font-weight: 650; }
  .trocar:hover { text-decoration: underline; }
  .apagar { color: var(--muted); }
  .apagar:hover { color: var(--erro); }
  .pasta:hover { color: var(--ciano); }
  .acoes { display: flex; gap: 8px; flex-wrap: wrap; }
  .novo { display: flex; gap: 10px; animation: abre 260ms var(--suave); }
  .novo input { flex: 1; height: 44px; border-radius: 12px; color: var(--texto); border: 1px solid var(--linha2); background: var(--surf); padding: 0 16px; font-size: 15px;
    user-select: text; transition: border-color var(--medio); }
  .novo input:focus { outline: none; border-color: var(--violeta); }
  .barra { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
  .painel-b { display: inline-flex; align-items: center; gap: 8px; height: 36px; padding: 0 10px 0 12px; border-radius: 11px; border: 1px solid var(--linha);
    background: var(--bg2); color: var(--muted); font-weight: 600; font-size: 12.5px; transition: color var(--rapido), border-color var(--rapido), background var(--rapido); }
  .painel-b:hover { color: var(--texto); border-color: var(--linha2); }
  .painel-b.on { color: var(--texto); background: var(--surf2); border-color: var(--linha2); }
  .chev { display: flex; color: var(--dim); transition: transform var(--medio) var(--suave); }
  .painel-b.on .chev { transform: rotate(180deg); color: var(--ciano); }
  .corpo { display: flex; gap: 18px; align-items: flex-start; }
  .lista { flex: 1; min-width: 0; }
  .dir { display: flex; align-items: center; gap: 8px; }
  .ordem { display: flex; align-items: center; gap: 6px; height: 36px; padding: 0 8px 0 10px; border-radius: 11px; border: 1px solid var(--linha);
    background: var(--bg2); color: var(--muted); transition: border-color var(--rapido), color var(--rapido); }
  .ordem:hover { border-color: var(--linha2); color: var(--texto); }
  .ordem svg { fill: none; stroke: currentColor; stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; }
  .ordem select { background: none; border: 0; color: var(--texto); font: inherit; font-size: 12.5px; font-weight: 600; outline: none; cursor: pointer; }
  .ordem option { background: var(--surf); }
  .vistas { display: flex; padding: 3px; gap: 2px; border-radius: 11px; border: 1px solid var(--linha); background: var(--bg2); }
  .vistas button { width: 32px; height: 28px; border-radius: 8px; border: 0; background: none; color: var(--dim); display: grid; place-items: center;
    transition: color var(--rapido), background var(--rapido); }
  .vistas button:hover { color: var(--texto); }
  .vistas button.on { background: var(--surf3); color: var(--texto); }
  .vistas svg { fill: none; stroke: currentColor; stroke-width: 1.5; stroke-linecap: round; }
  .vistas circle { fill: currentColor; stroke: none; }
  .tabela { display: flex; flex-direction: column; gap: 2px;
    --colunas: 22px 64px minmax(180px, 1fr) 58px 110px 120px 140px 96px; }
  /* com o painel de ajustes aberto falta largura: sai a coluna do motor e o nome continua legível */
  .tabela.estreita { --colunas: 22px 56px minmax(150px, 1fr) 50px 96px 132px 64px; }
  .estreita .motor { display: none; }
  .cab { display: grid; grid-template-columns: var(--colunas); gap: 14px; align-items: center;
    padding: 0 12px 8px; border-bottom: 1px solid var(--linha); margin-bottom: 4px;
    font-size: 11px; font-weight: 650; letter-spacing: .04em; text-transform: uppercase; color: var(--dim); }
  .marca-tudo { width: 20px; height: 20px; border-radius: 6px; padding: 0; display: grid; place-items: center; border: 1.5px solid var(--linha2); background: transparent; }
  .marca-tudo svg { fill: none; stroke: transparent; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }
  .marca-tudo.on, .marca-tudo.meio { background: var(--violeta); border-color: transparent; }
  .marca-tudo.on svg, .marca-tudo.meio svg { stroke: #fff; }
  .selbar { position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%); z-index: 40; display: flex; align-items: center; gap: 8px;
    padding: 8px 8px 8px 16px; border-radius: 16px; background: rgba(26, 31, 40, .96); backdrop-filter: blur(16px);
    border: 1px solid var(--linha2); box-shadow: var(--sombra); white-space: nowrap; }
  .qtd { font-size: 13px; color: var(--muted); }
  .qtd b { color: var(--texto); font-size: 14px; }
  .lk { background: none; border: 0; color: var(--ciano); font-size: 12.5px; font-weight: 650; padding: 4px 6px; border-radius: 6px; }
  .lk:hover { background: var(--surf3); }
  .sep { width: 1px; height: 22px; background: var(--linha2); margin: 0 4px; }
  .fechar { width: 32px; height: 32px; border-radius: 9px; border: 0; background: none; color: var(--muted); display: grid; place-items: center; }
  .fechar:hover { background: var(--surf3); color: var(--texto); }
  .grade { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 14px; }
  .grade.grande { grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); gap: 18px; }
  .vazio { border: 1.5px dashed var(--linha2); border-radius: var(--r4); padding: 60px 20px; display: flex; flex-direction: column; align-items: center; gap: 8px; color: var(--dim); }
  .vazio b { color: var(--texto); font-size: 16px; }
  @keyframes abre { from { opacity: 0; transform: translateY(-6px); } }
</style>
