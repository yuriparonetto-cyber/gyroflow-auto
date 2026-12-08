<script>
  import { app, toast } from '../lib/estado.svelte.js'
  import { post, nativo } from '../lib/api.js'
  import Toggle from '../comp/Toggle.svelte'
  import Botao from '../comp/Botao.svelte'
  const salvar = (prefs) => post('prefs', { prefs }).then(() => toast('Salvo.', 'ok', null, 2))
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
      <div><b>Guardar os brutos</b><div class="muted">Copia os originais do cartão para a pasta BRUTOS do projeto — dá para refazer sem o cartão.</div></div>
      <Toggle ligado={app.prefs.guardar_brutos} onchange={(v) => salvar({ guardar_brutos: v })} />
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
</style>
