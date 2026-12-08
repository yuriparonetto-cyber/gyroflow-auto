<script>
  // Cartão plugado: mostra o que tem de novo e começa sozinho depois de alguns segundos (dá para cancelar)
  import { app } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import Botao from './Botao.svelte'
  import Icone from './Icone.svelte'
  let { cartao } = $props()
  const manual = $derived(app.prefs.modo === 'manual')
  const auto = $derived(!manual && app.prefs.auto_iniciar && cartao.novos > 0)
  const total = $derived(app.prefs.segundos_auto || 6)
  let resta = $state(0)
  $effect(() => {
    if (!auto) return
    const fim = Date.now() + total * 1000
    resta = total
    const t = setInterval(() => { resta = Math.max(0, (fim - Date.now()) / 1000) }, 100)
    return () => clearInterval(t)
  })
  const destino = $derived(app.projetos.find((p) => p.id === app.ativo))
</script>
<div class="cartao" class:vazio={!cartao.novos}>
  <div class="ic"><Icone nome="cartao" tam={26} /></div>
  <div class="info">
    <div class="titulo">{cartao.camera} · {cartao.nome}</div>
    {#if cartao.novos}
      <div class="muted">
        <b class="grad-texto">{cartao.novos} vídeo{cartao.novos > 1 ? 's' : ''} novo{cartao.novos > 1 ? 's' : ''}</b>
        ({cartao.gb} GB) → {destino ? destino.nome : 'projeto novo de hoje'}{#if !app.prefs.guardar_brutos} · direto do cartão, sem copiar os originais{/if}
      </div>
    {:else}
      <div class="muted">Nada novo: os {cartao.total} vídeos deste cartão já estão no app.</div>
    {/if}
  </div>
  {#if cartao.novos}
    <div class="acoes">
      <Botao tipo="sutil" onclick={() => post('cartoes/ignorar', { id: cartao.id })}>Agora não</Botao>
      <Botao tipo="primario" icone={manual ? 'mais' : 'play'} onclick={() => post('cartoes/importar', { id: cartao.id })}>
        {manual ? 'Trazer para o projeto' : auto ? `Começar (${Math.ceil(resta)})` : 'Começar'}
      </Botao>
    </div>
    {#if auto}<div class="contagem" style:width="{(resta / total) * 100}%"></div>{/if}
  {:else}
    <div class="acoes">
      <Botao tipo="sutil" onclick={() => post('cartoes/ignorar', { id: cartao.id })}>Fechar</Botao>
      <Botao tipo="fantasma" icone="refazer" onclick={() => post('cartoes/refazer', { id: cartao.id })}
        titulo="Estabiliza de novo os vídeos deste cartão com os ajustes atuais">Refazer mesmo assim</Botao>
    </div>
  {/if}
</div>
<style>
  .cartao { position: relative; overflow: hidden; display: flex; align-items: center; gap: 16px; padding: 16px 18px;
    border-radius: var(--r4); background: linear-gradient(120deg, rgba(139, 92, 246, .16), rgba(34, 211, 238, .08) 60%, var(--surf));
    border: 1px solid rgba(139, 92, 246, .35); box-shadow: var(--sombra-viva); animation: entra 420ms var(--mola); }
  .vazio { background: var(--surf); border-color: var(--linha); box-shadow: none; }
  .ic { width: 48px; height: 48px; border-radius: 14px; display: grid; place-items: center; color: #fff; background: var(--grad); flex: none; }
  .vazio .ic { background: var(--surf3); color: var(--muted); }
  .info { flex: 1; min-width: 0; }
  .titulo { font-weight: 700; font-size: 15px; }
  .acoes { display: flex; gap: 8px; }
  .contagem { position: absolute; left: 0; bottom: 0; height: 3px; background: var(--grad); transition: width 100ms linear; }
  @keyframes entra { from { opacity: 0; transform: translateY(-10px) scale(.98); } }
</style>
