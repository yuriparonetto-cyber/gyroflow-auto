<script>
  // Cartão plugado: mostra o que tem de novo e começa sozinho depois de alguns segundos (dá para cancelar)
  import { app, ejetar } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import Botao from './Botao.svelte'
  import Icone from './Icone.svelte'
  // noPainel: o painel grande do cartão já traz o botão principal (começar ou ejetar)
  let { cartao, dentro = false, noPainel = false } = $props()
  const manual = $derived(app.prefs.modo === 'manual')
  const auto = $derived(!!cartao.comeca && cartao.novos > 0)
  const total = $derived(cartao.segundos || 10)
  let resta = $state(0)
  $effect(() => {
    if (!auto) return
    const fim = cartao.comeca * 1000      // a hora certa vem do núcleo, igual à contagem grande
    resta = Math.max(0, (fim - Date.now()) / 1000)
    const t = setInterval(() => { resta = Math.max(0, (fim - Date.now()) / 1000) }, 100)
    return () => clearInterval(t)
  })
  const destino = $derived(app.projetos.find((p) => p.id === app.ativo))
  // registro do cartão: o que já saiu estabilizado, mesmo que o vídeo ou o projeto tenha sido excluído do app
  const SIT = { novo: ['Novo', 'var(--ciano)'], feito: ['Já estabilizado', 'var(--ok)'],
    no_app: ['No app, falta estabilizar', 'var(--aviso)'], excluido: ['Já entrou, sem registro de estabilizado', 'var(--aviso)'] }
  let aberta = $state(false)
  let recente = $state(null)
  const lista = $derived(recente || cartao.arquivos || [])
  const feitos = $derived(lista.filter((a) => a.situacao === 'feito').length)
  const faltam = $derived(lista.filter((a) => a.situacao === 'no_app' || a.situacao === 'excluido').length)
  const atualizar = () => post('cartoes/situacao', { id: cartao.id }).then((r) => (recente = r.arquivos)).catch(() => {})
  $effect(() => { app.tela; atualizar() })
  const data = (q) => (q ? new Date(q * 1000).toLocaleDateString('pt-BR') : '')
</script>
{#snippet registro()}
  {#if lista.length}
    <div class="reg">
      {#if feitos && !(noPainel && cartao.completo)}<span style:color="var(--ok)">{feitos} já estabilizado{feitos > 1 ? 's' : ''}</span>{/if}
      {#if faltam}<span style:color="var(--aviso)">{faltam} ainda não estabilizado{faltam > 1 ? 's' : ''}</span>{/if}
      <button class="ver" onclick={() => { aberta = !aberta; if (aberta) atualizar() }}>{aberta ? 'Fechar lista' : 'Ver lista'}</button>
    </div>
  {/if}
{/snippet}
{#snippet linhas()}
  <div class="lista">
    {#each lista as a, i (i)}
      <div class="arq"><b>{a.nome}</b><span style:color={SIT[a.situacao][1]}>{SIT[a.situacao][0]}</span>
        <span class="dim">{[a.projeto, data(a.quando)].filter(Boolean).join(' · ')}</span></div>
    {/each}
  </div>
{/snippet}
{#if noPainel}
  {#if aberta}{@render linhas()}{/if}
  {@render registro()}
  {#if cartao.novos}<Botao tipo="fantasma" icone="ejetar" onclick={() => ejetar(cartao.id)}>Ejetar</Botao>
  {:else}<Botao tipo="fantasma" icone="refazer" onclick={() => post('cartoes/refazer', { id: cartao.id })}
    titulo="Estabiliza de novo os vídeos deste cartão com os ajustes atuais">Refazer mesmo assim</Botao>{/if}
{:else}
<div class="cartao" class:vazio={!cartao.novos} class:dentro>
  <div class="ic"><Icone nome="cartao" tam={26} /></div>
  <div class="info">
    <div class="titulo">{cartao.camera} · {cartao.nome}</div>
    {#if cartao.novos}
      <div class="muted">
        <b class="grad-texto">{cartao.novos} vídeo{cartao.novos > 1 ? 's' : ''} novo{cartao.novos > 1 ? 's' : ''}</b>
        ({cartao.gb} GB) → {destino ? destino.nome : 'projeto novo de hoje'}{#if !app.prefs.guardar_brutos} · direto do cartão, sem copiar os originais{/if}
      </div>
    {:else}
      <div class="muted">Nenhum vídeo novo entre os {cartao.total} deste cartão.</div>
    {/if}
    {@render registro()}
  </div>
  {#if cartao.novos}
    <div class="acoes">
      <Botao tipo="sutil" onclick={() => post('cartoes/ignorar', { id: cartao.id })}>Agora não</Botao>
      <Botao tipo="primario" icone={manual ? 'mais' : 'play'} onclick={() => post('cartoes/importar', { id: cartao.id })}>
        {manual ? 'Trazer para o projeto' : auto ? `Começar (${Math.ceil(resta)})` : 'Começar'}
      </Botao>
    </div>
    {#if auto}<div class="contagem" style:width="{Math.min(1, resta / total) * 100}%"></div>{/if}
  {:else}
    <div class="acoes">
      <Botao tipo="sutil" onclick={() => post('cartoes/ignorar', { id: cartao.id })}>Fechar</Botao>
      <Botao tipo="fantasma" icone="ejetar" onclick={() => ejetar(cartao.id)}>Ejetar</Botao>
      <Botao tipo="fantasma" icone="refazer" onclick={() => post('cartoes/refazer', { id: cartao.id })}
        titulo="Estabiliza de novo os vídeos deste cartão com os ajustes atuais">Refazer mesmo assim</Botao>
    </div>
  {/if}
  {#if aberta}{@render linhas()}{/if}
</div>
{/if}
<style>
  .cartao { position: relative; overflow: hidden; display: flex; flex-wrap: wrap; align-items: center; gap: 16px; padding: 16px 18px;
    border-radius: var(--r4); background: linear-gradient(120deg, rgba(139, 92, 246, .16), rgba(34, 211, 238, .08) 60%, var(--surf));
    border: 1px solid rgba(139, 92, 246, .35); box-shadow: var(--sombra-viva); animation: entra 420ms var(--mola); }
  .vazio { background: var(--surf); border-color: var(--linha); box-shadow: none; }
  .dentro { border-radius: var(--r3); padding: 14px 16px; background: linear-gradient(120deg, rgba(139, 92, 246, .14), rgba(34, 211, 238, .06) 60%, var(--bg2)); box-shadow: none; }
  .dentro.vazio { background: var(--bg2); }
  .ic { width: 44px; height: 44px; border-radius: 12px; display: grid; place-items: center; color: #fff; background: var(--grad); flex: none; }
  .vazio .ic { background: var(--surf3); color: var(--muted); }
  .info { flex: 1; min-width: 220px; }
  .reg { display: flex; flex-wrap: wrap; gap: 4px 14px; margin: 4px 6px 0 0; font-size: 12.5px; font-weight: 600; }
  .ver { background: none; border: none; padding: 0; color: var(--muted); font-weight: 650; text-decoration: underline; }
  .lista { flex-basis: 100%; max-height: 240px; overflow: auto; border-top: 1px solid var(--linha); padding-top: 8px; }
  .arq { display: grid; grid-template-columns: 1fr 1.3fr 1.5fr; gap: 12px; padding: 5px 2px; font-size: 12.5px; }
  .titulo { font-weight: 700; font-size: 15px; }
  .acoes { display: flex; gap: 8px; }
  .contagem { position: absolute; left: 0; bottom: 0; height: 3px; background: var(--grad); transition: width 100ms linear; }
  @keyframes entra { from { opacity: 0; transform: translateY(-10px) scale(.98); } }
</style>
