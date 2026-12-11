// =============================================================================
// hzb_reduce.hlsl — Hierarchical-Z pyramid build for a REVERSE-Z depth buffer
// (blueprint: frame-graph-and-gpu-driven §7, two-phase occlusion culling)
//
// COPY TO: engine/shaders/src/hzb_reduce.hlsl
//   Root constants: HzbReduceConstants in assets/cpp/shader_interop.h (32 B, static_asserted) in the
//   engine's ONE root signature (hal-rhi-and-shaders §4: b0 = 8 root constants, b1 = per-frame CBV).
//   Bindless only: every texture comes from ResourceDescriptorHeap, one index space on every backend.
// D3D12:  dxc -T cs_6_6 -E CSMain -HV 2021 -Zpr -WX -I engine/shaders/include/engine/shaders \
//             -Fo build/shaders/hzb_reduce.dxil engine/shaders/src/hzb_reduce.hlsl
//         (same with -E CSCopyDepth, plus -D HZB_DEPTH_MSAA=1 for a multisampled depth buffer)
// Vulkan: dxc -T cs_6_6 -E CSMain -HV 2021 -Zpr -WX -spirv -fspv-target-env=vulkan1.3 -fvk-use-dx-layout \
//             -fvk-bind-sampler-heap 0 0 -fvk-bind-resource-heap 2 0 -fvk-bind-counter-heap 3 0 \
//             -I engine/shaders/include/engine/shaders -Fo build/shaders/hzb_reduce.spv engine/shaders/src/hzb_reduce.hlsl
//         (DXC's default heap emulation; the flags are the hal-rhi-and-shaders §10 command line). A Slang
//         port reads DescriptorHandle<T> like bindless_template.slang (Slang has no ResourceDescriptorHeap).
//
// Why MIN: reverse-Z maps near -> 1.0 and far -> 0.0, so the FARTHEST depth in a footprint is
// the SMALLEST value. A conservative HZB texel must store the farthest occluder depth of its
// footprint, hence every mip is min-reduced. (With conventional Z it would be max.)
// Occlusion test (see HzbIsOccluded): an object is hidden only if its NEAREST depth (its MAX
// under reverse-Z) is still farther (smaller) than the farthest occluder (HZB min) over the
// whole screen rectangle it covers.
//
// Mip chain (same as the blueprint): HZB mip 0 = the depth buffer at FULL size, copied by
// CSCopyDepth (DstSize = SrcSize; with HZB_DEPTH_MSAA the copy is the min over all samples).
// Mips >= 1: one CSMain dispatch each, ceil(DstSize / 8) groups, DstSize = max(1, SrcSize >> 1)
// per axis. Insert a UAV -> SRV barrier on the written mip between dispatches (the frame graph
// does this from the declared per-mip reads/writes).
// Odd sizes: when SrcSize.x is odd, the last destination column also covers source column
//   2x+2 (likewise rows); with both odd the last texel reduces a 3x3 footprint. Without this the
//   last source row/column is silently dropped and the pyramid is no longer conservative.
//   Example: 5 -> 2; dst x=1 covers source x = 2, 3, 4.
// Coordinates are clamped to SrcSize - 1, so a 1-texel axis repeats its only texel (harmless
// for min).
// =============================================================================

#include "shader_interop.h"

[[vk::push_constant]] ConstantBuffer<HzbReduceConstants> g_Hzb : register(b0);

#if defined(__spirv__)  // DXC defines __spirv__ under -spirv: the root signature is a DXIL-only concept
#define HZB_ROOT_SIGNATURE
#else
#define HZB_ROOT_SIGNATURE                                                                            \
    [RootSignature("RootFlags(ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT | CBV_SRV_UAV_HEAP_DIRECTLY_INDEXED | " \
                   "SAMPLER_HEAP_DIRECTLY_INDEXED), RootConstants(num32BitConstants = 8, b0), CBV(b1)")]
#endif

float LoadClamped(Texture2D<float> src, int2 p, int2 maxCoord)
{
    return src.Load(int3(clamp(p, int2(0, 0), maxCoord), 0));
}

// HZB mip 0: a full-size copy of the depth buffer (SrcTex = depth SRV, DstTex = HZB mip 0 UAV,
// DstSize = SrcSize). Not a reduction: the occlusion test indexes mip m with (pixel >> m), which
// is only right when mip 0 has exactly the depth buffer's size.
HZB_ROOT_SIGNATURE
[numthreads(8, 8, 1)]
void CSCopyDepth(uint3 dtid : SV_DispatchThreadID)
{
    if (any(dtid.xy >= g_Hzb.DstSize))
    {
        return;  // partial edge groups
    }
    RWTexture2D<float> dst = ResourceDescriptorHeap[g_Hzb.DstTex];
#if defined(HZB_DEPTH_MSAA)
    Texture2DMS<float> src = ResourceDescriptorHeap[g_Hzb.SrcTex];
    uint width, height, samples;
    src.GetDimensions(width, height, samples);
    float farthest = src.Load(int2(dtid.xy), 0);
    for (uint s = 1; s < samples; ++s)
    {
        farthest = min(farthest, src.Load(int2(dtid.xy), s));  // MSAA resolve with MIN: farthest sample
    }
    dst[dtid.xy] = farthest;
#else
    Texture2D<float> src = ResourceDescriptorHeap[g_Hzb.SrcTex];
    dst[dtid.xy] = src.Load(int3(dtid.xy, 0));
#endif
}

// HZB mip n+1 from mip n (min reduction with odd-edge folding).
HZB_ROOT_SIGNATURE
[numthreads(8, 8, 1)]
void CSMain(uint3 dtid : SV_DispatchThreadID)
{
    if (any(dtid.xy >= g_Hzb.DstSize))
    {
        return;  // partial edge groups
    }
    Texture2D<float> src = ResourceDescriptorHeap[g_Hzb.SrcTex];
    RWTexture2D<float> dst = ResourceDescriptorHeap[g_Hzb.DstTex];
    const int2 maxCoord = int2(g_Hzb.SrcSize) - 1;
    const int2 base = int2(dtid.xy) * 2;

    // 2x2 footprint.
    float farthest = min(min(LoadClamped(src, base, maxCoord), LoadClamped(src, base + int2(1, 0), maxCoord)),
                         min(LoadClamped(src, base + int2(0, 1), maxCoord), LoadClamped(src, base + int2(1, 1), maxCoord)));

    // Odd source extents: the last destination column/row also owns the leftover source texels.
    const bool extraColumn = (g_Hzb.SrcSize.x & 1u) != 0 && dtid.x == g_Hzb.DstSize.x - 1;
    const bool extraRow = (g_Hzb.SrcSize.y & 1u) != 0 && dtid.y == g_Hzb.DstSize.y - 1;
    if (extraColumn)
    {
        farthest = min(farthest, min(LoadClamped(src, base + int2(2, 0), maxCoord), LoadClamped(src, base + int2(2, 1), maxCoord)));
    }
    if (extraRow)
    {
        farthest = min(farthest, min(LoadClamped(src, base + int2(0, 2), maxCoord), LoadClamped(src, base + int2(1, 2), maxCoord)));
    }
    if (extraColumn && extraRow)
    {
        farthest = min(farthest, LoadClamped(src, base + int2(2, 2), maxCoord));
    }
    dst[dtid.xy] = farthest;
}

// Conservative occlusion query against a min-reduced reverse-Z HZB whose mip 0 IS the depth size.
//   uvMin/uvMax : screen-space bounds of the object in [0,1] (already clipped to the screen)
//   nearestZ    : the object's NEAREST depth = its MAXIMUM reverse-Z depth
//   depthSize   : size of the depth buffer = HZB mip 0 in texels; mipCount : levels in the chain
// Picks the mip where the rectangle spans at most 2x2 texels, samples those 4 texels and returns
// true only when the object lies entirely behind the farthest occluder.
// Indexing: with floor-halving and odd edges folded into the last texel, texel k of mip m covers
// pixels [k << m, (k + 1) << m) (the last texel also covers the folded remainder). So convert to
// PIXELS first and shift, clamping to the last texel. Do not use uv * mipSize: mip sizes are
// floored (1080 rows -> 67 at mip 4), so pixel 96 (texel 96 >> 4 = 6) would be read from texel 5
// and a visible object can be culled.
bool HzbIsOccluded(Texture2D<float> hzb, float2 uvMin, float2 uvMax, float nearestZ, uint2 depthSize, uint mipCount)
{
    const float2 extentTexels = (uvMax - uvMin) * float2(depthSize);
    const float longest = max(max(extentTexels.x, extentTexels.y), 1.0f);
    const uint mip = min((uint)ceil(log2(longest)), mipCount - 1);
    const uint2 lastTexel = max(depthSize >> mip, uint2(1, 1)) - 1;
    const uint2 p0 = min(uint2(uvMin * float2(depthSize)) >> mip, lastTexel);
    const uint2 p1 = min(uint2(uvMax * float2(depthSize)) >> mip, lastTexel);
    const float occluderFarthest = min(min(hzb.Load(int3(p0, mip)), hzb.Load(int3(p1.x, p0.y, mip))),
                                       min(hzb.Load(int3(p0.x, p1.y, mip)), hzb.Load(int3(p1, mip))));
    return nearestZ < occluderFarthest;  // reverse-Z: smaller = farther
}
