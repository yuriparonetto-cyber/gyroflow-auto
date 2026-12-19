<script>
  import { app } from '../lib/estado.svelte.js'
  import Icone from '../comp/Icone.svelte'
  import Seg from '../comp/Seg.svelte'
  let soErros = $state(false)
  const itens = $derived([...app.historico].reverse().filter((h) => !soErros || h.nivel === 'erro' || h.nivel === 'aviso'))
  const hora = (t) => new Date(t * 1000).toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
</script>
<div class="tela">
  <header>
    <div>
      <div class="caps">Histórico detalhado</div>
      <h1>O que o app fez</h1>
      <p class="muted">Cada passo — cartões lidos, vídeos copiados, estabilizados, cor aplicada e erros — com a hora. Útil para entender um problema.</p>
    </div>
    <Seg rotulo="Filtro" valor={soErros} onchange={(v) => (soErros = v)} opcoes={[[false, 'Tudo'], [true, 'Só erros e avisos']]} />
  </header>
  <div class="lista">
    {#each itens as h, i (h.t + h.msg + i)}
      <div class="item {h.nivel}">
        <span class="ic"><Icone nome={h.nivel === 'erro' || h.nivel === 'aviso' ? 'alerta' : 'ok'} tam={14} /></span>
        <span class="msg">{h.msg}</span>
        <span class="dim num">{hora(h.t)}</span>
      </div>
    {:else}
      <div class="muted">Nada por aqui ainda.</div>
    {/each}
  </div>
</div>
<style>
  .tela { padding: 28px 36px 40px; display: flex; flex-direction: column; gap: 18px; max-width: 2400px; margin: 0 auto; }
  header { display: flex; justify-content: space-between; align-items: flex-end; gap: 20px; }
  h1 { font-size: 28px; margin: 4px 0; letter-spacing: -.02em; }
  p { margin: 0; max-width: 620px; }
  .chk { display: flex; gap: 8px; align-items: center; color: var(--muted); white-space: nowrap; }
  .lista { border-radius: var(--r4); background: var(--surf); border: 1px solid var(--linha); overflow: hidden; box-shadow: var(--relevo); }
  .item { transition: background var(--rapido); }
  .item:hover { background: var(--surf2); }
  .item { display: flex; gap: 12px; align-items: flex-start; padding: 11px 18px; border-bottom: 1px solid var(--linha); }
  .item:last-child { border-bottom: none; }
  .ic { color: var(--ok); padding-top: 2px; }
  .erro .ic, .erro .msg { color: var(--erro); }
  .aviso .ic { color: var(--aviso); }
  .msg { flex: 1; user-select: text; }
  /* janela larga: a hora vem antes do texto, senão ficaria longe dele */
  @media (min-width: 1300px) { .ic { order: -2; } .item .dim { order: -1; min-width: 92px; } }
</style>
