<script>
  // Controles de estabilização, cor e corte: os mesmos para um clipe (Editor) e para os ajustes padrão
  import { fly } from 'svelte/transition'
  import Deslizante from './Deslizante.svelte'
  import Toggle from './Toggle.svelte'
  import Botao from './Botao.svelte'
  import Seg from './Seg.svelte'
  import Bitrate from './Bitrate.svelte'
  import Icone from './Icone.svelte'
  import { app, tempo, toast } from '../lib/estado.svelte.js'
  import { get, post, nativo } from '../lib/api.js'
  let { ajustes = {}, ajustar, visor = null, corteAuto = null, modo = 'clipe', camera = '' } = $props()
  // HyperSmooth Pro: só no Mac e só para GoPro (nos ajustes padrão vale para os próximos clipes de GoPro)
  const podeHsp = $derived(app.hsp?.suporta && (modo === 'padrao' || camera === 'GoPro'))
  const hsp = $derived(podeHsp && ajustes?.estab?.motor === 'hsp')
  // motor FlowFPV: só no Mac (render pela placa de vídeo)
  const podeFlow = $derived(!!app.flowfpv)
  const flow = $derived(podeFlow && ajustes?.estab?.motor === 'flowfpv')
  const MOTORES = $derived([['gyroflow', 'Gyroflow'], ...(podeFlow ? [['flowfpv', 'FlowFPV']] : []), ...(podeHsp ? [['hsp', 'HyperSmooth Pro']] : [])])
  const NOME_MOTOR = { gyroflow: 'Gyroflow', flowfpv: 'FlowFPV', hsp: 'HyperSmooth Pro' }
  const conferirHsp = async () => { try { app.hsp = await get('hsp') } catch { /* fica como está */ } }
  $effect(() => { if (hsp) conferirHsp() })
  // enquanto falta a permissão, confere sozinho: ligou a chave, a mensagem some
  const faltaHsp = $derived(hsp && app.hsp?.instalado && !app.hsp?.permissao)
  let negou = $state(false)
  $effect(() => {
    if (!faltaHsp) { negou = false; return }
    const t = setInterval(conferirHsp, 2000)
    return () => clearInterval(t)
  })
  const jaLiberei = async () => { await conferirHsp(); negou = !app.hsp?.permissao }
  const e = $derived(ajustes?.estab || {})
  let aba = $state('estab')
  // Cor: controles com a matemática de cena do núcleo (exposição e balanço antes do LUT da câmera)
  const COR = [
    ['exposicao', 'Exposição', -5, 5, 0.1, (v) => `${v > 0 ? '+' : ''}${(+v).toFixed(1)} stops`, 0, 'Luz da cena, como na câmera. Baixar recupera altas estouradas.'],
    ['temperatura', 'Balanço de branco', 0, 100, 0.5, null, 6500, 'A temperatura da luz que vira branco. 3200 K deixa neutra uma cena de luz quente.'],
    ['tint', 'Tint (verde ↔ magenta)', -150, 150, 1, (v) => `${v > 0 ? '+' : ''}${Math.round(v)}`, 0, 'Positivo puxa para magenta; negativo, para verde.'],
    ['contraste', 'Contraste', 0.1, 2, 0.01, (v) => (+v).toFixed(2), 1, 'Multiplica a inclinação em volta do cinza 18%.'],
    ['sombras', 'Sombras', -100, 100, 1, (v) => `${v > 0 ? '+' : ''}${Math.round(v)}`, 0, 'Clareia ou escurece só as partes escuras, sem mexer no preto puro nem nas altas.'],
    ['altas', 'Altas', 0, 1, 0.01, (v) => (+v).toFixed(2), 1, 'Onde começa a compressão das altas. Mais baixo = branco mais suave.'],
    ['altas_suave', 'Suavidade das altas', 0, 1, 0.01, (v) => (+v).toFixed(2), 0.5, 'Joelho duro ou macio. Alto também escurece um pouco os meios.'],
    ['fade', 'Fade (preto lavado)', 0, 1, 0.01, (v) => (+v).toFixed(2), 0, 'Levanta o piso do preto.'],
    ['fade_suave', 'Suavidade do fade', 0, 1, 0.01, (v) => (+v).toFixed(2), 0.65, 'Até onde o levantamento do preto sobe.'],
    ['saturacao', 'Saturação', 0, 3, 0.01, (v) => (+v).toFixed(2), 1, 'Subtrativa, como filme: mais cor deixa a cor mais densa (escura).'],
    ['riqueza', 'Riqueza (cores fortes)', 0, 3, 0.01, (v) => (+v).toFixed(2), 1, 'Mexe só nas cores que já são saturadas.'],
    ['look_pct', 'Look Fuji Clássico', 0, 100, 1, (v) => `${Math.round(v)}%`, 0, 'Mistura o look de filme por cima.'],
  ]
  // balanço de branco anda em mireds (passo igual de cor em toda a faixa)
  const kParaU = (k) => ((1e6 / 2000 - 1e6 / Math.max(2000, Math.min(20000, k))) / (1e6 / 2000 - 1e6 / 20000)) * 100
  const uParaK = (u) => Math.round(1e6 / (1e6 / 2000 - (1e6 / 2000 - 1e6 / 20000) * u / 100) / 10) * 10
  const cor = $derived(ajustes?.cor || {})
  let corViva = {}
  function corAoVivo(k, v) {
    const val = k === 'temperatura' ? uParaK(v) : v
    corViva = { ...cor, ...corViva, [k]: val, ...(k === 'look_pct' ? { look: val > 0 ? 'fuji_classico.cube' : '' } : {}) }
    if (!cor.ativa) return
    visor?.corAoVivo?.(corViva)
  }
  function corSalva(k, v, nome) {
    const val = k === 'temperatura' ? uParaK(v) : v
    corViva = {}
    ajustar('cor', { [k]: val, ...(k === 'look_pct' ? { look: val > 0 ? 'fuji_classico.cube' : '' } : {}) }, nome)
  }
  // LUT da pessoa (.cube): entra no mesmo LUT final da cor, sai na mesma exportação
  let carregandoLut = $state(false)
  async function carregarLut() {
    const n = nativo()
    if (!n?.escolher_lut) return toast('Disponível na janela do app.', 'info')
    const caminho = await n.escolher_lut()
    if (!caminho) return
    carregandoLut = true
    try {
      const r = await post('cor/lut', { caminho })
      app.luts = r.luts
      ajustar('cor', { lut: r.nome, lut_pct: 100 }, `LUT ${r.nome.replace(/\.cube$/i, '')}`)
      toast(`LUT ${r.nome.replace(/\.cube$/i, '')} carregado.`, 'ok')
    } catch (e) { toast(`Não carreguei o LUT: ${e.message}`, 'erro') }
    finally { carregandoLut = false }
  }
  const nomeLut = (f) => f.replace(/\.cube$/i, '')
  // predefinições: cada motor tem as suas (o mesmo número vira coisa diferente no Gyroflow e no HyperSmooth Pro)
  const CAMPOS_GYRO = ['proporcao', 'uniformidade', 'velocidade_corte', 'correcao_lente', 'horizonte', 'corte_estatico']
  const CAMPOS_FLOW = ['proporcao', 'correcao_lente', 'suavidade', 'velocidade_zoom', 'zoom_base', 'zoom_max', 'firmeza_horizonte', 'nivelar', 'anti_jello', 'corte_estatico']
  const motorAtual = $derived(hsp ? 'hsp' : flow ? 'flowfpv' : 'gyroflow')
  const CAMPOS = $derived(flow ? CAMPOS_FLOW : CAMPOS_GYRO)
  const minhas = $derived((app.predef || []).filter((x) => x.motor === motorAtual))
  const igual = (x) => CAMPOS.every((k) => (x.estab?.[k] ?? null) === (e[k] ?? null))
  const ativa = $derived(minhas.find(igual))
  let nomeando = $state(false)
  let nomeNovo = $state('')
  async function salvarPredef() {
    const nome = nomeNovo.trim()
    if (!nome) return
    await post('predef/salvar', { nome, motor: motorAtual, estab: Object.fromEntries(CAMPOS.map((k) => [k, e[k]])) })
    nomeando = false; nomeNovo = ''
  }
  const usarPredef = (x) => ajustar('estab', Object.fromEntries(CAMPOS.filter((k) => k in x.estab).map((k) => [k, x.estab[k]])), `Predefinição ${x.nome}`)
  const PROPS = [['original', 'Original'], ['16:9', '16:9'], ['4:3', '4:3'], ['9:16', '9:16'], ['4:5', '4:5'], ['1:1', '1:1']]

</script>

    <div class="abas">
      <Seg cheio rotulo="Ajustes" opcoes={[['estab', 'Estabilização'], ['cor', 'Cor'], ['saida', 'Corte']]} valor={aba} onchange={(k) => (aba = k)} />
    </div>

    <div class="painel">
      {#key aba}
        <div class="conteudo" in:fly={{ y: 8, duration: 220 }}>
          {#if aba === 'estab'}
            {#if MOTORES.length > 1}
              <div class="bloco">
                <span class="rot">Motor</span>
                <Seg rotulo="Motor" opcoes={MOTORES} valor={MOTORES.some(([k]) => k === e.motor) ? e.motor : 'gyroflow'}
                  onchange={(v) => ajustar('estab', { motor: v }, `Motor ${NOME_MOTOR[v]}`)} />
                {#if flow}
                  <div class="nota">Motor próprio do FlowFPV: menos zoom, anti-jello e uma exportação só (estabilização e cor juntas, pela placa de vídeo, com o bitrate escolhido).</div>
                {/if}
                {#if hsp}
                  <div class="nota">
                    {#if !app.hsp.instalado}
                      <b>GoPro Player não encontrado.</b> O HyperSmooth Pro roda dentro dele: instale pela App Store e compre o HyperSmooth Pro lá.
                    {:else if !app.hsp.permissao}
                      <b>Falta uma permissão do macOS.</b> Libere o FlowFPV em Privacidade e Segurança &gt; Acessibilidade. É assim que ele comanda o GoPro Player.
                      {#if negou}<div style="color: var(--aviso); margin-top: 8px">O macOS ainda não liberou. Clique em "Abrir Ajustes" e ligue a chave do FlowFPV de novo, mesmo que ela já aparecesse ligada. Se não resolver, feche e abra o app.</div>{/if}
                      <div class="nota-b">
                        <Botao tipo="sutil" onclick={() => post('hsp/permissao')}>Abrir Ajustes</Botao>
                        <Botao tipo="fantasma" onclick={jaLiberei}>Já liberei</Botao>
                      </div>
                    {:else}
                      Estabiliza pelo GoPro Player do seu Mac. Ele pisca na frente por uns 3 segundos em cada vídeo (dois cliques que só ele aceita com o mouse) e exporta em segundo plano, direto na pasta do projeto. A prévia ao lado é uma aproximação com os mesmos ajustes: o resultado do GoPro Player pode sair um pouco diferente.{modo === 'padrao' ? ' Vídeos que não são de GoPro seguem pelo Gyroflow.' : ''}
                    {/if}
                  </div>
                {/if}
              </div>
            {/if}
            <div class="bloco">
              <span class="rot">Predefinições {MOTORES.length > 1 ? `do ${NOME_MOTOR[motorAtual]}` : ''}</span>
              <div class="predefs">
                {#each minhas as x (x.id)}
                  <span class="pd" class:on={ativa?.id === x.id}>
                    <button class="pd-n" onclick={() => usarPredef(x)} title="Usar {x.nome}">{x.nome}</button>
                    <button class="pd-x" onclick={() => post('predef/apagar', { id: x.id })} aria-label="Apagar {x.nome}" title="Apagar"><Icone nome="x" tam={12} /></button>
                  </span>
                {/each}
                {#if nomeando}
                  <!-- svelte-ignore a11y_autofocus -->
                  <input class="pd-in" bind:value={nomeNovo} placeholder="Nome (ex.: FPV rápido)" maxlength="40" autofocus
                    onkeydown={(ev) => { if (ev.key === 'Enter') salvarPredef(); if (ev.key === 'Escape') nomeando = false }} />
                  <Botao tipo="sutil" onclick={salvarPredef}>Salvar</Botao>
                {:else if !ativa}
                  <button class="pd-novo" onclick={() => { nomeando = true; nomeNovo = '' }}><Icone nome="mais" tam={13} /> Salvar estes ajustes</button>
                {/if}
              </div>
              {#if !minhas.length && !nomeando}<span class="muted" style="font-size: 12px">Ajuste do seu jeito e salve com um nome. {MOTORES.length > 1 ? 'Cada motor guarda as suas, e ao trocar de motor voltam os últimos ajustes usados nele.' : ''}</span>{/if}
            </div>
            <div class="bloco">
              <span class="rot">Proporção</span>
              <Seg tam="p" rotulo="Proporção" opcoes={PROPS} valor={e.proporcao} onchange={(v) => ajustar('estab', { proporcao: v }, `Proporção ${v === 'original' ? 'Original' : v}`)} />
            </div>
            <div class="bloco">
              <span class="rot">Bitrate do vídeo exportado</span>
              <Bitrate aolado />
              <span class="muted" style="font-size: 12px">Vale para todas as exportações{hsp && app.prefs.bitrate_mbps ? '. No HyperSmooth Pro o resultado fica perto do número' : ''}.</span>
            </div>
            {#if flow}
            <Deslizante rotulo="Suavidade" valor={e.suavidade ?? 40} padrao={40} formato={(v) => v}
              dica="Quanto o movimento é alisado. Alto = mais liso; baixo = mais fiel ao movimento real."
              onchange={(v) => ajustar('estab', { suavidade: v }, 'Suavidade')} />
            <Deslizante rotulo="Velocidade do zoom" valor={e.velocidade_zoom ?? 60} padrao={60} formato={(v) => v}
              dica="Quão rápido o zoom entra e sai nos apertos. Baixo = o zoom chega devagar, sem se notar."
              onchange={(v) => ajustar('estab', { velocidade_zoom: v }, 'Velocidade do zoom')} />
            <Deslizante rotulo="Zoom base" min={100} max={150} valor={e.zoom_base ?? 110} padrao={110} formato={(v) => v + '%'}
              dica="O zoom nos trechos calmos. Mais baixo = mais abertura (o motor só aproxima o necessário)."
              onchange={(v) => ajustar('estab', { zoom_base: v }, 'Zoom base')} />
            <Deslizante rotulo="Zoom máximo nos apertos" min={100} max={200} valor={e.zoom_max ?? 150} padrao={150} formato={(v) => v + '%'}
              dica="Até onde o zoom pode ir nos trancos para segurar a suavidade."
              onchange={(v) => ajustar('estab', { zoom_max: v }, 'Zoom máximo nos apertos')} />
            <Deslizante rotulo="Firmeza do horizonte" valor={e.firmeza_horizonte ?? 33} padrao={33} formato={(v) => v}
              dica="Quanto o giro em volta da lente (as balançadas do horizonte) é segurado a mais que os outros movimentos."
              onchange={(v) => ajustar('estab', { firmeza_horizonte: v }, 'Firmeza do horizonte')} />
            <Deslizante rotulo="Nivelar horizonte" valor={e.nivelar ?? 0} padrao={0} formato={(v) => v + '%'}
              dica="100% deixa o horizonte sempre reto; 50% tira metade da inclinação."
              onchange={(v) => ajustar('estab', { nivelar: v }, 'Nivelar horizonte')} />
            <Deslizante rotulo="Correção de lente" valor={e.correcao_lente} padrao={100} formato={(v) => v + '%'}
              dica="100% deixa as linhas retas. 0% mantém o olho de peixe da câmera."
              onchange={(v) => ajustar('estab', { correcao_lente: v }, 'Correção de lente')} />
            <div class="linha-t"><div><b>Anti-jello</b><div class="muted">Corrige a gelatina (vibração da hélice) linha a linha, com o giro de alta taxa da câmera.</div></div>
              <Toggle ligado={e.anti_jello ?? true} onchange={(v) => ajustar('estab', { anti_jello: v }, 'Anti-jello')} /></div>
            <div class="linha-t"><div><b>Recorte fixo</b><div class="muted">Um zoom só para o vídeo todo, sem "respirar".</div></div>
              <Toggle ligado={e.corte_estatico} onchange={(v) => ajustar('estab', { corte_estatico: v }, 'Recorte fixo')} /></div>
            {:else}
            <Deslizante rotulo="Uniformidade" valor={e.uniformidade} padrao={60} formato={(v) => v}
              dica="Quanto o movimento é suavizado. Alto = mais liso (como um gimbal); baixo = mais fiel ao movimento real."
              onchange={(v) => ajustar('estab', { uniformidade: v }, 'Uniformidade')} />
            <Deslizante rotulo="Velocidade do recorte" valor={e.velocidade_corte} padrao={50} formato={(v) => v}
              dica="Quão rápido o zoom automático acompanha. Alto = recorta menos, mas o zoom mexe mais."
              onchange={(v) => ajustar('estab', { velocidade_corte: v }, 'Velocidade do recorte')} />
            <Deslizante rotulo="Correção de lente" valor={e.correcao_lente} padrao={100} formato={(v) => v + '%'}
              dica="100% deixa as linhas retas. 0% mantém o olho de peixe da câmera."
              onchange={(v) => ajustar('estab', { correcao_lente: v }, 'Correção de lente')} />
            <div class="linha-t"><div><b>Nivelar horizonte</b><div class="muted">Mantém o horizonte reto mesmo quando a câmera inclina.</div></div>
              <Toggle ligado={e.horizonte} onchange={(v) => ajustar('estab', { horizonte: v }, 'Nivelar horizonte')} /></div>
            <div class="linha-t"><div><b>Recorte fixo</b><div class="muted">Um zoom só para o vídeo todo, sem "respirar".</div></div>
              <Toggle ligado={e.corte_estatico} onchange={(v) => ajustar('estab', { corte_estatico: v }, 'Recorte fixo')} /></div>
            {/if}
          {:else if aba === 'cor'}
            <div class="linha-t"><div><b>Exportar com cor</b><div class="muted">O vídeo já sai estabilizado e com cor, num arquivo só. Desligado, sai em Log (para colorir depois).</div></div>
              <Toggle ligado={cor.ativa} onchange={(v) => ajustar('cor', { ativa: v }, v ? 'Cor ligada' : 'Cor desligada')} /></div>
            <div class="cores" class:desligada={!cor.ativa}>
              {#each COR as [k, rot, mn, mx, passo, fmt, padrao, dica]}
                {#if k === 'temperatura'}
                  <Deslizante rotulo={rot} {dica} min={0} max={100} passo={0.5} valor={kParaU(cor.temperatura ?? 6500)} padrao={kParaU(6500)}
                    formato={(u) => `${uParaK(u)} K`} onvivo={(u) => corAoVivo(k, u)} onchange={(u) => corSalva(k, u, rot)} />
                {:else}
                  <Deslizante rotulo={rot} {dica} min={mn} max={mx} {passo} valor={cor[k] ?? padrao} {padrao} formato={fmt}
                    onvivo={(v) => corAoVivo(k, +v)} onchange={(v) => corSalva(k, +v, rot)} />
                {/if}
              {/each}
              <div class="bloco">
                <span class="rot">LUT</span>
                <div class="luts">
                  <select class="sel" value={cor.lut || ''} aria-label="LUT"
                    onchange={(ev) => ajustar('cor', { lut: ev.currentTarget.value }, ev.currentTarget.value ? `LUT ${nomeLut(ev.currentTarget.value)}` : 'Sem LUT')}>
                    <option value="">Nenhum</option>
                    {#each [...new Set([...(app.luts || []), ...(cor.lut ? [cor.lut] : [])])] as f}<option value={f}>{nomeLut(f)}</option>{/each}
                  </select>
                  <Botao tipo="sutil" icone="abrir" onclick={carregarLut} desativado={carregandoLut}>{carregandoLut ? 'Carregando…' : 'Carregar LUT…'}</Botao>
                </div>
                {#if cor.lut}
                  <Seg rotulo="Entrada do LUT" opcoes={[['rec709', 'Criativo (por cima da cor)'], ['log', 'Conversão do Log']]} valor={cor.lut_entrada || 'rec709'}
                    onchange={(v) => ajustar('cor', { lut_entrada: v }, v === 'log' ? 'LUT converte o Log' : 'LUT criativo')} />
                  <Deslizante rotulo="Intensidade do LUT" min={0} max={100} valor={cor.lut_pct ?? 100} padrao={100} formato={(v) => `${Math.round(v)}%`}
                    dica="Criativo: vai por cima da imagem já com cor (e dos ajustes acima). Conversão do Log: troca a conversão da câmera (Log → Rec.709) pelo seu LUT; os ajustes de exposição e balanço continuam valendo."
                    onvivo={(v) => corAoVivo('lut_pct', +v)} onchange={(v) => corSalva('lut_pct', +v, 'Intensidade do LUT')} />
                {/if}
              </div>
              <div class="linha-b">
                <Botao tipo="sutil" icone="refazer" onclick={() => ajustar('cor', Object.fromEntries(COR.map(([k, , , , , , p]) => [k, p]).concat([['look', ''], ['lut', '']])), 'Cor neutra')}>Neutro</Botao>
              </div>
            </div>
          {:else}
            <div class="linha-t"><div><b>Remover decolagem e pouso</b><div class="muted">Para vídeo de drone: começa 2,5 s depois de sair do chão e termina 2,5 s antes de tocar o chão. O tempo com o motor ligado parado no chão fica de fora.</div></div>
              <Toggle ligado={ajustes.corte?.auto} onchange={(v) => ajustar('corte', { auto: v }, 'Remover decolagem e pouso')} /></div>
            {#if corteAuto?.in_ms != null}
              <p class="muted num">Decolou em {tempo((corteAuto.decolou_ms ?? corteAuto.in_ms) / 1000)} e pousou em {tempo((corteAuto.pousou_ms ?? corteAuto.out_ms) / 1000)} · o vídeo vai de {tempo(corteAuto.in_ms / 1000)} a {tempo(corteAuto.out_ms / 1000)}</p>
            {/if}
            {#if modo === 'clipe'}<p class="muted">Para marcar à mão, arraste as alças na linha do tempo do visor (ou aperte I e O). Para vários cortes do mesmo vídeo, use "+ Corte" (ou N): cada corte sai num arquivo.</p>{/if}
          {/if}
        </div>
      {/key}
    </div>


<style>
  .abas { padding: 14px 20px 0; }
  .painel { flex: 1; overflow: auto; padding: 10px 20px 16px; }
  .conteudo { display: flex; flex-direction: column; gap: 18px; padding-top: 8px; }
  .bloco { display: flex; flex-direction: column; gap: 8px; }
  .luts { display: flex; gap: 8px; align-items: center; }
  .sel { flex: 1; min-width: 0; background: var(--surf); color: var(--texto); border: 1px solid var(--linha); border-radius: 8px;
    padding: 6px 8px; font: inherit; font-size: 13px; }
  .rot { font-size: 12px; font-weight: 650; color: var(--muted); letter-spacing: .01em; }
  .bloco :global(.seg) { align-self: flex-start; }
  .nota { font-size: 12.5px; line-height: 1.45; color: var(--muted); background: var(--surf); border: 1px solid var(--linha); border-radius: 10px; padding: 10px 12px; }
  .nota b { color: var(--texto); }
  .nota-b { display: flex; gap: 8px; margin-top: 10px; }
  .predefs { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .pd { display: inline-flex; align-items: center; border: 1px solid var(--linha); border-radius: 999px; background: var(--surf);
    transition: border-color var(--rapido, .15s), background var(--rapido, .15s); }
  .pd.on { border-color: var(--violeta); background: rgba(139, 92, 246, .14); }
  .pd button { background: none; border: 0; color: var(--texto); cursor: pointer; font: inherit; }
  .pd-n { padding: 5px 4px 5px 12px; font-size: 12.5px; font-weight: 600; }
  .pd-x { padding: 5px 9px 5px 4px; color: var(--muted) !important; display: inline-flex; opacity: .6; }
  .pd-x:hover { opacity: 1; }
  .pd-novo { display: inline-flex; align-items: center; gap: 5px; padding: 5px 12px; border-radius: 999px; font: inherit; font-size: 12.5px;
    border: 1px dashed var(--linha); background: none; color: var(--muted); cursor: pointer; }
  .pd-novo:hover { color: var(--texto); border-color: var(--muted); }
  .pd-in { font: inherit; font-size: 12.5px; padding: 5px 10px; border-radius: 8px; border: 1px solid var(--linha); background: var(--surf); color: var(--texto); width: 170px; }
  .cores { display: flex; flex-direction: column; gap: 16px; transition: opacity var(--medio); }
  .cores.desligada { opacity: .45; }
  .linha-b { display: flex; justify-content: flex-end; }
  .linha-t { display: flex; justify-content: space-between; align-items: center; gap: 16px; }
  .linha-t .muted { font-size: 12.5px; }
  p { margin: 0; }
</style>
