<script>
  // Confirmação de excluir vídeo ou projeto. app.excluir = { tipo: 'clipe' | 'projeto', id, nome }
  import { app, toast, clipesDe } from '../lib/estado.svelte.js'
  import { post } from '../lib/api.js'
  import { fade } from 'svelte/transition'
  import { janela } from '../lib/efeitos.js'
  import Botao from './Botao.svelte'
  import Icone from './Icone.svelte'
  import Toggle from './Toggle.svelte'
  const x = $derived(app.excluir)
  const proj = $derived(x?.tipo === 'projeto')
  const varios = $derived(x?.tipo === 'clipes')     // vários vídeos selecionados: { tipo: 'clipes', ids, nome }
  const qtd = $derived(proj ? clipesDe(x.id).length : varios ? x.ids.length : 1)
  let arquivos = $state(false)
  let indo = $state(false)
  $effect(() => { if (x) { arquivos = false; indo = false } })
  const fechar = () => { if (!indo) app.excluir = null }
  async function excluir() {
    const { id, ids, nome } = x
    const eraProjeto = proj, lixo = arquivos
    indo = true
    try {
      const r = await post(eraProjeto ? 'projetos/remover' : 'clipes/remover', ids ? { ids, arquivos: lixo } : { id, arquivos: lixo })
      if (app.clipeAberto && !app.clipes[app.clipeAberto]) app.clipeAberto = null
      if (eraProjeto && !app.projetos.some((p) => p.id === app.ativo)) app.tela = 'inicio'
      if (r.falhas?.length) toast(`${nome} saiu do app, mas ${r.falhas.length} arquivo(s) não foram para o Lixo e continuam na pasta.`, 'erro', null, 9)
      else toast(`${nome} excluído${lixo ? `. ${r.lixo} arquivo(s) no Lixo` : ''}.`, 'ok')
    } catch (e) {
      toast(`Não excluí: ${e.message}`, 'erro', null, 8)
    }
    indo = false
    app.excluir = null
  }
  // a janela pega o Esc antes do editor, que também fecha com Esc
  function tecla(ev) { if (x && ev.key === 'Escape') { ev.stopImmediatePropagation(); fechar() } }
</script>
<svelte:window onkeydowncapture={tecla} />
{#if x}
  <div class="fundo" transition:fade={{ duration: 160 }} onclick={fechar} role="presentation"></div>
  <div class="caixa" role="alertdialog" aria-modal="true" aria-label="Confirmar exclusão" in:janela={{ duration: 250 }} out:janela={{ duration: 150 }}>
    <div class="ic"><Icone nome="lixo" tam={22} /></div>
    <h2>Excluir {proj ? 'o projeto ' : ''}{x.nome}?</h2>
    <p class="muted">
      {#if proj}O projeto e {qtd === 1 ? 'o vídeo dele saem' : `os ${qtd} vídeos dele saem`} do app, com os ajustes.{:else if varios}Os {qtd} vídeos saem do projeto, com os ajustes deles.{:else}O vídeo sai do projeto, com os ajustes dele.{/if}
      Se algo estiver estabilizando, para na hora.
    </p>
    <div class="op">
      <div>
        <b>Mandar os arquivos para o Lixo</b>
        <div class="muted">
          {#if arquivos}Vão para o Lixo {proj || varios ? 'os estabilizados e as cópias' : 'o estabilizado e a cópia'} em BRUTOS. Se o cartão já foi apagado, essa cópia é o seu original.{:else}Os arquivos continuam na pasta.{/if}
          O cartão e os vídeos que você arrastou não são tocados.
        </div>
      </div>
      <Toggle ligado={arquivos} onchange={(v) => (arquivos = v)} />
    </div>
    <div class="acoes">
      <Botao tipo="sutil" onclick={fechar} desativado={indo}>Cancelar</Botao>
      <Botao tipo="perigo" icone="lixo" onclick={excluir} desativado={indo}>{indo ? 'Excluindo…' : 'Excluir'}</Botao>
    </div>
  </div>
{/if}
<style>
  .fundo { position: fixed; inset: 0; background: rgba(4, 6, 10, .66); backdrop-filter: blur(5px); z-index: 90; }
  .caixa { position: fixed; z-index: 91; inset: 0; margin: auto; width: min(460px, calc(100vw - 40px)); height: fit-content; padding: 24px;
    background: var(--surf); border: 1px solid var(--linha2); border-radius: var(--r4); box-shadow: var(--sombra); }
  .ic { width: 44px; height: 44px; border-radius: 14px; display: grid; place-items: center; color: var(--erro); background: rgba(248, 113, 113, .1); }
  h2 { font-size: 19px; margin: 14px 0 6px; overflow-wrap: anywhere; }
  p { margin: 0; line-height: 1.5; }
  .op { display: flex; gap: 16px; align-items: center; justify-content: space-between; margin: 18px 0; padding: 14px; border-radius: var(--r3); background: var(--bg2); border: 1px solid var(--linha); }
  .op .muted { font-size: 12.5px; line-height: 1.45; margin-top: 3px; }
  .acoes { display: flex; justify-content: flex-end; gap: 8px; }
</style>
