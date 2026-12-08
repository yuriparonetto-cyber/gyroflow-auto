<script>
  import { app, toast } from '../lib/estado.svelte.js'
  import { onMount } from 'svelte'
  import { get, post, nativo } from '../lib/api.js'
  import Toggle from '../comp/Toggle.svelte'
  import Botao from '../comp/Botao.svelte'
  // o Gyroflow pode ter sido trocado com o app aberto: confere de novo ao abrir esta tela
  onMount(() => { get('foto').then((f) => { if (f.gyro) app.gyro = f.gyro }).catch(() => {}) })
  const salvar = (prefs) => post('prefs', { prefs }).then(() => toast('Salvo.', 'ok', null, 2))
  async function escolher(chave, titulo) {
    const n = nativo()
    if (!n) return toast('Disponível na janela do app.', 'info')
    const p = await n.escolher_pasta(titulo)
    if (p) salvar({ [chave]: p })
  }
  // bitrate do vídeo exportado: número em Mbps, ou vazio = o mesmo do original
  const TAXA_MIN = 5, TAXA_MAX = 400
  let taxa = $state(app.prefs.bitrate_mbps || 100)
  $effect(() => { if (app.prefs.bitrate_mbps) taxa = app.prefs.bitrate_mbps })
  function gravarTaxa() {
    const n = Math.min(TAXA_MAX, Math.max(TAXA_MIN, Math.round(Number(taxa) || 0)))
    taxa = n
    if (n !== app.prefs.bitrate_mbps) salvar({ bitrate_mbps: n })
  }
</script>
<div class="tela">
  <header>
    <div class="caps">Ajustes do app</div>
    <h1>Como o app trabalha</h1>
  </header>
  <section>
    <div class="item">
      <div><b>Onde salvar</b><div class="muted">Cada projeto vira uma pasta aqui dentro.</div><div class="dim mono">{app.prefs.pasta_destino}</div></div>
      <Botao onclick={() => escolher('pasta_destino', 'Onde salvar os projetos')}>Trocar</Botao>
    </div>
    <div class="item">
      <div><b>Começar sozinho ao plugar o cartão (modo automático)</b><div class="muted">Mostra o aviso e começa depois de {app.prefs.segundos_auto} s, se você não cancelar.</div></div>
      <Toggle ligado={app.prefs.auto_iniciar} onchange={(v) => salvar({ auto_iniciar: v })} />
    </div>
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
      <div class="seg">
        {#each [[true, 'Copiar para o projeto'], [false, 'Direto do cartão']] as [v, t]}
          <button class:on={!!app.prefs.guardar_brutos === v} onclick={() => salvar({ guardar_brutos: v })}>{t}</button>
        {/each}
      </div>
    </div>
    <div class="item">
      <div><b>Velocidade da exportação</b><div class="muted">Padrão: um vídeo por vez, o computador fica mais livre para você trabalhar. Rápida: dois vídeos ao mesmo tempo, usando tudo da placa de vídeo — a fila termina em bem menos tempo quando há dois vídeos ou mais (com um só não muda). O resultado de cada vídeo é o mesmo.</div></div>
      <div class="seg">
        {#each [['padrao', 'Padrão'], ['rapida', 'Rápida']] as [v, t]}
          <button class:on={(app.prefs.velocidade || 'padrao') === v} onclick={() => salvar({ velocidade: v })}>{t}</button>
        {/each}
      </div>
    </div>
    <div class="item">
      <div><b>Formato do vídeo</b><div class="muted">H.265 sai menor e mantém 10-bit. H.264 abre em qualquer lugar.</div></div>
      <div class="seg">
        {#each [['H.265/HEVC', 'H.265'], ['H.264/AVC', 'H.264']] as [v, t]}
          <button class:on={app.prefs.codec === v} onclick={() => salvar({ codec: v })}>{t}</button>
        {/each}
      </div>
    </div>
    <div class="item">
      <div>
        <b>Bitrate do vídeo exportado</b>
        <div class="muted">Em Mbps: quanto maior, mais qualidade e maior o arquivo. Vale para o Gyroflow, para o HyperSmooth Pro e para a cor. "Igual ao original" usa o bitrate do vídeo que saiu da câmera.</div>
        {#if app.prefs.bitrate_mbps}
          <div class="dim menor">No HyperSmooth Pro o GoPro Player só tem um deslizante de 1 a 100: o app converte o número e o resultado fica perto dele (o log mostra quanto saiu).</div>
        {/if}
      </div>
      <div class="taxa">
        <div class="seg">
          <button class:on={!app.prefs.bitrate_mbps} onclick={() => salvar({ bitrate_mbps: null })}>Igual ao original</button>
          <button class:on={!!app.prefs.bitrate_mbps} onclick={gravarTaxa}>Escolher</button>
        </div>
        {#if app.prefs.bitrate_mbps}
          <label class="campo">
            <input type="number" min={TAXA_MIN} max={TAXA_MAX} step="5" bind:value={taxa} onchange={gravarTaxa}
              onkeydown={(e) => e.key === 'Enter' && e.currentTarget.blur()} aria-label="Bitrate em Mbps" />
            <span>Mbps</span>
          </label>
        {/if}
      </div>
    </div>
    <div class="item">
      <div><b>Gyroflow</b><div class="muted">O app acha sozinho. Troque só se tiver mais de um instalado.</div><div class="dim mono">{app.prefs.gyroflow || 'automático'}</div></div>
      <Botao onclick={async () => { const p = await nativo()?.escolher_app(); if (p) salvar({ gyroflow: p }) }}>Escolher</Botao>
    </div>
  </section>
  <p class="dim">FlowFPV {app.versao} · by Paroneto</p>
</div>
<style>
  .tela { padding: 28px 36px 40px; display: flex; flex-direction: column; gap: 18px; max-width: 860px; }
  h1 { font-size: 28px; margin: 4px 0; letter-spacing: -.02em; }
  section { border-radius: var(--r4); background: var(--surf); border: 1px solid var(--linha); }
  .item { display: flex; justify-content: space-between; align-items: center; gap: 24px; padding: 16px 20px; border-bottom: 1px solid var(--linha); }
  .item:last-child { border-bottom: none; }
  .mono { font-size: 12px; margin-top: 4px; word-break: break-all; }
  .seg { display: flex; background: var(--bg2); border: 1px solid var(--linha); border-radius: 99px; padding: 3px; }
  .seg button { border: none; background: none; color: var(--muted); padding: 6px 14px; border-radius: 99px; font-weight: 650; transition: all var(--medio); }
  .seg button.on { background: var(--grad); color: #fff; }
  .seg { flex-shrink: 0; }
  .seg button { white-space: nowrap; }
  .nota { margin-top: 8px; padding: 9px 12px; border-radius: var(--r2); background: var(--bg2); border: 1px solid var(--linha); color: var(--muted); font-size: 12.5px; line-height: 1.45; }
  .menor { font-size: 12px; margin-top: 4px; }
  .taxa { display: flex; flex-direction: column; align-items: flex-end; gap: 8px; flex-shrink: 0; }
  .campo { display: flex; align-items: center; gap: 8px; background: var(--bg2); border: 1px solid var(--linha); border-radius: 99px; padding: 5px 14px 5px 6px; transition: border-color var(--medio); }
  .campo:focus-within { border-color: var(--violeta); }
  .campo input { width: 74px; border: none; background: none; text-align: right; font-weight: 700; font-size: 15px; font-variant-numeric: tabular-nums; outline: none; -moz-appearance: textfield; appearance: textfield; }
  .campo input::-webkit-inner-spin-button, .campo input::-webkit-outer-spin-button { -webkit-appearance: none; margin: 0; }
  .campo span { color: var(--muted); font-weight: 650; font-size: 13px; }
</style>
