<script>
  // Modo automático: o que acontece com o cartão no fim (copiar os estabilizados para a raiz dele, ejetar sozinho)
  import { app, toast } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import Icone from './Icone.svelte'
  import Toggle from './Toggle.svelte'
  const ejeta = $derived(app.prefs.ejetar_auto !== false)
  const entrega = $derived(!!app.prefs.entregar_no_cartao)
  const mudar = (p, msg) => post('prefs', { prefs: p }).then(() => toast(msg, 'ok', null, 3))
  const ejetar = (v) => mudar({ ejetar_auto: v }, v ? 'O cartão vai ser ejetado sozinho no fim.' : 'O cartão fica conectado até você ejetar.')
  const entregar = (v) => mudar({ entregar_no_cartao: v }, v ? 'Os estabilizados vão para a raiz do cartão no fim.' : 'Os estabilizados ficam só no computador.')
</script>
<div class="fim">
  <div class="ej" class:on={entrega}>
    <span class="ic"><Icone nome="cartao" tam={16} /></span>
    <div class="tx"><b>Copiar os estabilizados para o cartão</b>
      <span class="muted">Na raiz do cartão, quando todos ficarem prontos.</span></div>
    <Toggle ligado={entrega} onchange={entregar} titulo="Copiar os estabilizados para o cartão" />
  </div>
  <div class="ej" class:on={ejeta}>
    <span class="ic"><Icone nome="ejetar" tam={16} /></span>
    <div class="tx"><b>Ejetar o cartão sozinho</b>
      <span class="muted">{entrega ? 'Depois de copiar os estabilizados.' : app.prefs.guardar_brutos ? 'Assim que a cópia terminar.' : 'Depois de estabilizar todos os vídeos.'}</span></div>
    <Toggle ligado={ejeta} onchange={ejetar} titulo="Ejetar o cartão sozinho" />
  </div>
</div>
<style>
  .fim { border-radius: var(--r2); background: var(--bg2); border: 1px solid var(--linha); }
  .ej { display: flex; align-items: center; gap: 12px; padding: 10px 14px; }
  .ej + .ej { border-top: 1px solid var(--linha); }
  .ic { display: grid; place-items: center; flex: none; color: var(--dim); transition: color var(--rapido); }
  .on .ic { color: var(--ciano); }
  .tx { flex: 1; min-width: 0; display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 10px; font-size: 13px; }
  .tx .muted { font-size: 12.5px; }
</style>
