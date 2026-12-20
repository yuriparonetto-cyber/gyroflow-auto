<script>
  import { app, clipesAtuais, clipesDe, projetoAtivo } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import { luz } from '../lib/efeitos.js'
  import CartaoAviso from '../comp/CartaoAviso.svelte'
  import SinalCartao from '../comp/SinalCartao.svelte'
  import { principal } from '../lib/sinal.js'
  import ClipeCard from '../comp/ClipeCard.svelte'
  import Botao from '../comp/Botao.svelte'
  import Icone from '../comp/Icone.svelte'
  const atuais = $derived(clipesAtuais())
  const proj = $derived(projetoAtivo())
  const clipes = $derived(proj ? clipesDe(proj.id) : [])
  let todos = $state(false)
  const ordenados = $derived([...app.projetos].sort((a, b) => (b.criado || 0) - (a.criado || 0)))
  const recentes = $derived(todos ? ordenados : ordenados.slice(0, 8))
  const manual = $derived(app.prefs.modo === 'manual')
  // acabou agora há pouco (vídeos arrastados): o painel comemora por uns segundos
  let acabou = $state(false), tAcabou = 0, tinha = false
  $effect(() => {
    const agora = atuais.length > 0
    if (tinha && !agora) { acabou = true; clearTimeout(tAcabou); tAcabou = setTimeout(() => (acabou = false), 12000) }
    if (agora) acabou = false
    tinha = agora
  })
  const sinal = $derived(principal(app.sinais))
  // vídeos do projeto, do mais novo para o mais antigo, em linhas completas: quantos cabem depende da largura e da altura
  let largura = $state(0), altura = $state(0)
  const VAO = 14
  const cabem = $derived(Math.max(1, Math.floor((largura + VAO) / ((largura > 1500 ? 264 : 224) + VAO))))
  // poucos vídeos: cartões maiores (até 460 px), com uma vaga para soltar mais
  const cols = $derived(Math.min(cabem, Math.max(clipes.length + 1, Math.ceil((largura + VAO) / (460 + VAO)))))
  const mostra = $derived([...clipes].reverse().slice(0, cols * (altura > 1140 ? 2 : 1)))
  const sobra = $derived((cols - (mostra.length % cols)) % cols)
  const abrir = (c) => { app.tela = 'projeto'; app.clipeAberto = c.id }
</script>
<svelte:window bind:innerHeight={altura} />
<div class="tela">
  <!-- tudo num painel só: estado, etapas, andamento, ajustes do cartão e botões da fila -->
  <SinalCartao {acabou} />
  {#each app.cartoes as c (c.id)}{#if c.id !== sinal?.id}<CartaoAviso cartao={c} dentro />{/if}{/each}

  <!-- Os vídeos do projeto completam a tela: as linhas fecham sempre na borda (o que sobra vira a área de soltar) -->
  <section class="videos" bind:clientWidth={largura}>
    {#if clipes.length}
      <div class="cab-rec">
        <div class="caps">Vídeos do projeto</div>
        {#if clipes.length > mostra.length}<Botao tipo="sutil" tam="p" onclick={() => (app.tela = 'projeto')}>Ver todos ({clipes.length})</Botao>{/if}
      </div>
      <div class="grade" style:--cols={cols}>
        {#each mostra as c, i (c.id)}<ClipeCard clipe={c} indice={i} onabrir={abrir} />{/each}
        {#if sobra}
          <div class="soltar" style:grid-column="span {sobra}">
            <Icone nome="mais" tam={22} traco={1.5} /><b>Arraste mais vídeos para cá</b>
            {#if sobra > 1}<span class="muted">{manual ? 'Entram no projeto e esperam você.' : 'Entram no projeto e começam na hora.'}</span>{/if}
          </div>
        {/if}
      </div>
    {:else}
      <div class="soltar vazio">
        <Icone nome="filme" tam={30} traco={1.4} /><b>Arraste vídeos para cá</b>
        <span class="muted">{manual ? 'Entram no projeto e esperam você ajustar e exportar.' : 'Entram no projeto e já começam a estabilizar.'}</span>
      </div>
    {/if}
  </section>

  {#if recentes.length > 1 || (recentes.length && !proj)}
    <section class="lista-proj">
      <div class="cab-rec">
        <div class="caps">{todos ? 'Todos os projetos' : 'Projetos recentes'}</div>
        {#if ordenados.length > 8}<Botao tipo="sutil" tam="p" onclick={() => (todos = !todos)}>{todos ? 'Só os recentes' : `Ver todos (${ordenados.length})`}</Botao>{/if}
      </div>
      <div class="recentes">
        {#each recentes as r, i (r.id)}
          <div class="rec-caixa" style:--i={i}>
            <button class="rec" use:luz class:ativo={r.id === app.ativo}
              onclick={() => { post('projetos/ativar', { id: r.id }); app.tela = 'projeto' }}>
              <span class="ri"><Icone nome="pasta" tam={17} /></span>
              <span class="rt"><span class="n">{r.nome}</span><span class="dim num">{clipesDe(r.id).length} vídeos{r.id === app.ativo ? ' · atual' : ''}</span></span>
            </button>
            <button class="rec-x" title="Excluir projeto" aria-label="Excluir {r.nome}" onclick={() => (app.excluir = { tipo: 'projeto', id: r.id, nome: r.nome })}><Icone nome="lixo" tam={14} /></button>
          </div>
        {/each}
      </div>
    </section>
  {/if}
</div>
<style>
  /* a tela ocupa a janela toda, de qualquer tamanho: o painel cresce com o que sobra de altura */
  .tela { padding: 28px 36px 24px; display: flex; flex-direction: column; gap: 16px; max-width: 2400px; min-height: 100%; margin: 0 auto; }
  section { padding: 18px 20px; }
  .soltar { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; padding: 22px 18px; text-align: center;
    border-radius: var(--r3); border: 1.5px dashed var(--linha2); color: var(--dim); font-size: 12.5px; }
  .soltar b { color: var(--texto); font-size: 14px; }

  .videos { padding: 6px 0 0; display: flex; flex-direction: column; }
  .grade { display: grid; grid-template-columns: repeat(var(--cols), minmax(0, 1fr)); gap: 14px; }
  .soltar.vazio { min-height: 190px; }

  .lista-proj { padding: 6px 0 0; }
  .recentes { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 10px; }
  .cab-rec { display: flex; align-items: center; justify-content: space-between; min-height: 28px; margin-bottom: 8px; }
  .rec-caixa { position: relative; display: grid; animation: entra 360ms var(--suave) backwards; animation-delay: calc(var(--i) * 40ms); }
  .rec { display: flex; align-items: center; gap: 11px; padding: 12px 44px 12px 12px; border-radius: var(--r3); min-width: 0;
    background: var(--surf); border: 1px solid var(--linha); color: var(--muted); text-align: left; box-shadow: var(--relevo);
    transition: transform var(--medio) var(--suave), border-color var(--rapido), background var(--rapido); }
  .rec:hover { transform: translateY(-2px); background: var(--surf2); }
  .ri { width: 34px; height: 34px; flex: none; border-radius: 9px; display: grid; place-items: center; background: var(--bg2); border: 1px solid var(--linha); }
  .rt { display: flex; flex-direction: column; min-width: 0; font-size: 12px; }
  .rec.ativo { border-color: rgba(139, 92, 246, .5); }
  .rec.ativo .ri { color: var(--violeta); border-color: rgba(139, 92, 246, .4); background: rgba(139, 92, 246, .1); }
  .n { color: var(--texto); font-weight: 650; font-size: 13.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .rec-x { position: absolute; z-index: 3; right: 9px; top: 50%; margin-top: -14px; width: 28px; height: 28px; border: none; border-radius: 8px; background: transparent; color: var(--dim);
    display: grid; place-items: center; opacity: 0; transition: opacity var(--rapido), background var(--rapido), color var(--rapido); }
  .rec-caixa:hover .rec-x, .rec-x:focus-visible { opacity: 1; }
  .rec-x:hover { background: rgba(248, 113, 113, .16); color: var(--erro); }
  @keyframes entra { from { opacity: 0; transform: translateY(8px); } }
</style>
