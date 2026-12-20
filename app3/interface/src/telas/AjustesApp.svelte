<script>
  import { app, atualizar, toast } from '../lib/estado.svelte.js'
  import { onMount } from 'svelte'
  import { get, post, nativo } from '../lib/api.js'
  import Toggle from '../comp/Toggle.svelte'
  import Botao from '../comp/Botao.svelte'
  import CartaoModo from '../comp/CartaoModo.svelte'
  import Seg from '../comp/Seg.svelte'
  import Bitrate from '../comp/Bitrate.svelte'
  // o Gyroflow pode ter sido trocado com o app aberto: confere de novo ao abrir esta tela
  onMount(() => { get('foto').then((f) => { if (f.gyro) app.gyro = f.gyro }).catch(() => {}) })
  const salvar = (prefs) => post('prefs', { prefs }).then(() => toast('Salvo.', 'ok', null, 2))
  let procurando = $state(false)
  async function procurar() {
    procurando = true
    try {
      const r = await post('atualizacao/procurar', { pediu: true })
      app.versaoDepois = null
      if (!r.v) toast('Você está na versão mais nova.', 'ok')
    } catch (e) { toast(e.message, 'aviso') } finally { procurando = false }
  }
  async function escolher(chave, titulo) {
    const n = nativo()
    if (!n) return toast('Disponível na janela do app.', 'info')
    const p = await n.escolher_pasta(titulo)
    if (p) salvar({ [chave]: p })
  }
</script>
<div class="tela">
  <header>
    <div class="caps">Ajustes do app</div>
    <h1>Como o app trabalha</h1>
  </header>
  <div class="colunas">
  <div class="col">
  <div class="caps grupo">Cartão</div>
  <section>
    <div class="item">
      <div>
        <b>Vídeos do cartão</b>
        {#if app.prefs.guardar_brutos}
          <div class="muted">Copia os originais para a pasta BRUTOS do projeto e estabiliza a cópia. Pode tirar o cartão assim que a cópia terminar, e dá para refazer sem ele.</div>
        {:else}
          <div class="muted">Estabiliza lendo direto do cartão e salva só a versão estabilizada: os originais não ocupam espaço no computador. O cartão fica conectado até terminar, e para refazer um vídeo ele precisa estar plugado. O tempo total é o mesmo.</div>
          {#if app.gyro?.loja}
            <div class="nota">O Gyroflow instalado é o da App Store, que só consegue ler dentro da pasta dele. Com ele o app faz uma cópia passageira de um vídeo por vez e apaga quando termina. O Gyroflow baixado do site gyroflow.xyz lê direto do cartão, sem cópia nenhuma.</div>
          {/if}
        {/if}
      </div>
      <CartaoModo />
    </div>
    <div class="item">
      <div><b>Começar sozinho ao plugar o cartão (modo automático)</b><div class="muted">Mostra o aviso e começa depois de {app.prefs.segundos_auto} s, se você não cancelar.</div></div>
      <Toggle ligado={app.prefs.auto_iniciar} onchange={(v) => salvar({ auto_iniciar: v })} />
    </div>
    <div class="item">
      <div><b>Copiar os estabilizados para o cartão (modo automático)</b><div class="muted">{app.prefs.guardar_brutos
        ? 'Só funciona em “Direto do cartão”. Copiando para o projeto, o cartão sai assim que a cópia termina.'
        : 'Quando todos ficam prontos, copia os vídeos exportados para a raiz do cartão. Não apaga nem substitui outros arquivos do cartão; se não couber, o app avisa.'}</div></div>
      <Toggle ligado={!app.prefs.guardar_brutos && !!app.prefs.entregar_no_cartao} desativado={!!app.prefs.guardar_brutos} onchange={(v) => salvar({ entregar_no_cartao: v })} />
    </div>
    <div class="item">
      <div><b>Ejetar o cartão sozinho (modo automático)</b><div class="muted">Copiando para o projeto, ejeta assim que a cópia termina. Direto do cartão, ejeta depois de estabilizar todos (e de copiar os estabilizados para ele, se estiver ligado). Se algum vídeo der erro ou outro programa estiver usando o cartão, ele continua conectado e o app avisa.</div></div>
      <Toggle ligado={app.prefs.ejetar_auto !== false} onchange={(v) => salvar({ ejetar_auto: v })} />
    </div>
  </section>
  <div class="caps grupo">Versão</div>
  <section>
    <div class="item">
      <div><b>FlowFPV {app.versao}</b><div class="muted">{app.atualizacao ? `A versão ${app.atualizacao.v} já saiu. O app baixa, instala e abre de novo sozinho.` : 'O app procura versão nova ao abrir e avisa no alto da janela.'}</div></div>
      {#if app.atualizacao}<Botao tipo="primario" onclick={atualizar} desativado={!['nova', 'erro'].includes(app.atualizacao.fase)}>Atualizar agora</Botao>
      {:else}<Botao onclick={procurar} desativado={procurando}>{procurando ? 'Procurando…' : 'Procurar atualização'}</Botao>{/if}
    </div>
  </section>
  </div>
  <div class="col">
  <div class="caps grupo">Exportação</div>
  <section>
    <div class="item">
      <div>
        <b>Bitrate do vídeo exportado</b>
        <div class="muted">Em Mbps: quanto maior, mais qualidade e maior o arquivo. Vale para o Gyroflow, para o HyperSmooth Pro e para a cor. "Igual ao original" usa o bitrate do vídeo que saiu da câmera.</div>
        {#if app.prefs.bitrate_mbps}
          <div class="dim menor">No HyperSmooth Pro o GoPro Player só tem um deslizante de 1 a 100: o app converte o número e o resultado fica perto dele (o log mostra quanto saiu).</div>
        {/if}
      </div>
      <Bitrate />
    </div>
    <div class="item">
      <div><b>Formato do vídeo</b><div class="muted">H.265 sai menor e mantém 10-bit. H.264 abre em qualquer lugar.</div></div>
      <Seg opcoes={[['H.265/HEVC', 'H.265'], ['H.264/AVC', 'H.264']]} valor={app.prefs.codec} onchange={(v) => salvar({ codec: v })} />
    </div>
    <div class="item">
      <div><b>Velocidade da exportação</b><div class="muted">Padrão: um vídeo por vez, o computador fica mais livre para você trabalhar. Rápida: dois vídeos ao mesmo tempo, usando tudo da placa de vídeo — a fila termina em bem menos tempo quando há dois vídeos ou mais (com um só não muda). O resultado de cada vídeo é o mesmo.</div></div>
      <Seg opcoes={[['padrao', 'Padrão'], ['rapida', 'Rápida']]} valor={app.prefs.velocidade || 'padrao'} onchange={(v) => salvar({ velocidade: v })} />
    </div>
  </section>
  <div class="caps grupo">Pastas e programas</div>
  <section>
    <div class="item">
      <div><b>Onde salvar</b><div class="muted">Cada projeto vira uma pasta aqui dentro.</div><div class="dim mono">{app.prefs.pasta_destino}</div></div>
      <Botao onclick={() => escolher('pasta_destino', 'Onde salvar os projetos')}>Trocar</Botao>
    </div>
    <div class="item">
      <div><b>Gyroflow</b><div class="muted">O app acha sozinho. Troque só se tiver mais de um instalado.</div><div class="dim mono">{app.prefs.gyroflow || 'automático'}</div></div>
      <Botao onclick={async () => { const p = await nativo()?.escolher_app(); if (p) salvar({ gyroflow: p }) }}>Escolher</Botao>
    </div>
  </section>
  </div>
  </div>
  <p class="dim">FlowFPV {app.versao} · by Paroneto</p>
</div>
<style>
  .tela { padding: 28px 36px 40px; display: flex; flex-direction: column; gap: 18px; max-width: 860px; margin: 0 auto; }
  .colunas, .col { display: flex; flex-direction: column; gap: 18px; min-width: 0; }
  /* janela larga: duas colunas em vez de metade da tela vazia */
  @media (min-width: 1400px) {
    .tela { max-width: 2400px; }
    .colunas { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 24px; align-items: start; }
  }
  h1 { font-size: 28px; margin: 4px 0; letter-spacing: -.02em; }
  section { border-radius: var(--r4); background: var(--surf); border: 1px solid var(--linha); box-shadow: var(--relevo); }
  .item { display: flex; justify-content: space-between; align-items: center; gap: 24px; padding: 16px 20px; border-bottom: 1px solid var(--linha); }
  .grupo { margin: 6px 4px -8px; }
  .item:last-child { border-bottom: none; }
  .mono { font-size: 12px; margin-top: 4px; word-break: break-all; }
  .nota { margin-top: 8px; padding: 9px 12px; border-radius: var(--r2); background: var(--bg2); border: 1px solid var(--linha); color: var(--muted); font-size: 12.5px; line-height: 1.45; }
  .menor { font-size: 12px; margin-top: 4px; }
</style>
