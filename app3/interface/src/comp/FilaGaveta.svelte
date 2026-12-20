<script>
  // Fila sempre à mão: barra embaixo com o que está rodando; abre para ver/cancelar/pausar.
  // Na tela Início ela não aparece: o painel de lá já mostra o andamento e tem os mesmos botões.
  import { app, clipesAtuais, entregando, ESTADOS, faltaTempo, toast } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import { slide, fade } from 'svelte/transition'
  import Progresso from './Progresso.svelte'
  import Botao from './Botao.svelte'
  import Icone from './Icone.svelte'
  import Helice from './Helice.svelte'
  let aberta = $state(false)
  const atuais = $derived(clipesAtuais())
  const espera = $derived(app.fila.ordem.map((id) => app.clipes[id]).filter(Boolean))
  const temFila = $derived(atuais.length > 0 || espera.length > 0)
  // do cartão até o cartão: a barra fica do começo da cópia dos originais ao fim da cópia dos estabilizados
  const chegando = $derived(Object.values(app.clipes).filter((c) => c.estado === 'copiando').slice(0, 1))
  const copias = $derived(entregando())
  const depois = $derived(app.entregas.find((e) => e.fase === 'depois'))
  const temAlgo = $derived(temFila || chegando.length > 0 || app.entregas.length > 0)
  const rapida = $derived(app.prefs.velocidade === 'rapida')
  const trocarVelocidade = () => post('prefs', { prefs: { velocidade: rapida ? 'padrao' : 'rapida' } }).then(() => toast(rapida
    ? 'Exportação padrão: um vídeo por vez.'
    : 'Exportação rápida: dois vídeos ao mesmo tempo.', 'ok', null, 3))
</script>
{#if temAlgo && app.tela !== 'inicio'}
  <div class="gaveta" transition:slide={{ duration: 280 }}>
    {#if aberta && temFila}
      <div class="lista" transition:slide={{ duration: 240 }}>
        {#each espera as c, i (c.id)}
          <div class="item" in:fade={{ duration: 160 }}>
            <span class="pos num">{i + 1}</span>
            <span class="nome">{c.nome}</span>
            <span class="muted">{c.ajustes?.estab?.proporcao}{c.ajustes?.cor?.ativa ? ' · com cor' : ''}</span>
            <Botao tipo="sutil" tam="p" icone="x" onclick={() => post('clipes/cancelar', { id: c.id })}>Tirar</Botao>
          </div>
        {/each}
        {#if !espera.length}<div class="muted vazio">Nada esperando depois deste.</div>{/if}
      </div>
    {/if}
    <div class="barra">
      {#if temFila}
        <button class="abre" onclick={() => (aberta = !aberta)} title="Ver a fila">
          <Icone nome="fila" /><b class="num">{espera.length + atuais.length}</b>
        </button>
      {:else}<span class="abre so"><Icone nome="cartao" /></span>{/if}
      <div class="agora" class:varios={atuais.length + chegando.length + copias.length > 1}>
        {#each [...atuais, ...chegando] as a (a.id)}
          {@const p = a.progresso}
          <div class="um">
            <div class="t">
              <b>{a.nome}</b>
              <span class="brilha">{ESTADOS[a.estado]?.txt}</span><span class="muted num">{[p?.pct != null ? `${Math.round(p.pct)}%` : '', faltaTempo(p?.eta)].filter(Boolean).join(' · ')}</span>
            </div>
            <Progresso pct={p?.pct ?? null} alto={5} />
          </div>
        {/each}
        {#each copias as e (e.id)}
          <div class="um">
            <div class="t">
              <b>{e.fase === 'ejetando' ? 'Ejetando o cartão' : 'Copiando para o cartão'} {e.nome}</b>
              {#if e.fase === 'copiando'}<span class="muted num">{[`${e.n} de ${e.total}`, `${Math.round(e.pct)}%`, faltaTempo(e.falta)].filter(Boolean).join(' · ')}</span>
              {:else}<span class="muted">Espere o aviso para tirar.</span>{/if}
            </div>
            <Progresso pct={e.fase === 'ejetando' ? null : e.pct} alto={5} />
          </div>
        {/each}
        {#if !atuais.length && !chegando.length && !copias.length}
          <div class="t prep">{#if !app.fila.pausada}<Helice tam={16} />{/if}<span class="muted">{temFila ? (app.fila.pausada ? 'Fila pausada' : 'Preparando…') : `Preparando a cópia para o cartão ${depois?.nome || ''}…`}</span></div>
        {/if}
      </div>
      {#if depois && (temFila || chegando.length)}
        <span class="depois" title="Quando todos ficarem prontos, copio os estabilizados para a raiz do cartão {depois.nome}. Deixe o cartão conectado.">
          <Icone nome="cartao" tam={14} /><span>Depois: copiar para o cartão</span></span>
      {/if}
      {#if temFila}
      <button class="vel" class:on={rapida} onclick={trocarVelocidade}
        title={rapida ? 'Exportação rápida ligada: dois vídeos ao mesmo tempo. Clique para voltar à padrão.' : 'Exportação padrão: um vídeo por vez. Clique para a rápida (dois ao mesmo tempo).'}>
        {rapida ? 'Rápida' : 'Padrão'}
      </button>
      <Botao tipo="fantasma" tam="p" icone={app.fila.pausada ? 'play' : 'pausa'} onclick={() => post('fila/pausar', { sim: !app.fila.pausada })}>
        {app.fila.pausada ? 'Continuar' : 'Pausar'}
      </Botao>
      <Botao tipo="perigo" tam="p" icone="x" onclick={() => post('clipes/cancelar', {})}>Cancelar tudo</Botao>
      {/if}
    </div>
  </div>
{/if}
<style>
  .gaveta { border-top: 1px solid var(--linha); box-shadow: 0 -12px 30px -18px #000; background: rgba(13, 16, 21, .94); backdrop-filter: blur(16px); }
  .barra { display: flex; align-items: center; gap: 14px; padding: 12px 20px; }
  .abre { display: flex; align-items: center; gap: 8px; height: 36px; padding: 0 12px; border-radius: 10px; border: 1px solid var(--linha);
    background: var(--surf2); color: var(--texto); }
  button.abre:hover { background: var(--surf3); }
  .abre.so { color: var(--ciano); }
  .depois { flex: none; display: flex; align-items: center; gap: 6px; height: 28px; padding: 0 10px; border-radius: 8px; font-size: 12px; font-weight: 600;
    color: var(--ciano); background: rgba(34, 211, 238, .1); white-space: nowrap; }
  @media (max-width: 1180px) { .depois span { display: none; } }
  .agora { flex: 1; min-width: 0; display: flex; gap: 18px; }
  .um { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
  .vel { height: 28px; padding: 0 11px; border-radius: 8px; border: 1px solid var(--linha); background: var(--surf2); color: var(--muted);
    font-weight: 650; font-size: 12px; white-space: nowrap; transition: all var(--medio); }
  .vel:hover { background: var(--surf3); color: var(--texto); }
  .vel.on { background: var(--grad); color: #fff; border-color: transparent; }
  .t { display: flex; gap: 10px; align-items: baseline; white-space: nowrap; overflow: hidden; }
  .t > :global(*) { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
  .t b { flex-shrink: 1; }
  .t .muted { flex-shrink: 30; }   /* apertou: encurta primeiro o andamento, depois o nome */
  @media (max-width: 1180px) { .varios .brilha { display: none; } }
  .t.prep { align-items: center; gap: 8px; }
  .lista { max-height: 260px; overflow: auto; padding: 8px 20px 0; }
  .item { display: flex; align-items: center; gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--linha); }
  .pos { width: 22px; color: var(--dim); }
  .nome { font-weight: 600; flex: 1; }
  .vazio { padding: 10px 0; }
</style>
