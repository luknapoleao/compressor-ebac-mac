// Desenha o ícone do Compressor EBAC (1024x1024 PNG): degradê do EBAC28, um "play" branco
// e duas setas apertando por cima e por baixo (comprimir).  Uso: swift scripts/icon.swift saida.png
import AppKit

let out = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "icon-1024.png"
let size: CGFloat = 1024
let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(size), pixelsHigh: Int(size), bitsPerSample: 8,
                           samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
let ctx = NSGraphicsContext.current!.cgContext

// fundo: "squircle" do macOS com margem, sombra leve e degradê EBAC
let inset: CGFloat = 100
let rect = CGRect(x: inset, y: inset, width: size - 2 * inset, height: size - 2 * inset)
let shape = CGPath(roundedRect: rect, cornerWidth: 186, cornerHeight: 186, transform: nil)
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -12), blur: 28, color: NSColor.black.withAlphaComponent(0.28).cgColor)
ctx.addPath(shape)
ctx.setFillColor(NSColor.white.cgColor)
ctx.fillPath()
ctx.restoreGState()

ctx.saveGState()
ctx.addPath(shape)
ctx.clip()
let colors = [NSColor(srgbRed: 0.906, green: 0.420, blue: 0.514, alpha: 1).cgColor,
              NSColor(srgbRed: 0.455, green: 0.518, blue: 0.929, alpha: 1).cgColor,
              NSColor(srgbRed: 0.565, green: 0.365, blue: 0.706, alpha: 1).cgColor] as CFArray
let grad = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: colors, locations: [0, 0.6, 1])!
ctx.drawLinearGradient(grad, start: CGPoint(x: rect.minX, y: rect.maxY), end: CGPoint(x: rect.maxX, y: rect.minY), options: [])
ctx.restoreGState()

ctx.setFillColor(NSColor.white.cgColor)
ctx.setStrokeColor(NSColor.white.cgColor)
ctx.setLineCap(.round)
ctx.setLineJoin(.round)

// "tela" de vídeo arredondada, com o play no meio
let screen = CGRect(x: 292, y: 388, width: 440, height: 248)
ctx.setLineWidth(30)
ctx.addPath(CGPath(roundedRect: screen, cornerWidth: 44, cornerHeight: 44, transform: nil))
ctx.strokePath()
let play = CGMutablePath()
play.move(to: CGPoint(x: 476, y: 450))
play.addLine(to: CGPoint(x: 476, y: 574))
play.addLine(to: CGPoint(x: 574, y: 512))
play.closeSubpath()
ctx.addPath(play)
ctx.fillPath()

// setas apertando (comprimir): uma em cima apontando para baixo, uma embaixo apontando para cima
func chevron(y: CGFloat, down: Bool) {
    let d: CGFloat = down ? -1 : 1
    ctx.setLineWidth(34)
    ctx.move(to: CGPoint(x: 432, y: y - d * 40))
    ctx.addLine(to: CGPoint(x: 512, y: y + d * 26))
    ctx.addLine(to: CGPoint(x: 592, y: y - d * 40))
    ctx.strokePath()
}
chevron(y: 740, down: true)
chevron(y: 284, down: false)

NSGraphicsContext.restoreGraphicsState()
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
print("ícone: \(out)")
