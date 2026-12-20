<script>
  // Faixa no alto da janela quando há versão nova: baixa, instala e reabre o app por aqui mesmo
  import { app, atualizar, trabalhando } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import { slide } from 'svelte/transition'
  import Botao from './Botao.svelte'
  import Helice from './Helice.svelte'
  import Icone from './Icone.svelte'
  let ultima = {}                 // a faixa ainda se fecha depois de a versão sair do estado
  const a = $derived(app.atualizacao ? (ultima = app.atualizacao) : ultima)
  const mandar = (rota) => post(`atualizacao/${rota}`).catch(() => {})
  const depois = () => (app.versaoDepois = a.v)
</script>
<div class="faixa {a.fase}" role="status" transition:slide={{ duration: 280 }}>
  {#if a.fase === 'instalando'}<Helice tam={16} />
  {:else if a.fase === 'erro'}<span class="al"><Icone nome="alerta" tam={15} /></span>
  {:else}<i class="ponto"></i>{/if}
  <span class="tx">
    {#if a.fase === 'baixando'}<b>Baixando a versão {a.v}</b> <span class="num">{a.pct ?? 0}%</span>
    {:else if a.fase === 'esperando'}<b>Versão {a.v} pronta.</b> <span class="muted">Instala sozinha quando o trabalho de agora terminar.</span>
    {:else if a.fase === 'instalando'}<b>Instalando a versão {a.v}.</b> <span class="muted">O app fecha e abre de novo sozinho.</span>
    {:else if a.fase === 'erro'}<b>Não deu para atualizar:</b> <span class="muted">{a.motivo}.</span>
    {:else}<b>Nova versão {a.v}</b> disponível.{#if trabalhando()}{' '}<span class="muted">Os vídeos de agora terminam antes.</span>{/if}{/if}
  </span>
  {#if a.fase === 'nova'}
    <Botao tipo="primario" tam="p" onclick={atualizar}>Atualizar agora</Botao>
    <Botao tipo="sutil" tam="p" onclick={depois}>Depois</Botao>
  {:else if a.fase === 'baixando' || a.fase === 'esperando'}
    <Botao tipo="sutil" tam="p" onclick={() => mandar('cancelar')}>Cancelar</Botao>
  {:else if a.fase === 'erro'}
    <Botao tipo="primario" tam="p" onclick={atualizar}>Tentar de novo</Botao>
    <Botao tipo="fantasma" tam="p" onclick={() => mandar('navegador')}>Baixar no navegador</Botao>
    <Botao tipo="sutil" tam="p" icone="x" titulo="Fechar" onclick={depois} />
  {/if}
  {#if a.fase === 'baixando'}<i class="vai" style:transform="scaleX({(a.pct ?? 0) / 100})"></i>{/if}
</div>
<style>
  .faixa { position: relative; display: flex; align-items: center; gap: 10px; height: 42px; padding: 0 14px 0 20px; overflow: hidden;
    font-size: 13px; background: linear-gradient(90deg, rgba(139, 92, 246, .24), rgba(34, 211, 238, .1)), var(--bg2);
    border-bottom: 1px solid rgba(139, 92, 246, .4); }
  .erro { background: linear-gradient(90deg, rgba(248, 113, 113, .18), rgba(248, 113, 113, .05)), var(--bg2); border-bottom-color: rgba(248, 113, 113, .4); }
  .tx { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--texto); }
  .tx b { font-weight: 700; }
  .ponto { flex: none; width: 8px; height: 8px; border-radius: 50%; background: var(--ciano); box-shadow: 0 0 9px var(--ciano); }
  .al { display: flex; color: var(--erro); }
  .vai { position: absolute; left: 0; right: 0; bottom: 0; height: 3px; background: var(--grad); transform-origin: left; transition: transform 300ms linear; }
</style>
