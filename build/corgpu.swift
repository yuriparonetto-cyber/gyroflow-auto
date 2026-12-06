// corgpu — aplica um LUT 3D (.cube) num vídeo usando a placa de vídeo (Core Image) e grava H.265 10-bit.
// Código próprio do Gyroflow Auto. Uso:
//   corgpu <entrada> <saida.mp4> <lut.cube> <Mbps> [--progresso]
// Áudio é copiado sem recodificar. Imprime "pct=NN.N" no stdout quando --progresso.
import AVFoundation
import CoreImage
import Foundation

func falha(_ m: String) -> Never {
    FileHandle.standardError.write((m + "\n").data(using: .utf8)!)
    exit(1)
}

func lerCube(_ caminho: String) -> (Int, Data) {
    guard let txt = try? String(contentsOfFile: caminho, encoding: .utf8) else { falha("LUT ilegível: \(caminho)") }
    var n = 0
    var vals: [Float] = []
    vals.reserveCapacity(65 * 65 * 65 * 4)
    for linha in txt.split(whereSeparator: \.isNewline) {
        let l = linha.trimmingCharacters(in: .whitespaces)
        if l.isEmpty || l.hasPrefix("#") { continue }
        if l.uppercased().hasPrefix("LUT_3D_SIZE") {
            n = Int(l.split(separator: " ").last ?? "0") ?? 0
            continue
        }
        guard let c = l.first, c.isNumber || c == "-" || c == "." else { continue }
        let p = l.split(separator: " ", omittingEmptySubsequences: true).compactMap { Float($0) }
        if p.count >= 3 { vals.append(p[0]); vals.append(p[1]); vals.append(p[2]); vals.append(1) }
    }
    if n < 2 || vals.count != n * n * n * 4 { falha("LUT inválido: \(caminho)") }
    // .cube: R varia mais rápido — é a mesma ordem que o Core Image espera
    return (n, vals.withUnsafeBufferPointer { Data(buffer: $0) })
}

let a = CommandLine.arguments
if a.count < 5 { falha("uso: corgpu <entrada> <saida.mp4> <lut.cube> <Mbps> [--progresso]") }
let entrada = URL(fileURLWithPath: a[1]), saida = URL(fileURLWithPath: a[2])
let (n, cubo) = lerCube(a[3])
let mbps = Double(a[4]) ?? 100
let progresso = a.contains("--progresso")

let ativo = AVURLAsset(url: entrada)
let sem = DispatchSemaphore(value: 0)
var trilhasV: [AVAssetTrack] = [], trilhasA: [AVAssetTrack] = []
var duracao = CMTime.zero
Task {
    trilhasV = (try? await ativo.loadTracks(withMediaType: .video)) ?? []
    trilhasA = (try? await ativo.loadTracks(withMediaType: .audio)) ?? []
    duracao = (try? await ativo.load(.duration)) ?? .zero
    sem.signal()
}
sem.wait()
guard let tv = trilhasV.first else { falha("sem vídeo em \(entrada.path)") }
var tamanho = CGSize.zero, transf = CGAffineTransform.identity, fps: Float = 30
let sem2 = DispatchSemaphore(value: 0)
Task {
    tamanho = (try? await tv.load(.naturalSize)) ?? .zero
    transf = (try? await tv.load(.preferredTransform)) ?? .identity
    fps = (try? await tv.load(.nominalFrameRate)) ?? 30
    sem2.signal()
}
sem2.wait()
let W = Int(tamanho.width), H = Int(tamanho.height)

guard let leitor = try? AVAssetReader(asset: ativo) else { falha("não abriu \(entrada.path)") }
let fmtIn = kCVPixelFormatType_420YpCbCr10BiPlanarFullRange                  // grava full range, como o Gyroflow (sem perder nada)
let fmtLer = kCVPixelFormatType_420YpCbCr10BiPlanarFullRange                // lê sem perder nada (o Gyroflow grava full range)
let saidaV = AVAssetReaderTrackOutput(track: tv, outputSettings: [
    kCVPixelBufferPixelFormatTypeKey as String: fmtLer,
    kCVPixelBufferMetalCompatibilityKey as String: true,
])
saidaV.alwaysCopiesSampleData = false
leitor.add(saidaV)
var saidaA: AVAssetReaderTrackOutput? = nil
if let ta = trilhasA.first {
    let o = AVAssetReaderTrackOutput(track: ta, outputSettings: nil)   // copia o áudio como está
    if leitor.canAdd(o) { leitor.add(o); saidaA = o }
}

try? FileManager.default.removeItem(at: saida)
guard let escritor = try? AVAssetWriter(outputURL: saida, fileType: .mp4) else { falha("não criou \(saida.path)") }
let cor709: [String: Any] = [
    AVVideoColorPrimariesKey: AVVideoColorPrimaries_ITU_R_709_2,
    AVVideoTransferFunctionKey: AVVideoTransferFunction_ITU_R_709_2,
    AVVideoYCbCrMatrixKey: AVVideoYCbCrMatrix_ITU_R_709_2,
]
let entV = AVAssetWriterInput(mediaType: .video, outputSettings: [
    AVVideoCodecKey: AVVideoCodecType.hevc,
    AVVideoWidthKey: W, AVVideoHeightKey: H,
    AVVideoColorPropertiesKey: cor709,
    AVVideoCompressionPropertiesKey: [
        AVVideoAverageBitRateKey: Int(mbps * 1_000_000),
        AVVideoProfileLevelKey: "HEVC_Main10_AutoLevel",
        AVVideoExpectedSourceFrameRateKey: Int(fps.rounded()),
    ],
])
entV.expectsMediaDataInRealTime = false
entV.transform = transf
let adaptador = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: entV, sourcePixelBufferAttributes: [
    kCVPixelBufferPixelFormatTypeKey as String: fmtIn,
    kCVPixelBufferWidthKey as String: W, kCVPixelBufferHeightKey as String: H,
    kCVPixelBufferMetalCompatibilityKey as String: true,
])
escritor.add(entV)
var entA: AVAssetWriterInput? = nil
if let oa = saidaA, let ta = trilhasA.first {
    var dica: CMFormatDescription? = nil
    let s3 = DispatchSemaphore(value: 0)
    Task { dica = (try? await ta.load(.formatDescriptions))?.first; s3.signal() }
    s3.wait()
    let e = AVAssetWriterInput(mediaType: .audio, outputSettings: nil, sourceFormatHint: dica)
    e.expectsMediaDataInRealTime = false
    if escritor.canAdd(e) { escritor.add(e); entA = e } else { _ = oa }
}

// LUT aplicado nos valores codificados (sem gerenciamento de cor), igual ao lut3d do ffmpeg
let ctx = CIContext(options: [.workingColorSpace: NSNull(), .outputColorSpace: NSNull(),
                              .workingFormat: CIFormat.RGBAh, .cacheIntermediates: false])
guard let filtro = CIFilter(name: "CIColorCube") else { falha("Core Image sem CIColorCube") }
filtro.setValue(n, forKey: "inputCubeDimension")
filtro.setValue(cubo, forKey: "inputCubeData")

if !leitor.startReading() { falha("leitura: \(leitor.error?.localizedDescription ?? "?")") }
if !escritor.startWriting() { falha("escrita: \(escritor.error?.localizedDescription ?? "?")") }
escritor.startSession(atSourceTime: .zero)

let total = max(0.001, duracao.seconds)
let grupo = DispatchGroup()
let filaV = DispatchQueue(label: "video"), filaA = DispatchQueue(label: "audio")
var ultimo = 0.0
var erroV: String? = nil

grupo.enter()
entV.requestMediaDataWhenReady(on: filaV) {
    while entV.isReadyForMoreMediaData {
        guard let amostra = saidaV.copyNextSampleBuffer(), let pb = CMSampleBufferGetImageBuffer(amostra) else {
            entV.markAsFinished(); grupo.leave(); return
        }
        let t = CMSampleBufferGetPresentationTimeStamp(amostra)
        autoreleasepool {
            // o Gyroflow não marca a matriz: sem isso o Core Image usaria a antiga (601) e a cor mudaria
            CVBufferSetAttachment(pb, kCVImageBufferYCbCrMatrixKey, kCVImageBufferYCbCrMatrix_ITU_R_709_2, .shouldPropagate)
            let img = CIImage(cvPixelBuffer: pb, options: [.colorSpace: NSNull()])
            filtro.setValue(img, forKey: kCIInputImageKey)
            guard let pronto = filtro.outputImage, let pool = adaptador.pixelBufferPool else { erroV = "filtro"; return }
            var novo: CVPixelBuffer? = nil
            CVPixelBufferPoolCreatePixelBuffer(nil, pool, &novo)
            guard let destino = novo else { erroV = "pool"; return }
            CVBufferSetAttachment(destino, kCVImageBufferYCbCrMatrixKey, kCVImageBufferYCbCrMatrix_ITU_R_709_2, .shouldPropagate)
            CVBufferSetAttachment(destino, kCVImageBufferColorPrimariesKey, kCVImageBufferColorPrimaries_ITU_R_709_2, .shouldPropagate)
            CVBufferSetAttachment(destino, kCVImageBufferTransferFunctionKey, kCVImageBufferTransferFunction_ITU_R_709_2, .shouldPropagate)
            ctx.render(pronto, to: destino, bounds: CGRect(x: 0, y: 0, width: W, height: H), colorSpace: nil)
            if !adaptador.append(destino, withPresentationTime: t) { erroV = escritor.error?.localizedDescription ?? "append" }
        }
        if erroV != nil { entV.markAsFinished(); grupo.leave(); return }
        if progresso {
            let p = min(100, t.seconds / total * 100)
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
