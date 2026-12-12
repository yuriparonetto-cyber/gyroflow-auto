// estabgpu — exportação do motor FlowFPV numa passada só, na placa de vídeo (Metal):
// lê o vídeo uma vez, estabiliza (com anti-jello por faixas de linhas), aplica o LUT de cor (opcional)
// e grava H.265 10-bit uma vez. Áudio copiado sem recodificar. Código próprio do FlowFPV.
// Uso: estabgpu <entrada> <saida.mp4> <trajeto.bin> <Mbps> [--lut arq.cube] [--de ms] [--ate ms] [--progresso]
import AVFoundation
import Foundation
import Metal

func falha(_ m: String) -> Never {
    FileHandle.standardError.write((m + "\n").data(using: .utf8)!)
    exit(1)
}

// ---------- argumentos ----------
let a = CommandLine.arguments
if a.count < 5 { falha("uso: estabgpu <entrada> <saida.mp4> <trajeto.bin> <Mbps> [--lut x.cube] [--de ms] [--ate ms] [--progresso]") }
let entrada = URL(fileURLWithPath: a[1]), saida = URL(fileURLWithPath: a[2])
let mbps = Double(a[4]) ?? 100
func opcao(_ nome: String) -> String? {
    if let i = a.firstIndex(of: nome), i + 1 < a.count { return a[i + 1] }
    return nil
}
let caminhoLut = opcao("--lut")
let deMs = Double(opcao("--de") ?? "") ?? -1
let ateMs = Double(opcao("--ate") ?? "") ?? -1
let progresso = a.contains("--progresso")

// ---------- trajeto (gravado pelo nucleo/motor.py) ----------
guard let bin = FileManager.default.contents(atPath: a[3]), bin.count > 64 else { falha("trajeto ilegível") }
func i32(_ o: Int) -> Int { Int(bin.subdata(in: o..<o + 4).withUnsafeBytes { $0.load(as: Int32.self) }) }
func f32(_ o: Int) -> Float { bin.subdata(in: o..<o + 4).withUnsafeBytes { $0.load(as: Float.self) } }
if String(data: bin.prefix(5), encoding: .ascii) != "FFPV1" { falha("trajeto: formato desconhecido") }
let nQ = i32(8), nF = i32(12), nTab = i32(16)
let oW = i32(28), oH = i32(32), calW = i32(36), calH = i32(40)
let fx = f32(44), cx = f32(48), cy = f32(52), thetaMax = f32(56), uMax = f32(60)
let nInv = uMax > 0 ? 1024 : 0
let fonteW = i32(20)
var off = 64
let tabela: [Float] = (0..<nTab).map { f32(off + 4 * $0) }
off += 4 * nTab
let inversa: [Float] = nInv > 0 ? (0..<nInv).map { f32(off + 4 * $0) } : [0]
off += 4 * nInv
let porQuadro = 2 + nF * 9
let quadros: [Float] = bin.subdata(in: off..<off + 4 * porQuadro * nQ).withUnsafeBytes { Array($0.bindMemory(to: Float.self)) }
if quadros.count != porQuadro * nQ { falha("trajeto incompleto") }
let tempos: [Float] = (0..<nQ).map { quadros[$0 * porQuadro] }

// ---------- LUT ----------
func lerCube(_ caminho: String) -> (Int, [Float]) {
    guard let txt = try? String(contentsOfFile: caminho, encoding: .utf8) else { falha("LUT ilegível: \(caminho)") }
    var n = 0
    var v: [Float] = []
    for linha in txt.split(whereSeparator: \.isNewline) {
        let l = linha.trimmingCharacters(in: .whitespaces)
        if l.isEmpty || l.hasPrefix("#") { continue }
        let partes = l.split(whereSeparator: { $0 == " " || $0 == "\t" })
        if l.uppercased().hasPrefix("LUT_3D_SIZE") { n = Int(partes.last ?? "0") ?? 0; continue }
        guard let c = l.first, c.isNumber || c == "-" || c == "." else { continue }
        let p = partes.compactMap { Float($0) }
        if p.count >= 3 { v += [p[0], p[1], p[2], 1] }
    }
    if n < 2 || v.count != n * n * n * 4 { falha("LUT inválido") }
    return (n, v)
}

// ---------- Metal ----------
guard let dev = MTLCreateSystemDefaultDevice(), let fila = dev.makeCommandQueue() else { falha("sem placa de vídeo (Metal)") }
let fonteShader = """
#include <metal_stdlib>
using namespace metal;
struct Par { float base; float fov; float cx; float cy; float calW; float calH; float thetaMax; float uMax; int nTab; int nF; int oW; int oH; int usaLut; int nInv; };
float raio(float th, constant Par& p, device const float* tab) {
    float x = th / p.thetaMax * float(p.nTab - 1);
    int i = clamp(int(floor(x)), 0, p.nTab - 2);
    return tab[i] + (tab[i + 1] - tab[i]) * (x - float(i));
}
float2 fonte(float3 v, int b, constant Par& p, device const float* R, device const float* tab) {
    device const float* m = R + b * 9;
    float3 r = float3(m[0]*v.x + m[1]*v.y + m[2]*v.z, m[3]*v.x + m[4]*v.y + m[5]*v.z, m[6]*v.x + m[7]*v.y + m[8]*v.z);
    float rxy = length(r.xy);
    float th = min(atan2(rxy, r.z), p.thetaMax);
    float2 s = float2(p.cx, p.cy) + r.xy / max(rxy, 1e-9) * raio(th, p, tab);
    return s / float2(p.calW, p.calH);
}
kernel void deformar(texture2d<float, access::sample> Y [[texture(0)]], texture2d<float, access::sample> C [[texture(1)]],
                     texture3d<float, access::sample> lut [[texture(2)]], texture2d<half, access::write> out [[texture(3)]],
                     constant Par& p [[buffer(0)]], device const float* R [[buffer(1)]], device const float* tab [[buffer(2)]],
                     device const float* inv [[buffer(3)]], uint2 g [[thread_position_in_grid]]) {
    if (g.x >= uint(p.oW) || g.y >= uint(p.oH)) return;
    constexpr sampler sm(coord::normalized, address::clamp_to_edge, filter::linear);
    float2 o = (float2(g) + 0.5) / float2(p.oW, p.oH) - 0.5;
    float2 u = o * float2(p.oW, p.oH) / (p.base / p.fov);
    if (p.nInv > 0) {   // correção de lente parcial: raio da saída -> ângulo pela tabela
        float n = length(u);
        float x = min(n, p.uMax) / p.uMax * float(p.nInv - 1);
        int i = clamp(int(floor(x)), 0, p.nInv - 2);
        float th = inv[i] + (inv[i + 1] - inv[i]) * (x - float(i));
        u = u / max(n, 1e-12) * tan(th);
    }
    float3 v = float3(u, 1.0);
    int b = p.nF / 2;
    float2 uv = fonte(v, b, p, R, tab);
    for (int k = 0; k < 2; k++) {
        b = clamp(int(round(uv.y * float(p.nF - 1))), 0, p.nF - 1);
        uv = fonte(v, b, p, R, tab);
    }
    float y = Y.sample(sm, uv).r;
    float2 cbcr = C.sample(sm, uv).rg - 0.5;
    // YCbCr (BT.709, faixa cheia) -> RGB
    float3 rgb = clamp(float3(y + 1.5748 * cbcr.y, y - 0.187324 * cbcr.x - 0.468124 * cbcr.y, y + 1.8556 * cbcr.x), 0.0, 1.0);
    if (p.usaLut != 0) {
        float n = float(lut.get_width());
        rgb = lut.sample(sm, rgb * (n - 1.0) / n + 0.5 / n).rgb;
    }
    out.write(half4(half3(rgb), 1.0h), g);
}
kernel void para_yuv(texture2d<half, access::read> rgb [[texture(0)]], texture2d<float, access::write> Y [[texture(1)]],
                     texture2d<float, access::write> C [[texture(2)]], uint2 g [[thread_position_in_grid]]) {
    uint2 t = uint2(rgb.get_width(), rgb.get_height());
    if (g.x * 2 >= t.x || g.y * 2 >= t.y) return;
    float3 soma = 0;
    for (uint dy = 0; dy < 2; dy++) for (uint dx = 0; dx < 2; dx++) {
        uint2 q = min(g * 2 + uint2(dx, dy), t - 1);
        float3 c = float3(rgb.read(q).rgb);
        Y.write(float4(dot(c, float3(0.2126, 0.7152, 0.0722)), 0, 0, 1), q);
        soma += c;
    }
    float3 c = soma / 4.0;
    float yy = dot(c, float3(0.2126, 0.7152, 0.0722));
    C.write(float4((c.b - yy) / 1.8556 + 0.5, (c.r - yy) / 1.5748 + 0.5, 0, 1), g);
}
"""
let lib: MTLLibrary
do { lib = try dev.makeLibrary(source: fonteShader, options: nil) } catch { falha("shader: \(error)") }
guard let fDef = lib.makeFunction(name: "deformar"), let fYuv = lib.makeFunction(name: "para_yuv"),
      let pDef = try? dev.makeComputePipelineState(function: fDef), let pYuv = try? dev.makeComputePipelineState(function: fYuv)
else { falha("shader: pipeline") }
var cache: CVMetalTextureCache? = nil
CVMetalTextureCacheCreate(nil, nil, dev, nil, &cache)
guard let texCache = cache else { falha("Metal: cache de texturas") }

var lutTex: MTLTexture
if let cl = caminhoLut {
    let (n, v) = lerCube(cl)
    let d = MTLTextureDescriptor()
    d.textureType = .type3D; d.pixelFormat = .rgba32Float; d.width = n; d.height = n; d.depth = n; d.usage = .shaderRead
    guard let t = dev.makeTexture(descriptor: d) else { falha("Metal: LUT") }
    v.withUnsafeBytes { t.replace(region: MTLRegionMake3D(0, 0, 0, n, n, n), mipmapLevel: 0, slice: 0, withBytes: $0.baseAddress!,
                                  bytesPerRow: n * 16, bytesPerImage: n * n * 16) }
    lutTex = t
} else {
    let d = MTLTextureDescriptor()
    d.textureType = .type3D; d.pixelFormat = .rgba32Float; d.width = 2; d.height = 2; d.depth = 2; d.usage = .shaderRead
    lutTex = dev.makeTexture(descriptor: d)!
}
let rgbDesc = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .rgba16Float, width: oW, height: oH, mipmapped: false)
rgbDesc.usage = [.shaderRead, .shaderWrite]; rgbDesc.storageMode = .private
guard let rgbTex = dev.makeTexture(descriptor: rgbDesc) else { falha("Metal: textura") }
let tabBuf = dev.makeBuffer(bytes: tabela, length: 4 * nTab)!
let invBuf = dev.makeBuffer(bytes: inversa, length: 4 * inversa.count)!

struct Par { var base, fov, cx, cy, calW, calH, thetaMax, uMax: Float; var nTab, nF, oW, oH, usaLut, nInv: Int32 }

func textura(_ pb: CVPixelBuffer, plano: Int, fmt: MTLPixelFormat) -> MTLTexture? {
    var t: CVMetalTexture? = nil
    let w = CVPixelBufferGetWidthOfPlane(pb, plano), h = CVPixelBufferGetHeightOfPlane(pb, plano)
    CVMetalTextureCacheCreateTextureFromImage(nil, texCache, pb, nil, fmt, w, h, plano, &t)
    return t.flatMap { CVMetalTextureGetTexture($0) }
}

// ---------- leitura e escrita ----------
let ativo = AVURLAsset(url: entrada)
let sem = DispatchSemaphore(value: 0)
var trilhasV: [AVAssetTrack] = [], trilhasA: [AVAssetTrack] = []
var duracao = CMTime.zero, transf = CGAffineTransform.identity, fps: Float = 30
Task {
    trilhasV = (try? await ativo.loadTracks(withMediaType: .video)) ?? []
    trilhasA = (try? await ativo.loadTracks(withMediaType: .audio)) ?? []
    duracao = (try? await ativo.load(.duration)) ?? .zero
    if let t = trilhasV.first {
        transf = (try? await t.load(.preferredTransform)) ?? .identity
        fps = (try? await t.load(.nominalFrameRate)) ?? 30
    }
    sem.signal()
}
sem.wait()
guard let tv = trilhasV.first else { falha("sem vídeo em \(entrada.path)") }
guard let leitor = try? AVAssetReader(asset: ativo) else { falha("não abriu \(entrada.path)") }
let inicio = deMs >= 0 ? CMTime(seconds: deMs / 1000, preferredTimescale: 600000) : .zero
if deMs >= 0 || ateMs >= 0 {
    let fim = ateMs >= 0 ? CMTime(seconds: ateMs / 1000, preferredTimescale: 600000) : duracao
    leitor.timeRange = CMTimeRange(start: inicio, end: fim)
}
let fmt10 = kCVPixelFormatType_420YpCbCr10BiPlanarFullRange
let saidaV = AVAssetReaderTrackOutput(track: tv, outputSettings: [
    kCVPixelBufferPixelFormatTypeKey as String: fmt10, kCVPixelBufferMetalCompatibilityKey as String: true])
saidaV.alwaysCopiesSampleData = false
leitor.add(saidaV)
var saidaA: AVAssetReaderTrackOutput? = nil
if let ta = trilhasA.first {
    let o = AVAssetReaderTrackOutput(track: ta, outputSettings: nil)
    if leitor.canAdd(o) { leitor.add(o); saidaA = o }
}
try? FileManager.default.removeItem(at: saida)
guard let escritor = try? AVAssetWriter(outputURL: saida, fileType: .mp4) else { falha("não criou \(saida.path)") }
var props: [String: Any] = [:]
if caminhoLut != nil {
    props = [AVVideoColorPrimariesKey: AVVideoColorPrimaries_ITU_R_709_2,
             AVVideoTransferFunctionKey: AVVideoTransferFunction_ITU_R_709_2,
             AVVideoYCbCrMatrixKey: AVVideoYCbCrMatrix_ITU_R_709_2]
}
var cfg: [String: Any] = [
    AVVideoCodecKey: AVVideoCodecType.hevc, AVVideoWidthKey: oW, AVVideoHeightKey: oH,
    AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: Int(mbps * 1_000_000),
                                      AVVideoProfileLevelKey: "HEVC_Main10_AutoLevel",
                                      AVVideoExpectedSourceFrameRateKey: Int(fps.rounded())]]
if !props.isEmpty { cfg[AVVideoColorPropertiesKey] = props }
let entV = AVAssetWriterInput(mediaType: .video, outputSettings: cfg)
entV.expectsMediaDataInRealTime = false
entV.transform = transf
let adaptador = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: entV, sourcePixelBufferAttributes: [
    kCVPixelBufferPixelFormatTypeKey as String: fmt10, kCVPixelBufferWidthKey as String: oW,
    kCVPixelBufferHeightKey as String: oH, kCVPixelBufferMetalCompatibilityKey as String: true])
escritor.add(entV)
var entA: AVAssetWriterInput? = nil
if saidaA != nil, let ta = trilhasA.first {
    var dica: CMFormatDescription? = nil
    let s3 = DispatchSemaphore(value: 0)
    Task { dica = (try? await ta.load(.formatDescriptions))?.first; s3.signal() }
    s3.wait()
    let e = AVAssetWriterInput(mediaType: .audio, outputSettings: nil, sourceFormatHint: dica)
    e.expectsMediaDataInRealTime = false
    if escritor.canAdd(e) { escritor.add(e); entA = e }
}
if !leitor.startReading() { falha("leitura: \(leitor.error?.localizedDescription ?? "?")") }
if !escritor.startWriting() { falha("escrita: \(escritor.error?.localizedDescription ?? "?")") }
escritor.startSession(atSourceTime: inicio)

let base = fx * Float(oW) / Float(fonteW)
let total = max(0.001, (ateMs >= 0 ? ateMs / 1000 : duracao.seconds) - max(0, deMs) / 1000)
var ultimo = 0.0
var erroV: String? = nil
var idx = 0
func quadroDe(_ ms: Float) -> Int {
    // quadro do trajeto mais perto deste tempo (os tempos crescem)
    while idx + 1 < nQ && abs(tempos[idx + 1] - ms) <= abs(tempos[idx] - ms) { idx += 1 }
    while idx > 0 && abs(tempos[idx - 1] - ms) < abs(tempos[idx] - ms) { idx -= 1 }
    return idx
}
let meioQuadro = Float(500.0 / Double(max(fps, 1)))
let grupo = DispatchGroup()
let filaV = DispatchQueue(label: "video"), filaA = DispatchQueue(label: "audio")
grupo.enter()
entV.requestMediaDataWhenReady(on: filaV) {
    while entV.isReadyForMoreMediaData {
        guard let amostra = saidaV.copyNextSampleBuffer(), let pb = CMSampleBufferGetImageBuffer(amostra) else {
            entV.markAsFinished(); grupo.leave(); return
        }
        let t = CMSampleBufferGetPresentationTimeStamp(amostra)
        autoreleasepool {
            guard let pool = adaptador.pixelBufferPool else { erroV = "pool"; return }
            var novo: CVPixelBuffer? = nil
            CVPixelBufferPoolCreatePixelBuffer(nil, pool, &novo)
            guard let destino = novo,
                  let ty = textura(pb, plano: 0, fmt: .r16Unorm), let tc = textura(pb, plano: 1, fmt: .rg16Unorm),
                  let oy = textura(destino, plano: 0, fmt: .r16Unorm), let oc = textura(destino, plano: 1, fmt: .rg16Unorm),
                  let cmd = fila.makeCommandBuffer(), let enc = cmd.makeComputeCommandEncoder()
            else { erroV = "textura"; return }
            let k = quadroDe(Float(t.seconds * 1000) + meioQuadro * 0.0)
            let o = k * porQuadro
            var par = Par(base: base, fov: quadros[o + 1], cx: cx, cy: cy, calW: Float(calW), calH: Float(calH),
                          thetaMax: thetaMax, uMax: uMax, nTab: Int32(nTab), nF: Int32(nF), oW: Int32(oW), oH: Int32(oH),
                          usaLut: caminhoLut != nil ? 1 : 0, nInv: Int32(nInv))
            enc.setComputePipelineState(pDef)
            enc.setTexture(ty, index: 0); enc.setTexture(tc, index: 1); enc.setTexture(lutTex, index: 2); enc.setTexture(rgbTex, index: 3)
            enc.setBytes(&par, length: MemoryLayout<Par>.stride, index: 0)
            quadros.withUnsafeBytes { enc.setBytes($0.baseAddress! + 4 * (o + 2), length: 4 * nF * 9, index: 1) }
            enc.setBuffer(tabBuf, offset: 0, index: 2)
            enc.setBuffer(invBuf, offset: 0, index: 3)
            let tg = MTLSize(width: 16, height: 16, depth: 1)
            enc.dispatchThreadgroups(MTLSize(width: (oW + 15) / 16, height: (oH + 15) / 16, depth: 1), threadsPerThreadgroup: tg)
            enc.setComputePipelineState(pYuv)
            enc.setTexture(rgbTex, index: 0); enc.setTexture(oy, index: 1); enc.setTexture(oc, index: 2)
            enc.dispatchThreadgroups(MTLSize(width: (oW / 2 + 15) / 16, height: (oH / 2 + 15) / 16, depth: 1), threadsPerThreadgroup: tg)
            enc.endEncoding()
            cmd.commit()
            cmd.waitUntilCompleted()
            if caminhoLut != nil {
                CVBufferSetAttachment(destino, kCVImageBufferYCbCrMatrixKey, kCVImageBufferYCbCrMatrix_ITU_R_709_2, .shouldPropagate)
                CVBufferSetAttachment(destino, kCVImageBufferColorPrimariesKey, kCVImageBufferColorPrimaries_ITU_R_709_2, .shouldPropagate)
                CVBufferSetAttachment(destino, kCVImageBufferTransferFunctionKey, kCVImageBufferTransferFunction_ITU_R_709_2, .shouldPropagate)
            } else {
                CVBufferPropagateAttachments(pb, destino)
            }
            if !adaptador.append(destino, withPresentationTime: t) { erroV = escritor.error?.localizedDescription ?? "append" }
        }
        if erroV != nil { entV.markAsFinished(); grupo.leave(); return }
        if progresso {
            let p = min(100, (t.seconds - inicio.seconds) / total * 100)
            if p - ultimo >= 0.5 { ultimo = p; print(String(format: "pct=%.1f", p)); fflush(stdout) }
        }
    }
}
if let e = entA, let o = saidaA {
    grupo.enter()
    e.requestMediaDataWhenReady(on: filaA) {
        while e.isReadyForMoreMediaData {
            guard let s = o.copyNextSampleBuffer() else { e.markAsFinished(); grupo.leave(); return }
            e.append(s)
        }
    }
}
grupo.wait()
if let er = erroV { escritor.cancelWriting(); falha("erro no vídeo: \(er)") }
if leitor.status == .failed { escritor.cancelWriting(); falha("leitura: \(leitor.error?.localizedDescription ?? "?")") }
let s4 = DispatchSemaphore(value: 0)
escritor.finishWriting { s4.signal() }
s4.wait()
if escritor.status != .completed { falha("gravação: \(escritor.error?.localizedDescription ?? "?")") }
if progresso { print("pct=100.0") }
