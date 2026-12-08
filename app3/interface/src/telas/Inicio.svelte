<script>
  import { app, clipesAtuais, clipesDe, projetoAtivo, ESTADOS, tempo, encurtar } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import CartaoAviso from '../comp/CartaoAviso.svelte'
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
  const recentes = $derived(todos ? ordenados : ordenados.slice(0, 6))
  const hora = new Date().getHours()
  const saudacao = hora < 12 ? 'Bom dia' : hora < 18 ? 'Boa tarde' : 'Boa noite'
</script>
<div class="tela">
  <header>
    <div>
      <div class="caps">{saudacao}</div>
      <h1>Pronto para estabilizar</h1>
      <p class="muted">Plugue o cartão da GoPro ou da DJI O4 Pro — o resto é automático. Ou arraste vídeos para cá.</p>
    </div>
  </header>

  {#each app.cartoes as c (c.id)}<CartaoAviso cartao={c} />{/each}

  <section class="agora" class:vivo={atuais.length > 0}>
    {#if atuais.length}
      <div class="caps">{atuais.length > 1 ? 'Agora · exportação rápida' : 'Agora'}</div>
      {#each atuais as atual, i (atual.id)}
        {@const p = atual.progresso}
        <div class="linha" class:outro={i > 0}>
          <div class="tit">
            <h2>{atual.nome}</h2>
            <span class="muted">{ESTADOS[atual.estado]?.txt} · {atual.ajustes?.estab?.motor === 'hsp' ? 'HyperSmooth Pro' : atual.ajustes?.estab?.proporcao}{atual.ajustes?.cor?.ativa ? ' · com cor' : ''}</span>
          </div>
          <div class="pct num grad-texto">{p?.pct != null ? Math.round(p.pct) + '%' : ''}</div>
        </div>
        <Progresso pct={p?.pct ?? null} alto={10} />
        <div class="rodape muted num">
          <span>{p?.eta ? `Falta ${tempo(p.eta)}` : 'Calculando o tempo…'}</span>
          {#if i === atuais.length - 1}<span>{app.fila.ordem.length ? `Depois: ${app.fila.ordem.length} na fila` : 'Último da fila'}</span>{/if}
        </div>
      {/each}
    {:else}
      <div class="ocioso" in:fade>
        <div class="anel"><Icone nome="ok" tam={22} /></div>
        <div>
          <b>{app.fila.pausada ? 'Fila pausada' : 'Tudo em dia'}</b>
          <div class="muted">{app.fila.pausada ? 'Nada roda até você continuar.' : 'Nenhum vídeo estabilizando agora.'}</div>
        </div>
        {#if app.fila.pausada}<Botao tipo="primario" icone="play" onclick={() => post('fila/pausar', { sim: false })}>Continuar</Botao>{/if}
      </div>
    {/if}
  </section>

  {#if proj}
    <section class="proj">
      <div class="cab">
        <div>
          <div class="caps">Projeto atual</div>
          <h2>{proj.nome}</h2>
          <span class="dim caminho" title={proj.exportar || proj.pasta}>{encurtar(proj.exportar || proj.pasta)}</span>
        </div>
        <div class="acoes">
          <Botao tipo="fantasma" icone="abrir" onclick={() => post('mostrar', { caminho: proj.exportar || proj.pasta })}>Abrir pasta</Botao>
          <Botao tipo="primario" icone="seta" onclick={() => (app.tela = 'projeto')}>Ver vídeos</Botao>
        </div>
      </div>
      <div class="numeros">
        <div><b class="num">{conta.prontos}</b><span class="muted">prontos</span></div>
        <div><b class="num">{conta.fila}</b><span class="muted">trabalhando</span></div>
        <div><b class="num">{conta.novos}</b><span class="muted">esperando você</span></div>
      </div>
    </section>
  {/if}

  {#if recentes.length > 1 || (recentes.length && !proj)}
    <section>
      <div class="cab-rec">
        <div class="caps">{todos ? 'Todos os projetos' : 'Projetos recentes'}</div>
        {#if ordenados.length > 6}<Botao tipo="sutil" tam="p" onclick={() => (todos = !todos)}>{todos ? 'Só os recentes' : `Ver todos (${ordenados.length})`}</Botao>{/if}
      </div>
      <div class="recentes">
        {#each recentes as r, i (r.id)}
          <div class="rec-caixa">
          <button class="rec" class:ativo={r.id === app.ativo} style:--i={i}
            onclick={() => { post('projetos/ativar', { id: r.id }); app.tela = 'projeto' }}>
            <Icone nome="pasta" tam={20} />
            <span class="n">{r.nome}</span>
            <span class="dim num">{clipesDe(r.id).length} vídeos</span>
          </button>
          <button class="rec-x" title="Excluir projeto" aria-label="Excluir {r.nome}" onclick={() => (app.excluir = { tipo: 'projeto', id: r.id, nome: r.nome })}><Icone nome="lixo" tam={14} /></button>
          </div>
        {/each}
      </div>
    </section>
  {/if}
</div>
<style>
  .tela { padding: 32px 36px 40px; display: flex; flex-direction: column; gap: 22px; max-width: 1100px; }
  h1 { font-size: 30px; letter-spacing: -.02em; margin: 6px 0 4px; }
  h2 { font-size: 19px; margin: 4px 0 2px; letter-spacing: -.01em; }
  p { margin: 0; }
  section { border-radius: var(--r4); background: var(--surf); border: 1px solid var(--linha); padding: 20px 22px; }
  .agora.vivo { background: linear-gradient(140deg, rgba(139, 92, 246, .12), var(--surf) 55%); border-color: rgba(139, 92, 246, .3); }
  .agora .linha { display: flex; align-items: flex-end; justify-content: space-between; margin: 6px 0 14px; gap: 20px; }
  .agora .linha.outro { margin-top: 22px; }
  .tit { min-width: 0; }
  .tit h2 { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .pct { font-size: 42px; font-weight: 800; letter-spacing: -.03em; line-height: 1; }
  .rodape { display: flex; justify-content: space-between; margin-top: 10px; font-size: 13px; }
  .ocioso { display: flex; align-items: center; gap: 14px; }
  .ocioso > div:nth-child(2) { flex: 1; }
  .anel { width: 44px; height: 44px; border-radius: 50%; display: grid; place-items: center; color: var(--ok);
    background: rgba(52, 211, 153, .1); border: 1px solid rgba(52, 211, 153, .3); }
  .caminho { display: block; max-width: 560px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 12.5px; }
  .cab > div:first-child { min-width: 0; }
  .cab { display: flex; justify-content: space-between; align-items: flex-start; gap: 20px; }
  .acoes { display: flex; gap: 8px; }
  .numeros { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 18px; }
  .numeros div { background: var(--bg2); border: 1px solid var(--linha); border-radius: var(--r3); padding: 14px 16px; display: flex; flex-direction: column; }
  .numeros b { font-size: 26px; }
  .recentes { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 10px; }
  .rec { display: flex; flex-direction: column; align-items: flex-start; gap: 6px; padding: 14px; border-radius: var(--r3);
    background: var(--bg2); border: 1px solid var(--linha); color: var(--muted); text-align: left;
    transition: transform var(--medio) var(--suave), border-color var(--medio); animation: entra 360ms var(--suave) backwards; animation-delay: calc(var(--i) * 40ms); }
  .cab-rec { display: flex; align-items: center; justify-content: space-between; min-height: 28px; margin-bottom: 10px; }
  .rec-caixa { position: relative; display: grid; }
  .rec-x { position: absolute; right: 8px; top: 8px; width: 28px; height: 28px; border: none; border-radius: 50%; background: transparent; color: var(--dim); display: grid; place-items: center; transition: all var(--medio); }
  .rec-x:hover { background: rgba(248, 113, 113, .16); color: var(--erro); }
  .rec:hover { transform: translateY(-2px); border-color: var(--linha2); color: var(--texto); }
  .rec.ativo { border-color: rgba(139, 92, 246, .5); color: var(--violeta); }
  .n { color: var(--texto); font-weight: 650; }
  @keyframes entra { from { opacity: 0; transform: translateY(8px); } }
</style>
