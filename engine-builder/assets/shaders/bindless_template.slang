// =============================================================================
// bindless_template.slang — the Slang twin of bindless_template.hlsl (blueprint: hal-rhi-and-shaders)
//
// COPY TO: engine/shaders/src/bindless_forward.slang
//   Shared layouts: assets/cpp/shader_interop.h (MaterialParamsBindless, BindlessDrawConstants,
//   InstanceData, MeshVertex, PerFrameCB) -> engine/shaders/include/engine/shaders/
// One source, three back ends (slangc from the version pinned in the profile):
//   SPIR-V: slangc bindless_forward.slang -target spirv -matrix-layout-row-major -fvk-use-scalar-layout \
//             -I engine/shaders/include/engine/shaders -o build/shaders/bindless_forward.spv
//           then: spirv-val --target-env vulkan1.3 --scalar-block-layout build/shaders/bindless_forward.spv
//           -fvk-use-scalar-layout is NOT optional: Slang's default std430 layout moves MeshVertex.Normal
//           12 -> 16 and Tangent 24 -> 32 (stride 48 -> 64) and vertex pulling reads garbage. Verified on
//           Slang 2026.12; probe the pinned slangc (shader_compile_smoke checks ArrayStride 48).
//   DXIL:   one invocation per entry point (needs the dxcompiler library on the host):
//           slangc bindless_forward.slang -target dxil -profile sm_6_6 -matrix-layout-row-major \
//             -I engine/shaders/include/engine/shaders -entry vsMain -o build/shaders/bindless_vs.dxil
//           (same with -entry psMain -o build/shaders/bindless_ps.dxil)
//   Metal:  slangc bindless_forward.slang -target metal -matrix-layout-row-major \
//             -o build/shaders/bindless_forward.metal              (Metal is labelled experimental
//             by the Slang project: tier3 keeps HLSL + DXC primary; verify on a Metal runner)
//
// Bindless model: DescriptorHandle<T>. Every resource is reached through an 8-byte handle that the
// CPU writes into push constants or buffers (GpuHandle on the C++ side):
//   D3D12  : lowers to ResourceDescriptorHeap[handle.x] / SamplerDescriptorHeap[handle.x] (SM 6.6)
//   Vulkan : lowers to Slang's default heap in set 0: binding 0 = SamplerState array, binding 2 =
//            mutable resource array (VK_EXT_mutable_descriptor_type), handle.x = heap index. This is
//            the engine's ONE set 0 layout: DXC is pinned to it with -fvk-bind-sampler-heap 0 0
//            -fvk-bind-resource-heap 2 0 (hal-rhi-and-shaders §5), so HLSL and Slang pipelines share
//            one pipeline layout and one index space. Engine bindings live in sets >= 1 (PerFrameCB:
//            set 1 below). Verified on Slang 2026.12; probe the pinned slangc's reflection.
//   Metal  : the handle IS the MTLResourceID (argument buffers tier 2). Metal cannot build a
//            handle from an integer on the GPU, which is why handles are stored, never computed.
// Non-uniform rule (same as the HLSL file): a handle that can differ across lanes of a wave is
// wrapped in nonuniform() (Slang's NonUniformResourceIndex) at the use site; draw-uniform handles
// from push constants are not.
// Matrices: every shared matrix is row-major (rule 4 of shader_interop.h); always pass
//   -matrix-layout-row-major, the Slang counterpart of DXC -Zpr.
// =============================================================================

#include "shader_interop.h"

[[vk::push_constant]]
ConstantBuffer<BindlessDrawConstants> g_Draw;  // 32 B = the engine's push-constant budget (D3D12 b0 = 8 DWORDs)

[[vk::binding(0, 1)]]
ConstantBuffer<PerFrameCB> g_Frame;

struct VSOutput
{
    float4 position : SV_Position;
    float3 worldPos : TEXCOORD0;
    float3 worldNormal : TEXCOORD1;
    float4 worldTangent : TEXCOORD2;
    float2 uv0 : TEXCOORD3;
    nointerpolation uint materialIndex : TEXCOORD4;
};

[shader("vertex")]
VSOutput vsMain(uint vertexId : SV_VertexID)
{
    // Draw-uniform handles: no nonuniform() needed.
    const InstanceData inst = g_Draw.Instances[g_Draw.InstanceIndex];
    const MeshVertex v = g_Draw.Vertices[vertexId];
    const float4 worldPos = mul(inst.World, float4(v.Position, 1.0f));

    VSOutput o;
    o.position = mul(g_Frame.ViewProj, worldPos);  // reverse-Z projection: near -> 1, far -> 0
    o.worldPos = worldPos.xyz;
    o.worldNormal = normalize(mul((float3x3)inst.WorldIT, v.Normal));
    const float orientationSign = determinant((float3x3)inst.World) < 0.0f ? -1.0f : 1.0f;
    o.worldTangent = float4(normalize(mul((float3x3)inst.World, v.Tangent.xyz)), v.Tangent.w * orientationSign);
    o.uv0 = v.UV0;
    o.materialIndex = g_Draw.MaterialIndex;
    return o;
}

float3 unpackNormalMap(float2 rg, float scale)
{
    float3 n = float3(rg * 2.0f - 1.0f, 0.0f);  // +Y (OpenGL) convention, converted at cook time
    n.xy *= scale;
    n.z = sqrt(saturate(1.0f - dot(n.xy, n.xy)));
    return n;
}

float3 applyNormalMap(float3 N, float4 T, float3 mapN)
{
    const float3 n = normalize(N);
    const float3 t = normalize(T.xyz - n * dot(T.xyz, n));
    const float3 b = cross(n, t) * T.w;
    return normalize(mapN.x * t + mapN.y * b + mapN.z * n);
}

[shader("fragment")]
float4 psMain(VSOutput input) : SV_Target0
{
    // One wave can shade several materials (indirect / multi-draw): material handles are
    // non-uniform, the sampler handle included. The material buffer handle itself comes from push
    // constants (uniform), and materialIndex is an element index, not a descriptor handle.
    const MaterialParamsBindless mat = g_Draw.Materials[input.materialIndex];
    const SamplerState samp = nonuniform(mat.Sampler);
    const float4 albedo = nonuniform(mat.AlbedoTex).Sample(samp, input.uv0) * mat.BaseColor;
#ifdef ALPHA_MASKED  // -D ALPHA_MASKED for alpha-tested materials
    clip(albedo.a - 0.5f);
#endif
    const float3 orm = nonuniform(mat.OrmTex).Sample(samp, input.uv0).rgb;
    const float occlusion = orm.r;
    const float roughness = saturate(orm.g * mat.Roughness);
    const float metallic = saturate(orm.b * mat.Metallic);
    const float3 N = applyNormalMap(input.worldNormal, input.worldTangent,
                                    unpackNormalMap(nonuniform(mat.NormalTex).Sample(samp, input.uv0).rg, mat.NormalScale));
    const float3 V = normalize(g_Frame.CameraPos - input.worldPos);

    // Placeholder lighting: the BRDF module comes from the provider bound to the `pbr_math`
    // capability role (import it here and keep the inputs above unchanged).
    const float3 L = normalize(float3(0.3f, 1.0f, 0.2f));
    const float NdotL = saturate(dot(N, L));
    const float NdotV = saturate(dot(N, V));
    const float3 diffuse = albedo.rgb * (1.0f - metallic);
    const float3 specularTint = lerp(float3(0.04f), albedo.rgb, metallic);
    const float3 lit = (diffuse + specularTint * (1.0f - roughness) * NdotV) * NdotL * occlusion;
    const float3 emissive = nonuniform(mat.EmissiveTex).Sample(samp, input.uv0).rgb * mat.EmissiveColor.rgb * mat.EmissiveIntensity;
    return float4(lit + emissive, albedo.a);
}
