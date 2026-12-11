// =============================================================================
// bindless_template.hlsl — bindless forward pass, Shader Model 6.6 (blueprint: hal-rhi-and-shaders)
//
// COPY TO: engine/shaders/src/bindless_forward.hlsl
//   Shared layouts: assets/cpp/shader_interop.h -> engine/shaders/include/engine/shaders/
// D3D12 (DXIL; the root signature below is embedded, so no C++ serialisation is needed):
//   dxc -T vs_6_6 -E VSMain -HV 2021 -Zpr -I engine/shaders/include/engine/shaders \
//       -Fo build/shaders/bindless_vs.dxil engine/shaders/src/bindless_forward.hlsl
//   dxc -T ps_6_6 -E PSMain -HV 2021 -Zpr -I engine/shaders/include/engine/shaders \
//       -Fo build/shaders/bindless_ps.dxil engine/shaders/src/bindless_forward.hlsl
// Vulkan (SPIR-V through DXC; explicit descriptor arrays, see SI_VULKAN below):
//   dxc -T ps_6_6 -E PSMain -spirv -fspv-target-env=vulkan1.3 -fvk-use-dx-layout -Zpr \
//       -D SI_VULKAN=1 -I engine/shaders/include/engine/shaders -Fo build/shaders/bindless_ps.spv \
//       engine/shaders/src/bindless_forward.hlsl      (same with -T vs_6_6 -E VSMain for the vertex stage)
//   Newer DXC releases can also lower ResourceDescriptorHeap itself to SPIR-V (via
//   VK_EXT_mutable_descriptor_type): probe the installed DXC at build time before relying on it.
// Validate every SPIR-V output with `spirv-val --target-env vulkan1.3`, and run the
//   gpu_validation gate (lavapipe + VK_LAYER_KHRONOS_validation) before calling a pass done.
//
// -----------------------------------------------------------------------------
// Root signature (D3D12): no descriptor tables at all. Every resource is reached through
// ResourceDescriptorHeap[i] / SamplerDescriptorHeap[i] with indices from root constants or from
// material structs. b0 = PushConstants (4 x 32-bit root constants), b1 = PerFrameCB (root CBV).
// -----------------------------------------------------------------------------
// Vulkan equivalence (descriptor indexing, core in Vulkan 1.2):
//   VkPhysicalDeviceDescriptorIndexingFeatures: runtimeDescriptorArray,
//   shaderSampledImageArrayNonUniformIndexing, shaderStorageBufferArrayNonUniformIndexing,
//   descriptorBindingPartiallyBound: REQUIRED; descriptorBindingVariableDescriptorCount:
//   RECOMMENDED. Set 0: binding 0 sampled images, 1 samplers, 2 MaterialParams buffers,
//   3 InstanceData buffers, 4 MeshVertex buffers, 5 per-frame UBO. Push constants = PushConstants.
// Metal equivalence: Argument Buffers Tier 2 (Apple silicon); convert the DXIL with Metal Shader
//   Converter or the SPIR-V with SPIRV-Cross (--msl --msl-argument-buffers), or use the Slang
//   twin of this file (bindless_template.slang).
//
// NonUniformResourceIndex rule: an index that can differ between lanes of one wave (per-pixel
// material, per-primitive data in indirect or multi-draw passes) MUST be wrapped in
// NonUniformResourceIndex() at the indexing expression itself; an index that is uniform for the
// whole draw (root constants) must not be, because the wrapper costs a waterfall loop on some
// hardware. Forgetting it is undefined behaviour that often "works" on one vendor only.
// =============================================================================

#include "shader_interop.h"

#if defined(SI_VULKAN)
[[vk::push_constant]] ConstantBuffer<PushConstants> g_PC;
[[vk::binding(0, 0)]] Texture2D<float4> g_Textures[];
[[vk::binding(1, 0)]] SamplerState g_Samplers[];
[[vk::binding(2, 0)]] StructuredBuffer<MaterialParams> g_MaterialBuffers[];
[[vk::binding(3, 0)]] StructuredBuffer<InstanceData> g_InstanceBuffers[];
[[vk::binding(4, 0)]] StructuredBuffer<MeshVertex> g_MeshVertexBuffers[];
[[vk::binding(5, 0)]] ConstantBuffer<PerFrameCB> g_Frame;
#define ENTRY_ROOT_SIGNATURE
#else
ConstantBuffer<PushConstants> g_PC : register(b0);
ConstantBuffer<PerFrameCB> g_Frame : register(b1);
#define BINDLESS_ROOT_SIGNATURE                                                      \
    "RootFlags(ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT | CBV_SRV_UAV_HEAP_DIRECTLY_INDEXED | " \
    "SAMPLER_HEAP_DIRECTLY_INDEXED | DENY_HULL_SHADER_ROOT_ACCESS | "                 \
    "DENY_DOMAIN_SHADER_ROOT_ACCESS | DENY_GEOMETRY_SHADER_ROOT_ACCESS), "             \
    "RootConstants(num32BitConstants = 4, b0), CBV(b1)"
#define ENTRY_ROOT_SIGNATURE [RootSignature(BINDLESS_ROOT_SIGNATURE)]
#endif

struct VSInput
{
    uint VertexID : SV_VertexID;
};

struct VSOutput
{
    float4 Position : SV_Position;
    float3 WorldPos : TEXCOORD0;
    float3 WorldNormal : TEXCOORD1;
    float4 WorldTangent : TEXCOORD2;
    float2 UV0 : TEXCOORD3;
    nointerpolation uint MaterialIndex : TEXCOORD4;
};

// ---------------------------------------------------------------------------------------------
// Vertex shader: vertex pulling. Indices come from root constants: uniform for the whole draw,
// so no NonUniformResourceIndex here.
// ---------------------------------------------------------------------------------------------
ENTRY_ROOT_SIGNATURE
VSOutput VSMain(VSInput input)
{
#if defined(SI_VULKAN)
    StructuredBuffer<InstanceData> instances = g_InstanceBuffers[kInstanceBufferSlot];
    StructuredBuffer<MeshVertex> mesh = g_MeshVertexBuffers[g_PC.MeshIndex];
#else
    StructuredBuffer<InstanceData> instances = ResourceDescriptorHeap[kInstanceBufferSlot];
    StructuredBuffer<MeshVertex> mesh = ResourceDescriptorHeap[kMeshVertexSlotBase + g_PC.MeshIndex];
#endif
    const InstanceData inst = instances[g_PC.InstanceIndex];
    const MeshVertex v = mesh[input.VertexID];

    const float4 worldPos = mul(inst.World, float4(v.Position, 1.0f));

    VSOutput o;
    o.Position = mul(g_Frame.ViewProj, worldPos);  // reverse-Z projection: near -> 1, far -> 0
    o.WorldPos = worldPos.xyz;
    o.WorldNormal = normalize(mul((float3x3)inst.WorldIT, v.Normal));
    // A mirroring transform (negative determinant) flips tangent-space handedness.
    const float orientationSign = determinant((float3x3)inst.World) < 0.0f ? -1.0f : 1.0f;
    o.WorldTangent = float4(normalize(mul((float3x3)inst.World, v.Tangent.xyz)), v.Tangent.w * orientationSign);
    o.UV0 = v.UV0;
    o.MaterialIndex = g_PC.MaterialIndex;
    return o;
}

// ---------------------------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------------------------
float3 UnpackNormalMap(float2 rg, float scale)
{
    // BC5 / RG normal map, +Y (OpenGL) convention: -Y sources are converted at cook time.
    float3 n = float3(rg * 2.0f - 1.0f, 0.0f);
    n.xy *= scale;
    n.z = sqrt(saturate(1.0f - dot(n.xy, n.xy)));
    return n;
}

float3 ApplyNormalMap(float3 N, float4 T, float3 mapN)
{
    const float3 n = normalize(N);
    const float3 t = normalize(T.xyz - n * dot(T.xyz, n));  // Gram-Schmidt
    const float3 b = cross(n, t) * T.w;                      // MikkTSpace bitangent sign
    return normalize(mapN.x * t + mapN.y * b + mapN.z * n);
}

// ---------------------------------------------------------------------------------------------
// Pixel shader. MaterialIndex is uniform per triangle (nointerpolation) but NOT per wave: in
// indirect or multi-draw passes one wave can hold several materials, so every index derived from
// it is wrapped in NonUniformResourceIndex at the indexing site.
// ---------------------------------------------------------------------------------------------
ENTRY_ROOT_SIGNATURE
float4 PSMain(VSOutput input) : SV_Target0
{
#if defined(SI_VULKAN)
    StructuredBuffer<MaterialParams> materials = g_MaterialBuffers[kMaterialBufferSlot];
    const MaterialParams mat = materials[NonUniformResourceIndex(input.MaterialIndex)];
    Texture2D<float4> albedoTex = g_Textures[NonUniformResourceIndex(mat.AlbedoTex)];
    Texture2D<float4> normalTex = g_Textures[NonUniformResourceIndex(mat.NormalTex)];
    Texture2D<float4> ormTex = g_Textures[NonUniformResourceIndex(mat.OrmTex)];
    Texture2D<float4> emissiveTex = g_Textures[NonUniformResourceIndex(mat.EmissiveTex)];
    SamplerState samp = g_Samplers[kLinearWrapSampler];
#else
    StructuredBuffer<MaterialParams> materials = ResourceDescriptorHeap[kMaterialBufferSlot];
    const MaterialParams mat = materials[NonUniformResourceIndex(input.MaterialIndex)];
    Texture2D<float4> albedoTex = ResourceDescriptorHeap[NonUniformResourceIndex(mat.AlbedoTex)];
    Texture2D<float4> normalTex = ResourceDescriptorHeap[NonUniformResourceIndex(mat.NormalTex)];
    Texture2D<float4> ormTex = ResourceDescriptorHeap[NonUniformResourceIndex(mat.OrmTex)];
    Texture2D<float4> emissiveTex = ResourceDescriptorHeap[NonUniformResourceIndex(mat.EmissiveTex)];
    SamplerState samp = SamplerDescriptorHeap[kLinearWrapSampler];
#endif

    // AlbedoTex uses an sRGB view, so Sample returns linear RGB; BaseColor is uploaded linear.
    const float4 albedo = albedoTex.Sample(samp, input.UV0) * mat.BaseColor;
#ifdef ALPHA_MASKED  // -D ALPHA_MASKED for alpha-tested materials
    clip(albedo.a - 0.5f);
#endif
    const float3 orm = ormTex.Sample(samp, input.UV0).rgb;
    const float occlusion = orm.r;
    const float roughness = saturate(orm.g * mat.Roughness);
    const float metallic = saturate(orm.b * mat.Metallic);
    const float3 N = ApplyNormalMap(input.WorldNormal, input.WorldTangent,
                                    UnpackNormalMap(normalTex.Sample(samp, input.UV0).rg, mat.NormalScale));
    const float3 V = normalize(g_Frame.CameraPos - input.WorldPos);

    // Placeholder lighting so the pass is complete and testable. The real BRDF include (GGX,
    // Smith, Fresnel, energy compensation) comes from the provider bound to the `pbr_math`
    // capability role; replace this block with it and keep the inputs above unchanged.
    const float3 L = normalize(float3(0.3f, 1.0f, 0.2f));
    const float NdotL = saturate(dot(N, L));
    const float NdotV = saturate(dot(N, V));
    const float3 diffuse = albedo.rgb * (1.0f - metallic);
    const float3 specularTint = lerp(float3(0.04f, 0.04f, 0.04f), albedo.rgb, metallic);
    const float3 lit = (diffuse + specularTint * (1.0f - roughness) * NdotV) * NdotL * occlusion;
    const float3 emissive = emissiveTex.Sample(samp, input.UV0).rgb * mat.EmissiveColor.rgb * mat.EmissiveIntensity;
    return float4(lit + emissive, albedo.a);
}
