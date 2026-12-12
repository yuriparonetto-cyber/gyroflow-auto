<script>
  // Passar o mouse na miniatura percorre o vídeo (como no Resolve): da esquerda (início) à direita (fim).
  // Usa a tira de quadros que o núcleo faz uma vez por vídeo (um JPG só): nada decodifica enquanto o mouse anda.
  import { arquivo } from '../lib/api.js'
  // src: caminho da tira; n: quadros nela; aspecto: largura/altura do vídeo; caixa: onde o quadro aparece (% da área)
  let { src, n = 60, aspecto = 16 / 9, caixa = { w: 100, h: 100 }, ativo = $bindable(false), pos = $bindable(0) } = $props()
  let i = $state(null)
  let W = $state(0), H = $state(0)
  let pronto = $state(false)
  const url = $derived(src ? arquivo(src) : null)
  // carrega a tira só na primeira vez que o mouse entra (a lista pode ter centenas de vídeos)
  let pedido = false
  function carregar() {
    if (pedido || !url) return
    pedido = true
    const img = new Image()
    img.onload = () => { pronto = true }
    img.src = url
  }
  function mover(e) {
    if (!url) return
    carregar()
    const r = e.currentTarget.getBoundingClientRect()
    const x = Math.min(0.9999, Math.max(0, (e.clientX - r.left) / r.width))
    i = Math.floor(x * n)
    pos = x
    ativo = true
  }
  function sair() { i = null; ativo = false }
  // "cover" dentro da caixa: o quadro preenche e corta o que sobra, centralizado (igual à miniatura parada)
  const fw = $derived(Math.max(W, H * aspecto))
  const fh = $derived(fw / aspecto)
</script>

<div class="area" role="presentation" onpointermove={mover} onpointerenter={mover} onpointerleave={sair}>
  {#if i !== null && pronto}
    <div class="caixa" style:width="{caixa.w}%" style:height="{caixa.h}%" bind:clientWidth={W} bind:clientHeight={H}>
      <div class="quadro" style:background-image="url({url})"
        style:background-size="{n * fw}px {fh}px"
        style:background-position="{-(i * fw) + (W - fw) / 2}px {(H - fh) / 2}px"></div>
    </div>
    <div class="trilho"><div class="cheio" style:transform="scaleX({pos})"></div></div>
  {/if}
</div>

<style>
  .area { position: absolute; inset: 0; z-index: 0; }
  .caixa { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); overflow: hidden; border-radius: inherit; }
  .quadro { position: absolute; inset: 0; background-repeat: no-repeat; }
  /* progresso fino na base, como o "skimming" de editor: trilho translúcido e o trecho percorrido em branco */
  .trilho { position: absolute; left: 0; right: 0; bottom: 0; height: 3px; pointer-events: none;
    background: rgba(255, 255, 255, .16); animation: surge 160ms ease-out; }
  .cheio { height: 100%; transform-origin: left; background: rgba(255, 255, 255, .92);
    box-shadow: 0 0 8px rgba(255, 255, 255, .45); }
  @keyframes surge { from { opacity: 0; } }
  @media (prefers-reduced-motion: reduce) { .trilho { animation: none; } }
</style>
