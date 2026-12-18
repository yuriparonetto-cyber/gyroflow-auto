<script>
  // Modo automático: ejetar o cartão sozinho quando o app não precisa mais dele
  import { app, toast } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import Icone from './Icone.svelte'
  import Toggle from './Toggle.svelte'
  const ligado = $derived(app.prefs.ejetar_auto !== false)
  const mudar = (v) => post('prefs', { prefs: { ejetar_auto: v } }).then(() => toast(v
    ? 'O cartão vai ser ejetado sozinho no fim.' : 'O cartão fica conectado até você ejetar.', 'ok', null, 3))
</script>
<div class="ej" class:on={ligado}>
  <span class="ic"><Icone nome="ejetar" tam={16} /></span>
  <div class="tx"><b>Ejetar o cartão sozinho</b>
    <span class="muted">{app.prefs.guardar_brutos ? 'Assim que a cópia terminar.' : 'Depois de estabilizar todos os vídeos.'}</span></div>
  <Toggle {ligado} onchange={mudar} titulo="Ejetar o cartão sozinho" />
</div>
<style>
  .ej { display: flex; align-items: center; gap: 12px; padding: 10px 14px; border-radius: var(--r2); background: var(--bg2); border: 1px solid var(--linha); }
  .ic { display: grid; place-items: center; flex: none; color: var(--dim); transition: color var(--rapido); }
  .on .ic { color: var(--ciano); }
  .tx { flex: 1; min-width: 0; display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 10px; font-size: 13px; }
  .tx .muted { font-size: 12.5px; }
</style>
