<script>
  // Ícones próprios em traço (24x24)
  let { nome, tam = 18, traco = 1.8 } = $props()
  const P = {
    inicio: 'M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z',
    pasta: 'M3 6.5A1.5 1.5 0 0 1 4.5 5h4l2 2h9A1.5 1.5 0 0 1 21 8.5v9A1.5 1.5 0 0 1 19.5 19h-15A1.5 1.5 0 0 1 3 17.5z',
    fila: 'M4 6h16M4 12h16M4 18h10',
    relogio: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zm0 4v5l3 2',
    ajustes: 'M4 7h10M18 7h2M4 17h4M12 17h8M14 4v6M8 14v6',
    play: 'M8 5.5v13l11-6.5z',
    pausa: 'M8 5v14M16 5v14',
    x: 'M6 6l12 12M18 6 6 18',
    ok: 'M5 12.5l4.5 4.5L19 7',
    mais: 'M12 5v14M5 12h14',
    cartao: 'M7 3h8l4 4v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM10 3v4M13 3v4M16 4v3',
    ejetar: 'M12 5l7 9H5zM5 19h14',
    refazer: 'M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6',
    abrir: 'M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5',
    seta: 'M9 6l6 6-6 6',
    filme: 'M4 5h16v14H4zM4 9h16M4 15h16M8 5v14M16 5v14',
    alerta: 'M12 4 2.5 20h19zM12 10v4.5M12 17.5v.5',
    brilho: 'M12 3v3M12 18v3M3 12h3M18 12h3M6 6l2 2M16 16l2 2M6 18l2-2M16 8l2-2M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z',
    giro: 'M12 3a9 9 0 0 1 9 9M12 21a9 9 0 0 1-9-9M16 3l-4 0 0 4M8 21h4v-4',
    levar: 'M12 3v11M7.5 9.5 12 14l4.5-4.5M5 16v3.5a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V16',
    lixo: 'M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3',
    copiar: 'M8 8h11v11H8zM5 16V5h11',
    camera: 'M4 8h3l2-3h6l2 3h3v11H4zM12 10a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z',
  }
</script>
<svg width={tam} height={tam} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width={traco}
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d={P[nome] || ''} />
</svg>
