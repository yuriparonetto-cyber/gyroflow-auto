<script>
  // Modo automático: o que acontece com o cartão no fim (copiar os estabilizados para a raiz dele, ejetar sozinho).
  // Copiando para o projeto o cartão sai logo depois da cópia: levar os prontos só existe no Direto do cartão
  import { app, toast } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import Toggle from './Toggle.svelte'
  const ejeta = $derived(app.prefs.ejetar_auto !== false)
  const direto = $derived(!app.prefs.guardar_brutos)
  const entrega = $derived(direto && !!app.prefs.entregar_no_cartao)
  const mudar = (p, msg) => post('prefs', { prefs: p }).then(() => toast(msg, 'ok', null, 3))
  const ejetar = (v) => mudar({ ejetar_auto: v }, v ? 'O cartão vai ser ejetado sozinho no fim.' : 'O cartão fica conectado até você ejetar.')
  const entregar = (v) => mudar({ entregar_no_cartao: v }, v ? 'Os estabilizados vão para a raiz do cartão no fim.' : 'Os estabilizados ficam só no computador.')
</script>
{#if direto}<span class="ch" title="Copia os estabilizados para a raiz do cartão quando todos ficarem prontos"><span>Levar prontos ao cartão</span>
  <Toggle ligado={entrega} onchange={entregar} titulo="Copiar os estabilizados para a raiz do cartão" /></span>{/if}
<span class="ch" title={entrega ? 'Ejeta depois de copiar os estabilizados' : !direto ? 'Ejeta assim que a cópia terminar' : 'Ejeta depois de estabilizar todos os vídeos'}><span>Ejetar sozinho</span>
  <Toggle ligado={ejeta} onchange={ejetar} titulo="Ejetar o cartão sozinho" /></span>
<style>
  .ch { display: inline-flex; align-items: center; gap: 10px; font-size: 13px; font-weight: 600; color: var(--muted); white-space: nowrap; }
</style>
