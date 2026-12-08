<script>
  // Vídeos do cartão: copiar os originais para o projeto ou estabilizar lendo direto do cartão
  import { app, toast } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import Seg from './Seg.svelte'
  let { tam = 'm' } = $props()
  const mudar = (v) => post('prefs', { prefs: { guardar_brutos: v } }).then(() => toast(v
    ? 'Os originais do cartão vão ser copiados para o projeto.' : 'Direto do cartão: só o estabilizado é salvo.', 'ok', null, 3))
</script>
<Seg viva {tam} rotulo="Vídeos do cartão" opcoes={[[true, 'Copiar para o projeto'], [false, 'Direto do cartão']]}
  valor={!!app.prefs.guardar_brutos} onchange={mudar} />
