// Compute a linear RGB + water depth preview, one thread per field cell.
import Foundation
import Metal
import Darwin

let source = """
#include <metal_stdlib>
using namespace metal;

kernel void optics(device const float *grid [[buffer(0)]],
                   constant float *p [[buffer(1)]],
                   device float4 *result [[buffer(2)]],
                   constant uint &count [[buffer(3)]],
                   uint id [[thread_position_in_grid]]) {
    if (id >= count) return;
    device const float *cell = grid + id * 7u;
    float h = max(0.0f, cell[1] - cell[0]);
    float rock = cell[6];
    float speed = min(3.0f, length(float2(cell[4], cell[5])));
    float3 sand(0.56f, 0.375f, 0.215f), stone(0.118f, 0.090f, 0.055f);
    float3 direct(1.0f, 0.814f, 0.56f), sky(0.22f, 0.32f, 0.46f);
    float3 bed = mix(sand, stone, float3(rock)) * (1.0f - 0.48f * cell[3]);
    bed *= direct * p[4] + sky * (0.4f + 0.65f * rock);
    float3 trans = exp(-float3(p[0], p[1], p[2]) * (h * p[3]));
    float3 scatter = mix(float3(0.004f, 0.155f, 0.19f), float3(0.001f, 0.027f, 0.058f),
                         float3(clamp(h / 1.85f, 0.0f, 1.0f))) * (0.52f + 0.86f * p[4]);
    float3 sea = mix(mix(scatter, bed, trans), sky, float3(p[5]));
    float3 milk = direct * (0.18f + 0.8f * p[4]) + sky * 1.15f;
    float foam = clamp(cell[2] * p[6] * (0.88f + 0.04f * speed), 0.0f, 1.0f);
    float3 rgb = mix(bed, mix(sea, milk, float3(foam)), float3(clamp(h / 0.025f, 0.0f, 1.0f)));
    result[id] = float4(rgb * p[7], h);
}
"""

func fail(_ reason: String) -> Never {
    FileHandle.standardError.write(Data((reason + "\n").utf8))
    exit(1)
}

func run() throws {
    let args = CommandLine.arguments
    guard args.count == 4 else { fail("Expected grid, parameters and output paths") }
    let cells = try Data(contentsOf: URL(fileURLWithPath: args[1]))
    let parms = try Data(contentsOf: URL(fileURLWithPath: args[2]))
    guard cells.count > 0, cells.count % 28 == 0, cells.count / 28 <= 2048 * 2048,
          parms.count == 32 else { fail("Invalid float32 buffer size") }
    guard let gpu = MTLCreateSystemDefaultDevice() else { fail("Metal device unavailable") }
    let lib = try gpu.makeLibrary(source: source, options: nil)
    guard let fn = lib.makeFunction(name: "optics") else { fail("Missing optics kernel") }
    let pipeline = try gpu.makeComputePipelineState(function: fn)
    func upload(_ data: Data) -> MTLBuffer? {
        return data.withUnsafeBytes { (bytes: UnsafeRawBufferPointer) -> MTLBuffer? in
            gpu.makeBuffer(bytes: bytes.baseAddress!, length: bytes.count, options: .storageModeShared)
        }
    }
    let n = cells.count / 28
    guard let input = upload(cells), let settings = upload(parms),
          let output = gpu.makeBuffer(length: n * 16, options: .storageModeShared),
          let queue = gpu.makeCommandQueue(), let cmd = queue.makeCommandBuffer(),
          let encoder = cmd.makeComputeCommandEncoder() else { fail("Metal buffers or queue unavailable") }
    encoder.setComputePipelineState(pipeline)
    encoder.setBuffer(input, offset: 0, index: 0)
    encoder.setBuffer(settings, offset: 0, index: 1)
    encoder.setBuffer(output, offset: 0, index: 2)
    var count = UInt32(n)
    encoder.setBytes(&count, length: MemoryLayout<UInt32>.size, index: 3)
    let w = min(256, pipeline.maxTotalThreadsPerThreadgroup)
    encoder.dispatchThreadgroups(MTLSize(width: (n + w - 1) / w, height: 1, depth: 1),
                                 threadsPerThreadgroup: MTLSize(width: w, height: 1, depth: 1))
    encoder.endEncoding()
    cmd.commit()
    cmd.waitUntilCompleted()
    guard cmd.status == .completed else { fail(cmd.error?.localizedDescription ?? "Metal compute failed") }
    let pixels = Data(bytes: output.contents(), count: n * 16)
    try pixels.write(to: URL(fileURLWithPath: args[3]), options: .withoutOverwriting)
    print(gpu.name)
}

do { try run() } catch { fail(error.localizedDescription) }
