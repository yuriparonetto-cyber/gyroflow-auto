<script>
  import { app, clipesDe, projetoAtivo, toast, encurtar } from '../lib/estado.svelte.js'
  import { post, nativo } from '../lib/api.js'
  import ClipeCard from '../comp/ClipeCard.svelte'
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
  const visiveis = $derived(filtro === 'todos' ? clipes : clipes.filter((c) => grupo(c) === filtro))
  const esperando = $derived(clipes.filter((c) => grupo(c) === 'esperando'))
  const manual = $derived(app.prefs.modo === 'manual')
  let lateral = $state(null)   // null = segue o modo (aberta no manual)
  const mostraLateral = $derived(lateral ?? manual)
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
      <button class="painel-b" class:on={mostraLateral} aria-pressed={mostraLateral} onclick={() => (lateral = !mostraLateral)}
        title="Como os vídeos novos vão sair: estabilização, cor e corte">
        <Icone nome="ajustes" tam={16} /> Ajustes de exportação <span class="chev"><Icone nome="seta" tam={14} /></span>
      </button>
    </div>
    <div class="corpo">
    <div class="lista">
    {#if visiveis.length}
      <div class="grade" data-zona="grade">
        {#each visiveis as c, i (c.id)}
          <ClipeCard clipe={c} indice={i} selecionado={app.clipeAberto === c.id} onabrir={(x) => (app.clipeAberto = x.id)} />
        {/each}
      </div>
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
  .grade { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 14px; }
  .vazio { border: 1.5px dashed var(--linha2); border-radius: var(--r4); padding: 60px 20px; display: flex; flex-direction: column; align-items: center; gap: 8px; color: var(--dim); }
  .vazio b { color: var(--texto); font-size: 16px; }
  @keyframes abre { from { opacity: 0; transform: translateY(-6px); } }
</style>
