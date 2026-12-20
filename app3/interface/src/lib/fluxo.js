// O original lido a partir da agulha (como o Gyroflow lê): o núcleo entrega pedaços de 12 quadros e eles entram
// direto no <video>. Vale para qualquer ponto do vídeo, sem esperar vídeo leve nenhum ficar pronto.
import { get, trecho } from './api.js'

const ADIANTE_S = 6     // quanto deixa pronto à frente da agulha, tocando
const PARADO_S = 1      // e com a agulha parada: o cartão fica livre para o giro
const COMECO_S = 0.6    // tocando, o começo entra junto: com um pedaço só o player arranca e para logo em seguida
const ATRAS_S = 30      // o que já passou e continua guardado
const JUNTOS = 3        // pedaços pedidos ao mesmo tempo

export const temFluxo = typeof MediaSource !== 'undefined'
// pronto: o vídeo já estabilizado, em vez do original (o tempo conta do começo dele)
export const pedirFluxo = (id, ms, pronto) => get('previa/fluxo', { id, ms: Math.round(ms), ...(pronto ? { pronto: 1 } : {}) })

export class Fluxo {
  constructor(info, seg, falhou) {
    this.info = info
    this.falhou = falhou
    this.alvo = seg
    this.tem = new Set()
    this.vindo = new Map()      // pedaço -> { p: Promise, c: AbortController }
    this.morto = false
    this.ms = new MediaSource()
    this.src = URL.createObjectURL(this.ms)
    this.ms.addEventListener('sourceopen', () => this._abrir().catch((e) => this._erro(e)), { once: true })
  }

  seg(i) { return (i * this.info.g * this.info.den) / this.info.num }
  indice(s) { return Math.max(0, Math.min(this.info.total - 1, Math.floor((s * this.info.num) / this.info.den / this.info.g + 1e-6))) }

  async _abrir() {
    URL.revokeObjectURL(this.src)
    this.ms.duration = this.seg(this.info.total)
    this.sb = this.ms.addSourceBuffer(`video/mp4; codecs="${this.info.codec}"`)
    await this._por(await (await trecho(this.info, -1, 0)).arrayBuffer())
    this.ir(this.alvo)
  }

  // a agulha está aqui: garante os pedaços dela em diante
  ir(s) {
    this.alvo = s
    const a = this.indice(s), b = a + this._adiante()
    for (const [i, v] of this.vindo) if (i < a || i > b) { v.c.abort(); this.vindo.delete(i) }
    this._girar()
  }

  _adiante() { return Math.ceil((this.tocando ? ADIANTE_S : PARADO_S) / this.seg(1)) + 1 }

  async _girar() {
    if (this.girando || !this.sb || this.morto) return
    this.girando = true
    try {
      while (!this.morto) {
        const a = this.indice(this.alvo), fim = Math.min(this.info.total, a + this._adiante())
        let i = a
        while (i < fim && this.tem.has(i)) i++
        if (i >= fim) {
          if (fim === this.info.total && this.ms.readyState === 'open' && !this.sb.updating) this.ms.endOfStream()
          break
        }
        for (let j = i, n = 0; j < fim && n < JUNTOS; j++) if (!this.tem.has(j)) { this._buscar(j, i); n++ }
        const b = await this.vindo.get(i).p
        if (b && b !== 'fim' && this.tocando && i === this.indice(this.alvo)) {
          const m = Math.min(this.info.total, i + Math.ceil(COMECO_S / this.seg(1)))
          for (let j = i + 1; j < m; j++) if (!this.tem.has(j)) this._buscar(j, i)
          await Promise.all([...this.vindo].filter(([j]) => j > i && j < m).map(([, v]) => v.p))
        }
        this.vindo.delete(i)
        if (this.morto) break
        if (b === 'fim') { this.info.total = Math.max(1, i); continue }
        if (b) { await this._por(b); this.tem.add(i); await this._soltar() }
      }
    } catch (e) { this._erro(e) } finally { this.girando = false }
  }

  _buscar(i, de) {
    if (this.vindo.has(i)) return
    const c = new AbortController()
    const p = trecho(this.info, i, de, c.signal).then(async (r) => {
      if (r.status === 204) return 'fim'
      if (r.status === 202) return null           // a agulha já estava em outro lugar
      if (!r.ok) throw new Error('a leitura parou')
      return r.arrayBuffer()
    }).catch((e) => { if (c.signal.aborted) return null; throw e })
    p.catch(() => {})                             // quem trata é o _girar, quando chegar a vez dele
    this.vindo.set(i, { p, c })
  }

  _espera(fn) {
    return new Promise((ok, nao) => {
      const sai = (f) => () => { this.sb.removeEventListener('updateend', fim); this.sb.removeEventListener('error', mal); f() }
      const fim = sai(ok), mal = sai(() => nao(new Error('pedaço recusado')))
      this.sb.addEventListener('updateend', fim)
      this.sb.addEventListener('error', mal)
      try { fn() } catch (e) { sai(() => nao(e))() }
    })
  }

  async _por(b) {
    try { await this._espera(() => this.sb.appendBuffer(b)) } catch (e) {
      if (e.name !== 'QuotaExceededError') throw e
      await this._soltar(2)
      await this._espera(() => this.sb.appendBuffer(b))
    }
  }

  // memória: longe da agulha sai (os pedaços continuam no disco, voltam na hora)
  async _soltar(atras = ATRAS_S) {
    const a = this.indice(this.alvo - atras), b = this.indice(this.alvo + ATRAS_S + ADIANTE_S)
    const fora = [...this.tem].filter((i) => i < a || i > b)
    if (fora.length < 24 && atras === ATRAS_S) return
    if (fora.some((i) => i < a)) await this._espera(() => this.sb.remove(0, this.seg(a)))
    if (fora.some((i) => i > b)) await this._espera(() => this.sb.remove(this.seg(b + 1), Infinity))
    fora.forEach((i) => this.tem.delete(i))
  }

  _erro(e) {
    if (this.morto) return
    this.fechar()
    this.falhou(e)
  }

  fechar() {
    this.morto = true
    for (const v of this.vindo.values()) v.c.abort()
    this.vindo.clear()
  }
}
