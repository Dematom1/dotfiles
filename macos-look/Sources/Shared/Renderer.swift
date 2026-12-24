import Foundation
import Metal
import QuartzCore

final class GateRenderer {
    let device: MTLDevice
    let queue: MTLCommandQueue
    let pipeline: MTLRenderPipelineState

    init?(bundle: Bundle, pixelFormat: MTLPixelFormat = .bgra8Unorm) {
        guard let dev = MTLCreateSystemDefaultDevice(), let q = dev.makeCommandQueue() else { return nil }
        device = dev; queue = q
        let lib: MTLLibrary
        do {
            if let url = bundle.url(forResource: "Gate", withExtension: "metallib") {
                lib = try dev.makeLibrary(URL: url)
            } else if let url = bundle.url(forResource: "Gate", withExtension: "metal") {
                // Used when the Metal toolchain was not available at build time.
                lib = try dev.makeLibrary(source: String(contentsOf: url, encoding: .utf8), options: nil)
            } else { return nil }
            let d = MTLRenderPipelineDescriptor()
            d.vertexFunction = lib.makeFunction(name: "vmain")
            d.fragmentFunction = lib.makeFunction(name: "fmain")
            d.colorAttachments[0].pixelFormat = pixelFormat
            pipeline = try dev.makeRenderPipelineState(descriptor: d)
        } catch {
            FileHandle.standardError.write(Data("renderer: \(error)\n".utf8))
            return nil
        }
    }

    func encode(_ u: Uniforms, target: MTLTexture, commandBuffer cb: MTLCommandBuffer) {
        let pass = MTLRenderPassDescriptor()
        pass.colorAttachments[0].texture = target
        pass.colorAttachments[0].loadAction = .dontCare
        pass.colorAttachments[0].storeAction = .store
        guard let enc = cb.makeRenderCommandEncoder(descriptor: pass) else { return }
        var uu = u
        uu.resX = Float(target.width); uu.resY = Float(target.height)
        enc.setRenderPipelineState(pipeline)
        enc.setFragmentBytes(&uu, length: MemoryLayout<Uniforms>.size, index: 0)
        enc.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
        enc.endEncoding()
    }

    func draw(_ u: Uniforms, to layer: CAMetalLayer) {
        guard let drawable = layer.nextDrawable(), let cb = queue.makeCommandBuffer() else { return }
        encode(u, target: drawable.texture, commandBuffer: cb)
        cb.present(drawable)
        cb.commit()
    }

    /// Renders offscreen and returns BGRA bytes.
    func snapshot(_ u: Uniforms, width: Int, height: Int) -> [UInt8]? {
        let td = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .bgra8Unorm, width: width, height: height, mipmapped: false)
        td.usage = [.renderTarget]; td.storageMode = .shared
        guard let tex = device.makeTexture(descriptor: td), let cb = queue.makeCommandBuffer() else { return nil }
        encode(u, target: tex, commandBuffer: cb)
        cb.commit(); cb.waitUntilCompleted()
        guard cb.status == .completed else {
            FileHandle.standardError.write(Data("snapshot failed: \(cb.error?.localizedDescription ?? "command buffer did not complete")\n".utf8))
            return nil
        }
        var bytes = [UInt8](repeating: 0, count: width * height * 4)
        tex.getBytes(&bytes, bytesPerRow: width * 4, from: MTLRegionMake2D(0, 0, width, height), mipmapLevel: 0)
        return bytes
    }
}

func makeMetalLayer(device: MTLDevice, scale: CGFloat) -> CAMetalLayer {
    let l = CAMetalLayer()
    l.device = device
    l.pixelFormat = .bgra8Unorm
    l.framebufferOnly = true
    l.maximumDrawableCount = 2
    l.contentsScale = scale
    l.isOpaque = true
    return l
}
