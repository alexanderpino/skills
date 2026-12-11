// =============================================================================
// hzb_reduce.hlsl — Hierarchical-Z pyramid build for a REVERSE-Z depth buffer
// (blueprint: frame-graph-and-gpu-driven, two-phase occlusion culling)
//
// COPY TO: engine/shaders/src/hzb_reduce.hlsl
//   Root constants: HzbReduceConstants in assets/cpp/shader_interop.h (32 B, static_asserted).
// D3D12:  dxc -T cs_6_6 -E CSMain -HV 2021 -Zpr -I engine/shaders/include/engine/shaders \
//             -Fo build/shaders/hzb_reduce.dxil engine/shaders/src/hzb_reduce.hlsl
// Vulkan: dxc -T cs_6_6 -E CSMain -spirv -fspv-target-env=vulkan1.3 -Zpr -D SI_VULKAN=1 \
//             -I engine/shaders/include/engine/shaders -Fo build/shaders/hzb_reduce.spv engine/shaders/src/hzb_reduce.hlsl
//         or slangc hzb_reduce.hlsl -entry CSMain -stage compute -target spirv -D SI_VULKAN=1
//         -matrix-layout-row-major -I engine/shaders/include/engine/shaders -o hzb_reduce.spv
//
// Why MIN: reverse-Z maps near -> 1.0 and far -> 0.0, so the FARTHEST depth in a footprint is
// the SMALLEST value. A conservative HZB texel must store the farthest occluder depth of its
// footprint, hence every mip is min-reduced. (With conventional Z it would be max.)
// Occlusion test (see HzbIsOccluded): an object is hidden only if its NEAREST depth (its MAX
// under reverse-Z) is still farther (smaller) than the farthest occluder (HZB min) over the
// whole screen rectangle it covers.
//
// Mip chain: dispatch once per destination mip, ceil(DstSize / 8) groups, with
//   DstSize = max(1, SrcSize >> 1) per axis. Mip 0 of the HZB is reduced from the depth buffer
//   itself (SrcTex = depth SRV). Insert a UAV -> SRV barrier on the written mip between
//   dispatches (the frame graph does this from the declared reads/writes).
// Odd sizes: when SrcSize.x is odd, the last destination column also covers source column
//   2x+2 (likewise rows); with both odd the last texel reduces a 3x3 footprint. Without this the
//   last source row/column is silently dropped and the pyramid is no longer conservative.
//   Example: 5 -> 2; dst x=1 covers source x = 2, 3, 4.
// Coordinates are clamped to SrcSize - 1, so a 1-texel axis repeats its only texel (harmless
// for min).
// =============================================================================

#include "shader_interop.h"

#if defined(SI_VULKAN)
[[vk::push_constant]] ConstantBuffer<HzbReduceConstants> g_Hzb;
[[vk::binding(0, 0)]] Texture2D<float> g_SrcMips[];
[[vk::binding(1, 0)]] RWTexture2D<float> g_DstMips[];
#define HZB_ROOT_SIGNATURE
#else
ConstantBuffer<HzbReduceConstants> g_Hzb : register(b0);
#define HZB_ROOT_SIGNATURE \
    [RootSignature("RootFlags(CBV_SRV_UAV_HEAP_DIRECTLY_INDEXED), RootConstants(num32BitConstants = 8, b0)")]
#endif

float LoadClamped(Texture2D<float> src, int2 p, int2 maxCoord)
{
    return src.Load(int3(clamp(p, int2(0, 0), maxCoord), 0));
}

HZB_ROOT_SIGNATURE
[numthreads(8, 8, 1)]
void CSMain(uint3 dtid : SV_DispatchThreadID)
{
    if (any(dtid.xy >= g_Hzb.DstSize))
    {
        return;  // partial edge groups
    }
#if defined(SI_VULKAN)
    Texture2D<float> src = g_SrcMips[g_Hzb.SrcTex];
    RWTexture2D<float> dst = g_DstMips[g_Hzb.DstTex];
#else
    Texture2D<float> src = ResourceDescriptorHeap[g_Hzb.SrcTex];
    RWTexture2D<float> dst = ResourceDescriptorHeap[g_Hzb.DstTex];
#endif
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

// Conservative occlusion query against a min-reduced reverse-Z HZB.
//   uvMin/uvMax : screen-space bounds of the object in [0,1] (already clipped to the screen)
//   nearestZ    : the object's NEAREST depth = its MAXIMUM reverse-Z depth
//   hzb0Size    : size of HZB mip 0 in texels; mipCount : levels in the chain
// Picks the mip where the rectangle spans at most 2x2 texels, samples those 4 texels and returns
// true only when the object lies entirely behind the farthest occluder.
bool HzbIsOccluded(Texture2D<float> hzb, float2 uvMin, float2 uvMax, float nearestZ, uint2 hzb0Size, uint mipCount)
{
    const float2 extentTexels = (uvMax - uvMin) * float2(hzb0Size);
    const float longest = max(max(extentTexels.x, extentTexels.y), 1.0f);
    const uint mip = min((uint)ceil(log2(longest)), mipCount - 1);
    const uint2 mipSize = max(hzb0Size >> mip, uint2(1, 1));
    const int2 maxCoord = int2(mipSize) - 1;
    const int2 p0 = clamp(int2(uvMin * float2(mipSize)), int2(0, 0), maxCoord);
    const int2 p1 = clamp(int2(uvMax * float2(mipSize)), int2(0, 0), maxCoord);
    const float occluderFarthest = min(min(hzb.Load(int3(p0, mip)), hzb.Load(int3(p1.x, p0.y, mip))),
                                       min(hzb.Load(int3(p0.x, p1.y, mip)), hzb.Load(int3(p1, mip))));
    return nearestZ < occluderFarthest;  // reverse-Z: smaller = farther
}
