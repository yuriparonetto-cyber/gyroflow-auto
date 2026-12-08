<script>
  // Barra lateral do Projeto: como os vídeos novos vão sair (estabilização, cor, corte).
  // Para mudar um vídeo só, abra ele na grade.
  import { app, toast } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import { fly } from 'svelte/transition'
  import Controles from './Controles.svelte'
  import Botao from './Botao.svelte'
  import Icone from './Icone.svelte'
  let { clipes = [], onfechar } = $props()

  async function ajustar(secao, parcial, nome) {
    const antes = Object.fromEntries(Object.keys(parcial).map((k) => [k, app.padrao?.[secao]?.[k]]))
    await post('padrao', { ajustes: { [secao]: parcial } })
    toast(`${nome}: vale para os próximos vídeos`, 'ok', {
      txt: 'Desfazer', fn: () => post('padrao', { ajustes: { [secao]: antes } }),
    }, 4)
  }
  const esperando = $derived(clipes.filter((c) => c.estado !== 'pronto' && !['copiando', 'na_fila', 'juntando', 'analisando', 'estabilizando', 'aplicando_cor'].includes(c.estado)))
  async function levar() {
    const ajustes = { estab: app.padrao.estab, cor: app.padrao.cor, corte: { auto: app.padrao.corte?.auto } }
    for (const c of clipes) await post('clipes/ajustar', { id: c.id, ajustes })
    toast(`Aplicado aos ${clipes.length} vídeos do projeto. Os que já estavam prontos ficam com Refazer.`, 'ok')
  }
</script>

<aside class="painel" transition:fly={{ x: 40, duration: 260, opacity: 0 }}>
  <header>
    <div>
      <b>Ajustes de exportação</b>
      <div class="muted">Vale para os vídeos novos. Para mudar um só, abra ele.</div>
    </div>
    <button class="x" onclick={onfechar} aria-label="Fechar"><Icone nome="x" /></button>
  </header>
  <div class="corpo">
    <Controles ajustes={app.padrao} {ajustar} modo="padrao" />
  </div>
  {#if clipes.length}
    <footer>
      <Botao tipo="sutil" icone="copiar" onclick={levar}>Aplicar aos {clipes.length} do projeto</Botao>
    </footer>
  {/if}
</aside>

<style>
  .painel { width: 340px; flex: none; display: flex; flex-direction: column; min-height: 0; max-height: calc(100vh - 140px); position: sticky; top: 20px;
    background: var(--surf); border: 1px solid var(--linha2); border-radius: var(--r4); overflow: hidden; box-shadow: var(--relevo), var(--sombra); }
  header { display: flex; justify-content: space-between; gap: 10px; padding: 16px 16px 6px; }
  header .muted { font-size: 12px; margin-top: 2px; }
  .x { background: none; border: none; color: var(--muted); padding: 4px; border-radius: 8px; display: flex; align-self: flex-start; }
  .x:hover { background: var(--surf2); color: var(--texto); }
  .corpo { flex: 1; overflow: auto; }
  .corpo :global(.abas) { padding: 8px 12px 0; }
  .corpo :global(.painel) { padding: 6px 16px 14px; }
  footer { padding: 12px 16px; border-top: 1px solid var(--linha); display: flex; justify-content: flex-end; }
</style>
