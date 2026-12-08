<script>
  // Controle deslizante: mostra o valor ao vivo; avisa (onchange) ao soltar, e de leve enquanto arrasta (onvivo)
  let { rotulo, valor, min = 0, max = 100, passo = 1, formato = (v) => v, onchange, onvivo, dica = '', padrao = null } = $props()
  let v = $state(valor)
  let arrastando = false
  $effect(() => { if (!arrastando) v = valor })
  const pct = $derived(((v - min) / (max - min)) * 100)
  function solta() { arrastando = false; if (v !== valor) onchange?.(v) }
</script>
<div class="d" title={dica}>
  <div class="topo">
    <span>{rotulo}</span>
    <button class="val num" ondblclick={() => { if (padrao !== null) { v = padrao; onchange?.(padrao) } }}
      title={padrao !== null ? 'Clique duas vezes para voltar ao padrão' : ''}>{formato(v)}</button>
  </div>
  <input type="range" {min} {max} step={passo} bind:value={v} style:--p="{pct}%"
    onpointerdown={() => (arrastando = true)} oninput={() => onvivo?.(v)} onpointerup={solta} onkeyup={solta} onblur={solta} />
</div>
<style>
  .d { display: flex; flex-direction: column; gap: 6px; }
  .topo { display: flex; justify-content: space-between; align-items: baseline; font-size: 13px; }
  .topo span { color: var(--muted); font-weight: 550; }
  .val { background: var(--bg2); border: 1px solid var(--linha); border-radius: 7px; padding: 1px 8px; color: var(--texto); font-weight: 700; font-size: 12.5px; min-width: 44px; text-align: center; }
  input { -webkit-appearance: none; appearance: none; width: 100%; height: 22px; background: transparent; margin: 0; }
  input::-webkit-slider-runnable-track { height: 5px; border-radius: 99px;
    background: linear-gradient(90deg, var(--violeta), var(--ciano)) 0 / var(--p) 100% no-repeat, var(--surf3); }
  input::-webkit-slider-thumb { -webkit-appearance: none; width: 16px; height: 16px; border-radius: 50%; background: #fff; margin-top: -5.5px;
    box-shadow: 0 0 0 4px rgba(139, 92, 246, 0), 0 2px 6px rgba(0, 0, 0, .55); transition: transform var(--rapido) var(--mola); }
  input:hover::-webkit-slider-thumb { box-shadow: 0 0 0 5px rgba(139, 92, 246, .22), 0 2px 6px rgba(0, 0, 0, .55); }
  input:active::-webkit-slider-thumb { transform: scale(1.15); box-shadow: 0 0 0 7px rgba(139, 92, 246, .28), 0 2px 6px rgba(0, 0, 0, .55); }
</style>
