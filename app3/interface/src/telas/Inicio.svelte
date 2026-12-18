<script>
  import { app, clipesAtuais, clipesDe, projetoAtivo, ESTADOS, tempo, encurtar } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import { luz } from '../lib/efeitos.js'
  import CartaoModo from '../comp/CartaoModo.svelte'
  import CartaoAviso from '../comp/CartaoAviso.svelte'
  import CartaoEjetar from '../comp/CartaoEjetar.svelte'
  import FluxoAuto from '../comp/FluxoAuto.svelte'
  import Progresso from '../comp/Progresso.svelte'
  import Botao from '../comp/Botao.svelte'
  import Icone from '../comp/Icone.svelte'
  import { fade } from 'svelte/transition'
  const atuais = $derived(clipesAtuais())
  const proj = $derived(projetoAtivo())
  const clipes = $derived(proj ? clipesDe(proj.id) : [])
  const conta = $derived({
    prontos: clipes.filter((c) => c.estado === 'pronto').length,
    fila: clipes.filter((c) => ['na_fila', 'copiando', 'juntando', 'analisando', 'estabilizando', 'aplicando_cor'].includes(c.estado)).length,
    novos: clipes.filter((c) => ['novo', 'desatualizado', 'erro', 'cancelado'].includes(c.estado)).length,
  })
  let todos = $state(false)
  const ordenados = $derived([...app.projetos].sort((a, b) => (b.criado || 0) - (a.criado || 0)))
  const recentes = $derived(todos ? ordenados : ordenados.slice(0, 8))
  const manual = $derived(app.prefs.modo === 'manual')
  const entrega = $derived(!manual && !!app.prefs.entregar_no_cartao)
  const ejeta = $derived(!manual && app.prefs.ejetar_auto !== false)
  // modo automático: o fluxo animado mostra em que pé está (esperando, cartão plugado, trabalhando, acabou)
  let acabou = $state(false), tAcabou = 0, tinha = false
  $effect(() => {
    const agora = atuais.length > 0
    if (tinha && !agora) { acabou = true; clearTimeout(tAcabou); tAcabou = setTimeout(() => (acabou = false), 12000) }
    if (agora) acabou = false
    tinha = agora
  })
  const fase = $derived(atuais.length ? 'trabalhando' : app.entrega ? 'pronto' : app.cartoes.length ? 'cartao' : acabou ? 'pronto' : 'espera')
  const hora = new Date().getHours()
  const saudacao = hora < 12 ? 'Bom dia' : hora < 18 ? 'Boa tarde' : 'Boa noite'
</script>
<div class="tela">
  <header>
    <div class="caps">{saudacao}</div>
    <h1>{manual ? 'Pronto para estabilizar' : fase === 'trabalhando' ? 'Estabilizando sozinho' : app.entrega ? 'Copiando para o cartão' : fase === 'cartao' ? 'Cartão conectado' : 'Esperando o cartão'}</h1>
    <p class="muted">Plugue o cartão da GoPro ou da DJI O4 Pro, ou arraste vídeos para cá.</p>
  </header>

  <!-- Cartão: a escolha de como os vídeos entram fica no topo; o cartão plugado aparece logo abaixo -->
  <section class="painel-ui cartao-topo" class:plugado={app.cartoes.length > 0}>
    <div class="ct">
      <div class="ic"><Icone nome="cartao" tam={24} /></div>
      <div class="txt">
        <div class="caps">Vídeos do cartão</div>
        <b>{app.prefs.guardar_brutos ? 'Copiar para o projeto' : 'Direto do cartão'}</b>
        <div class="muted">{app.prefs.guardar_brutos
          ? `Os originais vão para a pasta BRUTOS do projeto.${entrega ? ' Deixe o cartão conectado até o fim.' : ejeta ? '' : ' Pode tirar o cartão quando a cópia terminar.'}`
          : 'O app lê no próprio cartão e salva só o estabilizado. Deixe o cartão conectado até o fim.'}</div>
      </div>
      <CartaoModo tam="g" />
    </div>
    {#if !manual}
      <CartaoEjetar />
      <FluxoAuto {fase} entrega={atuais.length ? null : app.entrega} pct={atuais[0]?.progresso?.pct ?? null} nome={atuais[0]?.nome || ''}
        motor={atuais[0]?.ajustes?.estab?.motor === 'hsp' ? 'HyperSmooth Pro' : 'Gyroflow'} />
    {/if}
    {#each app.cartoes as c (c.id)}<CartaoAviso cartao={c} dentro />{:else}{#if manual}
      <div class="espera"><i></i>Nenhum cartão conectado. {manual ? 'No modo manual os vídeos entram no projeto e esperam você.' : 'No modo automático ele começa sozinho depois da contagem.'}</div>{/if}
    {/each}
  </section>

  <div class="duas">
    <section class="painel-ui agora" class:vivo={atuais.length > 0}>
      {#if atuais.length}
        <div class="caps">{atuais.length > 1 ? 'Agora · exportação rápida' : 'Agora'}</div>
        {#each atuais as atual, i (atual.id)}
          {@const p = atual.progresso}
          <div class="linha" class:outro={i > 0}>
            <div class="tit">
              <h2>{atual.nome}</h2>
              <span class="sub"><span class="brilha">{ESTADOS[atual.estado]?.txt}</span>
                <span class="muted"> · {atual.ajustes?.estab?.motor === 'hsp' ? 'HyperSmooth Pro' : atual.ajustes?.estab?.proporcao}{atual.ajustes?.cor?.ativa ? ' · com cor' : ''}</span></span>
            </div>
            <div class="pct num grad-texto">{p?.pct != null ? Math.round(p.pct) + '%' : ''}</div>
          </div>
          <Progresso pct={p?.pct ?? null} alto={8} />
          <div class="rodape muted num">
            <span>{p?.eta ? `Falta ${tempo(p.eta)}` : 'Calculando o tempo…'}</span>
            {#if i === atuais.length - 1}<span>{app.fila.ordem.length ? `Depois: ${app.fila.ordem.length} na fila` : 'Último da fila'}</span>{/if}
          </div>
        {/each}
      {:else}
        <div class="caps">Agora</div>
        <div class="ocioso" in:fade>
          <div class="anel"><Icone nome={app.fila.pausada ? 'pausa' : 'ok'} tam={22} /></div>
          <div>
            <b>{app.fila.pausada ? 'Fila pausada' : 'Tudo em dia'}</b>
            <div class="muted">{app.fila.pausada ? 'Nada roda até você continuar.' : 'Nenhum vídeo estabilizando agora.'}</div>
          </div>
          {#if app.fila.pausada}<Botao tipo="primario" icone="play" onclick={() => post('fila/pausar', { sim: false })}>Continuar</Botao>{/if}
        </div>
      {/if}
    </section>

    <section class="painel-ui proj">
      <div class="caps">Projeto atual</div>
      {#if proj}
        <h2 title={proj.nome}>{proj.nome}</h2>
        <button class="caminho dim" title={proj.exportar || proj.pasta} onclick={() => post('mostrar', { caminho: proj.exportar || proj.pasta })}>
          <Icone nome="pasta" tam={13} /> <span>{encurtar(proj.exportar || proj.pasta)}</span>
        </button>
        <div class="numeros">
          <div><b class="num" style:color="var(--ok)">{conta.prontos}</b><span class="muted">prontos</span></div>
          <div><b class="num" style:color="var(--violeta)">{conta.fila}</b><span class="muted">trabalhando</span></div>
          <div><b class="num" style:color={conta.novos ? 'var(--aviso)' : 'var(--texto)'}>{conta.novos}</b><span class="muted">aguardando</span></div>
        </div>
        <div class="acoes">
          <Botao tipo="fantasma" icone="abrir" onclick={() => post('mostrar', { caminho: proj.exportar || proj.pasta })}>Abrir pasta</Botao>
          <Botao tipo="primario" icone="seta" onclick={() => (app.tela = 'projeto')}>Ver vídeos</Botao>
        </div>
      {:else}
        <h2>Nenhum projeto ainda</h2>
        <p class="muted">Plugue um cartão: o app cria um projeto com a data de hoje. Ou crie um com o nome que quiser.</p>
        <div class="acoes"><Botao tipo="primario" icone="mais" onclick={() => (app.tela = 'projeto')}>Criar projeto</Botao></div>
      {/if}
    </section>
  </div>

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
  .tela { padding: 30px 36px 40px; display: flex; flex-direction: column; gap: 16px; max-width: 1180px; }
  header { margin-bottom: 4px; }
  h1 { font-size: 30px; letter-spacing: -.025em; margin: 6px 0 4px; }
  h2 { font-size: 19px; margin: 6px 0 2px; letter-spacing: -.015em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  p { margin: 0; }
  section { padding: 18px 20px; }

  /* o bloco do cartão */
  .cartao-topo { display: flex; flex-direction: column; gap: 14px; border-color: var(--linha2);
    background: linear-gradient(135deg, rgba(34, 211, 238, .07), var(--surf) 42%); }
  .ct { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; }
  .ct .ic { width: 50px; height: 50px; border-radius: 14px; display: grid; place-items: center; flex: none; color: var(--ciano);
    background: rgba(34, 211, 238, .1); border: 1px solid rgba(34, 211, 238, .3); box-shadow: 0 0 26px -8px rgba(34, 211, 238, .55); }
  .ct .txt { flex: 1; min-width: 260px; }
  .ct .txt b { display: block; font-size: 17px; letter-spacing: -.01em; margin: 3px 0 2px; }
  .ct .muted { font-size: 12.5px; max-width: 520px; }
  .espera { display: flex; align-items: center; gap: 10px; padding: 11px 14px; border-radius: var(--r2); background: var(--bg2); border: 1px dashed var(--linha2);
    color: var(--muted); font-size: 12.5px; }
  .espera i { width: 7px; height: 7px; border-radius: 50%; flex: none; background: var(--dim); animation: pisca 2.2s ease-in-out infinite; }
  @keyframes pisca { 50% { opacity: .3; } }

  .duas { display: grid; grid-template-columns: minmax(0, 1.6fr) minmax(280px, 1fr); gap: 16px; align-items: stretch; }
  @media (max-width: 1080px) { .duas { grid-template-columns: 1fr; } }
  .agora.vivo { background: linear-gradient(140deg, rgba(139, 92, 246, .13), var(--surf) 55%); border-color: rgba(139, 92, 246, .32); }
  .agora .linha { display: flex; align-items: flex-end; justify-content: space-between; margin: 6px 0 12px; gap: 20px; }
  .agora .linha.outro { margin-top: 20px; padding-top: 16px; border-top: 1px solid var(--linha); }
  .tit { min-width: 0; }
  .sub { font-size: 13px; }
  .pct { font-size: 40px; font-weight: 800; letter-spacing: -.035em; line-height: 1; }
  .rodape { display: flex; justify-content: space-between; margin-top: 9px; font-size: 12.5px; }
  .ocioso { display: flex; align-items: center; gap: 14px; margin-top: 14px; }
  .ocioso > div:nth-child(2) { flex: 1; }
  .anel { width: 44px; height: 44px; border-radius: 12px; display: grid; place-items: center; color: var(--ok);
    background: rgba(52, 211, 153, .1); border: 1px solid rgba(52, 211, 153, .3); }

  .proj { display: flex; flex-direction: column; min-width: 0; }
  .caminho { display: flex; align-items: center; gap: 6px; background: none; border: none; padding: 0; font-size: 12.5px; text-align: left; min-width: 0;
    transition: color var(--rapido); }
  .caminho span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .caminho:hover { color: var(--ciano); }
  .numeros { display: grid; grid-template-columns: repeat(3, 1fr); margin: 16px 0; border-radius: var(--r2); background: var(--bg2); border: 1px solid var(--linha); }
  .numeros div { padding: 12px 14px; display: flex; flex-direction: column; gap: 1px; border-left: 1px solid var(--linha); min-width: 0; }
  .numeros div:first-child { border-left: none; }
  .numeros b { font-size: 24px; letter-spacing: -.02em; line-height: 1.15; }
  .numeros span { font-size: 11.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .acoes { display: flex; gap: 8px; margin-top: auto; justify-content: flex-end; flex-wrap: wrap; }
  .proj p { margin: 6px 0 16px; font-size: 13px; }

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
