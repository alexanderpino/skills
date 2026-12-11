// -----------------------------------------------------------------------------
// EditorBridge.cs — managed editor side of the engine C ABI
// (blueprint: gameplay-scripting-and-editor; native side: assets/cpp/c_abi_bridge.h)
//
// COPY TO: tools/editor/Engine.Editor.Bridge/EditorBridge.cs (an out-of-process editor; the
//   native library is the `engine_core` shared library built with -DENGINE_CAPI_BUILD).
// Project requirements (this file is not a project scaffold):
//   <TargetFramework>net8.0</TargetFramework>  <LangVersion>12.0</LangVersion>
//   <Nullable>enable</Nullable>  <AllowUnsafeBlocks>true</AllowUnsafeBlocks>
// LibraryImport uses the .NET SDK's built-in source generator: no NuGet package, no WPF needed
// (ICommand lives in System.ObjectModel).
// TESTS GO TO: tools/editor/Engine.Editor.Bridge.Tests/ (xUnit or a console runner) — run them
//   against the real native library, never a mock of it.
//
// Rules:
//   * Exceptions never cross the C ABI. Native status codes become EngineException here, with
//     the native thread-local message (engine_last_error) attached.
//   * Every owning native handle is a SafeHandle; ReleaseHandle never throws (finalizer thread).
//     A WorldHandle holds a reference on its EngineSafeHandle, so the engine cannot be destroyed
//     while a world is alive, whatever order the GC finalizes them in.
//   * Component ABI (type id, abi version, size, alignment, layout hash) is validated against the
//     native record before any memcpy.
//   * MVVM: only the model layer (EngineSession) calls the bridge; view models issue commands.
//   * Undo/redo is transactional: CompoundCommand groups edits; a merge window folds a drag of
//     many edits into one undo step. No static mutable state: one EngineSession per window.
// -----------------------------------------------------------------------------

using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Input;

namespace Engine.Editor.Bridge;

// =============================================================================
// 1. Native status codes (mirror of the ENGINE_* constants in c_abi_bridge.h).
// =============================================================================

public enum EngineError : uint
{
    Ok = 0,
    OutOfMemory = 1,
    InvalidHandle = 2,
    InvalidArgument = 3,
    InvalidState = 4,
    AlreadyInitialized = 5,
    NotInitialized = 6,
    IoError = 7,
    Unsupported = 8,
    VersionMismatch = 9,
    BufferTooSmall = 10,
    CapacityExceeded = 11,
    InternalError = 0xFFFFFFFFu,
}

public sealed class EngineException : Exception
{
    public EngineError Code { get; }
    public EngineException(EngineError code, string message) : base(message) => Code = code;

    internal static void ThrowIfError(EngineError code, string context)
    {
        if (code != EngineError.Ok)
            throw new EngineException(code, $"{context} failed: {code}: {NativeMethods.LastErrorMessage()}");
    }
}

// =============================================================================
// 2. P/Invoke surface. Signatures mirror c_abi_bridge.h exactly; bump ApiVersion with it.
// =============================================================================

[StructLayout(LayoutKind.Sequential)]
internal struct NativeEngineConfig
{
    internal uint StructSize;
    internal uint ApiVersion;
    internal uint MaxWorlds;
    internal uint MaxEntitiesPerWorld;
}

[StructLayout(LayoutKind.Sequential)]
internal struct NativeComponentAbi
{
    internal uint StructSize;
    internal uint ComponentTypeId;
    internal uint AbiVersion;
    internal uint Reserved0;
    internal nuint Size;
    internal nuint Alignment;
    internal ulong LayoutHash;
}

internal static partial class NativeMethods
{
    private const string Lib = "engine_core";
    internal const uint ApiVersion = 1;

    [LibraryImport(Lib, EntryPoint = "engine_get_api_version")]
    [UnmanagedCallConv(CallConvs = new[] { typeof(CallConvCdecl) })]
    internal static partial uint engine_get_api_version();

    [LibraryImport(Lib, EntryPoint = "engine_create")]
    [UnmanagedCallConv(CallConvs = new[] { typeof(CallConvCdecl) })]
    internal static partial EngineError engine_create(in NativeEngineConfig config, out IntPtr outEngine);

    [LibraryImport(Lib, EntryPoint = "engine_destroy")]
    [UnmanagedCallConv(CallConvs = new[] { typeof(CallConvCdecl) })]
    internal static partial EngineError engine_destroy(IntPtr engine);

    [LibraryImport(Lib, EntryPoint = "engine_world_create")]
    [UnmanagedCallConv(CallConvs = new[] { typeof(CallConvCdecl) })]
    internal static partial EngineError engine_world_create(EngineSafeHandle engine, out IntPtr outWorld);

    [LibraryImport(Lib, EntryPoint = "engine_world_destroy")]
    [UnmanagedCallConv(CallConvs = new[] { typeof(CallConvCdecl) })]
    internal static partial EngineError engine_world_destroy(IntPtr world);

    [LibraryImport(Lib, EntryPoint = "engine_entity_spawn")]
    [UnmanagedCallConv(CallConvs = new[] { typeof(CallConvCdecl) })]
    internal static partial EngineError engine_entity_spawn(WorldHandle world, out ulong outEntityId);

    [LibraryImport(Lib, EntryPoint = "engine_entity_destroy")]
    [UnmanagedCallConv(CallConvs = new[] { typeof(CallConvCdecl) })]
    internal static partial EngineError engine_entity_destroy(WorldHandle world, ulong entityId);

    [LibraryImport(Lib, EntryPoint = "engine_component_get_abi")]
    [UnmanagedCallConv(CallConvs = new[] { typeof(CallConvCdecl) })]
    internal static partial EngineError engine_component_get_abi(uint componentTypeId, ref NativeComponentAbi abi);

    [LibraryImport(Lib, EntryPoint = "engine_component_set")]
    [UnmanagedCallConv(CallConvs = new[] { typeof(CallConvCdecl) })]
    internal static unsafe partial EngineError engine_component_set(
        WorldHandle world, ulong entityId, uint componentTypeId, void* data, nuint byteCount);

    [LibraryImport(Lib, EntryPoint = "engine_component_get")]
    [UnmanagedCallConv(CallConvs = new[] { typeof(CallConvCdecl) })]
    internal static unsafe partial EngineError engine_component_get(
        WorldHandle world, ulong entityId, uint componentTypeId, void* outData, nuint byteCount);

    [LibraryImport(Lib, EntryPoint = "engine_last_error")]
    [UnmanagedCallConv(CallConvs = new[] { typeof(CallConvCdecl) })]
    internal static unsafe partial EngineError engine_last_error(byte* buffer, nuint capacity, out nuint outLength);

    /// <summary>UTF-8 last error of the calling thread (the native side is thread-local).</summary>
    internal static unsafe string LastErrorMessage()
    {
        Span<byte> buffer = stackalloc byte[256];
        fixed (byte* p = buffer)
        {
            var err = engine_last_error(p, (nuint)buffer.Length, out var length);
            if (err != EngineError.Ok) return $"(no message: {err})";
            var n = (int)Math.Min(length, (nuint)buffer.Length);
            return Encoding.UTF8.GetString(buffer[..n]);
        }
    }
}

// =============================================================================
// 3. SafeHandle wrappers: guaranteed release, correct destruction order.
// =============================================================================

/// <summary>Owning handle of the native engine instance.</summary>
public sealed class EngineSafeHandle : SafeHandle
{
    private EngineSafeHandle() : base(IntPtr.Zero, ownsHandle: true) { }

    public override bool IsInvalid => handle == IntPtr.Zero;

    public static EngineSafeHandle Create(uint maxWorlds, uint maxEntitiesPerWorld)
    {
        var native = NativeMethods.engine_get_api_version();
        if (native != NativeMethods.ApiVersion)
            throw new EngineException(EngineError.VersionMismatch,
                $"native engine_core API {native}, managed bridge expects {NativeMethods.ApiVersion}");
        var config = new NativeEngineConfig
        {
            StructSize = (uint)Unsafe.SizeOf<NativeEngineConfig>(),
            ApiVersion = NativeMethods.ApiVersion,
            MaxWorlds = maxWorlds,
            MaxEntitiesPerWorld = maxEntitiesPerWorld,
        };
        var err = NativeMethods.engine_create(in config, out var raw);
        EngineException.ThrowIfError(err, nameof(NativeMethods.engine_create));
        if (raw == IntPtr.Zero)
            throw new EngineException(EngineError.InvalidHandle, "engine_create returned success with a null handle");
        var h = new EngineSafeHandle();
        h.SetHandle(raw);
        return h;
    }

    // Finalizer thread: never throw. Fails (returns false) only if a world is still alive, which
    // the WorldHandle reference count makes impossible.
    protected override bool ReleaseHandle() => NativeMethods.engine_destroy(handle) == EngineError.Ok;
}

/// <summary>Owning handle of a native world. Keeps its engine alive until released.</summary>
public sealed class WorldHandle : SafeHandle
{
    private EngineSafeHandle? _engine;

    private WorldHandle() : base(IntPtr.Zero, ownsHandle: true) { }

    public override bool IsInvalid => handle == IntPtr.Zero;

    public static WorldHandle Create(EngineSafeHandle engine)
    {
        ArgumentNullException.ThrowIfNull(engine);
        var added = false;
        engine.DangerousAddRef(ref added);  // released in ReleaseHandle
        try
        {
            var err = NativeMethods.engine_world_create(engine, out var raw);
            EngineException.ThrowIfError(err, nameof(NativeMethods.engine_world_create));
            var h = new WorldHandle { _engine = engine };
            h.SetHandle(raw);
            added = false;  // ownership of the reference moved to h
            return h;
        }
        finally
        {
            if (added) engine.DangerousRelease();
        }
    }

    protected override bool ReleaseHandle()
    {
        var ok = NativeMethods.engine_world_destroy(handle) == EngineError.Ok;
        _engine?.DangerousRelease();
        _engine = null;
        return ok;
    }
}

/// <summary>Non-owning entity id: (generation &lt;&lt; 32) | (index + 1). 0 is invalid.</summary>
public readonly record struct EntityId(ulong Value)
{
    public static EntityId Invalid => new(0UL);
    public bool IsValid => Value != 0UL;
}

// =============================================================================
// 4. Component ABI: managed mirrors are validated against the native record before any copy.
// =============================================================================

[AttributeUsage(AttributeTargets.Struct, AllowMultiple = false, Inherited = false)]
public sealed class EngineComponentAbiAttribute(
    uint componentTypeId, int nativeSize, int nativeAlignment, uint abiVersion, ulong layoutHash) : Attribute
{
    public uint ComponentTypeId { get; } = componentTypeId;
    public int NativeSize { get; } = nativeSize;
    public int NativeAlignment { get; } = nativeAlignment;
    public uint AbiVersion { get; } = abiVersion;
    public ulong LayoutHash { get; } = layoutHash;
}

/// <summary>Mirror of EngineTransform (c_abi_bridge.h). Layout hash must match ENGINE_TRANSFORM_LAYOUT_HASH.</summary>
[StructLayout(LayoutKind.Sequential, Pack = 4)]
[EngineComponentAbi(componentTypeId: 1, nativeSize: 40, nativeAlignment: 4, abiVersion: 1, layoutHash: 0xcced8b569bc2d5f5UL)]
public struct Transform
{
    public float PositionX, PositionY, PositionZ;
    public float RotationX, RotationY, RotationZ, RotationW;
    public float ScaleX, ScaleY, ScaleZ;

    public static Transform Identity => new() { RotationW = 1f, ScaleX = 1f, ScaleY = 1f, ScaleZ = 1f };
}

internal static class ComponentAbi<T> where T : unmanaged
{
    private static bool s_validated;  // per closed generic type; validation is idempotent

    internal static uint Validate()
    {
        var abi = typeof(T).GetCustomAttribute<EngineComponentAbiAttribute>()
            ?? throw new InvalidOperationException($"{typeof(T).FullName} must declare EngineComponentAbiAttribute");
        if (s_validated) return abi.ComponentTypeId;
        var structLayout = typeof(T).StructLayoutAttribute;
        if (structLayout is null || structLayout.Value is not (LayoutKind.Sequential or LayoutKind.Explicit) ||
            structLayout.Pack == 0)
            throw new InvalidOperationException($"{typeof(T).FullName} must declare StructLayout with an explicit Pack");

        var native = new NativeComponentAbi { StructSize = (uint)Unsafe.SizeOf<NativeComponentAbi>() };
        var err = NativeMethods.engine_component_get_abi(abi.ComponentTypeId, ref native);
        EngineException.ThrowIfError(err, nameof(NativeMethods.engine_component_get_abi));
        if (abi.AbiVersion == 0 || abi.LayoutHash == 0 ||
            native.ComponentTypeId != abi.ComponentTypeId ||
            native.AbiVersion != abi.AbiVersion ||
            native.Size != (nuint)abi.NativeSize ||
            native.Alignment != (nuint)abi.NativeAlignment ||
            native.LayoutHash != abi.LayoutHash ||
            abi.NativeSize != Unsafe.SizeOf<T>() ||
            Marshal.SizeOf<T>() != Unsafe.SizeOf<T>())
            throw new InvalidOperationException($"{typeof(T).FullName} has incompatible native ABI metadata");
        s_validated = true;
        return abi.ComponentTypeId;
    }
}

// =============================================================================
// 5. Model: the only layer that talks to the bridge.
// =============================================================================

public sealed class EngineSession : IDisposable
{
    private readonly EngineSafeHandle _engine;
    public WorldHandle World { get; }
    public UndoRedoStack History { get; }

    public EngineSession(uint maxEntities = 4096, TimeSpan? mergeWindow = null, Func<TimeSpan>? clock = null)
    {
        _engine = EngineSafeHandle.Create(maxWorlds: 1, maxEntitiesPerWorld: maxEntities);
        World = WorldHandle.Create(_engine);
        History = new UndoRedoStack(mergeWindow ?? TimeSpan.FromMilliseconds(500), clock);
    }

    public EntityId Spawn()
    {
        ObjectDisposedException.ThrowIf(World.IsClosed, World);
        var err = NativeMethods.engine_entity_spawn(World, out var id);
        EngineException.ThrowIfError(err, nameof(NativeMethods.engine_entity_spawn));
        return new EntityId(id);
    }

    public void Destroy(EntityId entity)
    {
        ObjectDisposedException.ThrowIf(World.IsClosed, World);
        var err = NativeMethods.engine_entity_destroy(World, entity.Value);
        EngineException.ThrowIfError(err, nameof(NativeMethods.engine_entity_destroy));
    }

    public unsafe void SetComponent<T>(EntityId entity, in T value) where T : unmanaged
    {
        ObjectDisposedException.ThrowIf(World.IsClosed, World);
        if (!entity.IsValid) throw new ArgumentException("Entity id must be nonzero", nameof(entity));
        var typeId = ComponentAbi<T>.Validate();
        T copy = value;
        var err = NativeMethods.engine_component_set(World, entity.Value, typeId, &copy, (nuint)sizeof(T));
        EngineException.ThrowIfError(err, nameof(NativeMethods.engine_component_set));
    }

    public unsafe T GetComponent<T>(EntityId entity) where T : unmanaged
    {
        ObjectDisposedException.ThrowIf(World.IsClosed, World);
        if (!entity.IsValid) throw new ArgumentException("Entity id must be nonzero", nameof(entity));
        var typeId = ComponentAbi<T>.Validate();
        T result = default;
        var err = NativeMethods.engine_component_get(World, entity.Value, typeId, &result, (nuint)sizeof(T));
        EngineException.ThrowIfError(err, nameof(NativeMethods.engine_component_get));
        return result;
    }

    public void Dispose()
    {
        World.Dispose();    // releases its reference on the engine
        _engine.Dispose();  // native destroy runs when the last reference is gone
    }
}

// =============================================================================
// 6. Undo / redo: reversible editor commands, transactions, merge window.
//    Kept separate from ICommand (UI invocation) so binding never conflates with history.
// =============================================================================

public interface IEditorCommand
{
    string Description { get; }
    void Execute();
    void Undo();
    /// <summary>Absorb `next` (already executed) into this command; true when merged.</summary>
    bool TryMergeWith(IEditorCommand next);
}

/// <summary>Atomic group: executes in order, undoes in reverse, rolls back on a failed step.</summary>
public sealed class CompoundCommand : IEditorCommand
{
    private readonly List<IEditorCommand> _children = new();
    public CompoundCommand(string description) => Description = description;
    public string Description { get; }
    public int Count => _children.Count;

    internal void AddExecuted(IEditorCommand cmd) => _children.Add(cmd);

    public void Execute()
    {
        var done = 0;
        try
        {
            for (; done < _children.Count; ++done) _children[done].Execute();
        }
        catch
        {
            for (var i = done - 1; i >= 0; --i) _children[i].Undo();
            throw;
        }
    }

    public void Undo()
    {
        for (var i = _children.Count - 1; i >= 0; --i) _children[i].Undo();
    }

    public bool TryMergeWith(IEditorCommand next) => false;  // transactions are explicit boundaries
}

/// <summary>Sets one component value. Consecutive edits of the same entity+type merge.</summary>
public sealed class SetComponentCommand<T> : IEditorCommand where T : unmanaged
{
    private readonly EngineSession _session;
    private readonly EntityId _entity;
    private readonly T _before;
    private T _after;

    public SetComponentCommand(EngineSession session, EntityId entity, T after, string description)
    {
        _session = session;
        _entity = entity;
        _before = session.GetComponent<T>(entity);
        _after = after;
        Description = description;
    }

    public string Description { get; }
    public void Execute() => _session.SetComponent(_entity, _after);
    public void Undo() => _session.SetComponent(_entity, _before);

    public bool TryMergeWith(IEditorCommand next)
    {
        if (next is not SetComponentCommand<T> other || other._entity != _entity) return false;
        _after = other._after;  // keep the oldest "before", adopt the newest "after"
        return true;
    }
}

public sealed class UndoRedoStack
{
    private readonly List<IEditorCommand> _undo = new();  // end = top
    private readonly List<IEditorCommand> _redo = new();
    private readonly TimeSpan _mergeWindow;
    private readonly Func<TimeSpan> _clock;
    private readonly int _maxDepth;
    private TimeSpan _lastExecute = TimeSpan.MinValue;
    private bool _mergeBarrier = true;
    private CompoundCommand? _open;

    public UndoRedoStack(TimeSpan mergeWindow, Func<TimeSpan>? clock = null, int maxDepth = 1000)
    {
        if (mergeWindow < TimeSpan.Zero) throw new ArgumentOutOfRangeException(nameof(mergeWindow));
        if (maxDepth < 1) throw new ArgumentOutOfRangeException(nameof(maxDepth));
        _mergeWindow = mergeWindow;
        var sw = Stopwatch.StartNew();
        _clock = clock ?? (() => sw.Elapsed);
        _maxDepth = maxDepth;
    }

    public event EventHandler? HistoryChanged;
    public bool CanUndo => _open is null && _undo.Count > 0;
    public bool CanRedo => _open is null && _redo.Count > 0;
    public int UndoDepth => _undo.Count;
    public string? NextUndoDescription => _undo.Count > 0 ? _undo[^1].Description : null;

    /// <summary>Executes and records. Within a transaction the command joins the compound.
    /// Otherwise it merges into the top entry when inside the merge window.</summary>
    public void Execute(IEditorCommand cmd)
    {
        ArgumentNullException.ThrowIfNull(cmd);
        cmd.Execute();  // throws => nothing recorded
        if (_open is not null)
        {
            _open.AddExecuted(cmd);
            return;
        }
        var now = _clock();
        var merged = !_mergeBarrier && _undo.Count > 0 && now - _lastExecute <= _mergeWindow &&
                     _undo[^1].TryMergeWith(cmd);
        if (!merged) Push(cmd);
        _lastExecute = now;
        _mergeBarrier = false;
        _redo.Clear();
        HistoryChanged?.Invoke(this, EventArgs.Empty);
    }

    /// <summary>Breaks the merge chain (call on mouse-up / focus change).</summary>
    public void SealMerge() => _mergeBarrier = true;

    public Transaction BeginTransaction(string description)
    {
        if (_open is not null) throw new InvalidOperationException("transactions do not nest");
        _open = new CompoundCommand(description);
        return new Transaction(this);
    }

    public void Undo()
    {
        if (!CanUndo) return;
        var cmd = _undo[^1];
        cmd.Undo();
        _undo.RemoveAt(_undo.Count - 1);
        _redo.Add(cmd);
        _mergeBarrier = true;
        HistoryChanged?.Invoke(this, EventArgs.Empty);
    }

    public void Redo()
    {
        if (!CanRedo) return;
        var cmd = _redo[^1];
        cmd.Execute();
        _redo.RemoveAt(_redo.Count - 1);
        _undo.Add(cmd);
        _mergeBarrier = true;
        HistoryChanged?.Invoke(this, EventArgs.Empty);
    }

    private void Push(IEditorCommand cmd)
    {
        _undo.Add(cmd);
        if (_undo.Count > _maxDepth) _undo.RemoveAt(0);  // drop the oldest step
    }

    /// <summary>Commit() records one undo step; Dispose() without Commit() rolls everything back.</summary>
    public sealed class Transaction : IDisposable
    {
        private UndoRedoStack? _owner;
        internal Transaction(UndoRedoStack owner) => _owner = owner;

        public void Commit()
        {
            var owner = _owner ?? throw new InvalidOperationException("transaction already finished");
            var compound = owner._open!;
            owner._open = null;
            _owner = null;
            if (compound.Count == 0) return;
            owner.Push(compound);
            owner._mergeBarrier = true;
            owner._redo.Clear();
            owner.HistoryChanged?.Invoke(owner, EventArgs.Empty);
        }

        public void Dispose()
        {
            if (_owner is null) return;
            var compound = _owner._open!;
            _owner._open = null;
            _owner = null;
            compound.Undo();  // roll back what already executed
        }
    }
}

// =============================================================================
// 7. MVVM primitives and one view model.
// =============================================================================

public abstract class ViewModelBase : INotifyPropertyChanged
{
    public event PropertyChangedEventHandler? PropertyChanged;

    protected void OnPropertyChanged([CallerMemberName] string? propertyName = null)
        => PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(propertyName));

    protected bool SetField<T>(ref T field, T value, [CallerMemberName] string? propertyName = null)
    {
        if (EqualityComparer<T>.Default.Equals(field, value)) return false;
        field = value;
        OnPropertyChanged(propertyName);
        return true;
    }
}

public sealed class RelayCommand : ICommand
{
    private readonly Action<object?> _execute;
    private readonly Predicate<object?>? _canExecute;

    public RelayCommand(Action<object?> execute, Predicate<object?>? canExecute = null)
    {
        _execute = execute ?? throw new ArgumentNullException(nameof(execute));
        _canExecute = canExecute;
    }

    public event EventHandler? CanExecuteChanged;
    public bool CanExecute(object? parameter) => _canExecute?.Invoke(parameter) ?? true;
    public void Execute(object? parameter) => _execute(parameter);
    public void RaiseCanExecuteChanged() => CanExecuteChanged?.Invoke(this, EventArgs.Empty);
}

/// <summary>Inspector view model for one entity's Transform. Edits go through history.</summary>
public sealed class TransformViewModel : ViewModelBase
{
    private readonly EngineSession _session;
    private readonly EntityId _entity;

    public TransformViewModel(EngineSession session, EntityId entity)
    {
        _session = session;
        _entity = entity;
        UndoCommand = new RelayCommand(_ => _session.History.Undo(), _ => _session.History.CanUndo);
        RedoCommand = new RelayCommand(_ => _session.History.Redo(), _ => _session.History.CanRedo);
        _session.History.HistoryChanged += (_, _) =>
        {
            UndoCommand.RaiseCanExecuteChanged();
            RedoCommand.RaiseCanExecuteChanged();
            OnPropertyChanged(nameof(PositionX));
        };
    }

    public RelayCommand UndoCommand { get; }
    public RelayCommand RedoCommand { get; }

    public float PositionX
    {
        get => _session.GetComponent<Transform>(_entity).PositionX;
        set
        {
            var t = _session.GetComponent<Transform>(_entity);
            if (t.PositionX.Equals(value)) return;
            t.PositionX = value;
            _session.History.Execute(new SetComponentCommand<Transform>(_session, _entity, t, "Move X"));
        }
    }
}

// =============================================================================
// 8. Reflection-driven PropertyInspector: descriptors the UI layer turns into widgets.
// =============================================================================

public enum EditorWidgetKind { Text, Number, Checkbox, Color, Vector3, Enum, AssetRef, Nested }

public sealed record PropertyDescriptor(
    string Name, Type Type, EditorWidgetKind Widget, Func<object?> Getter, Action<object?> Setter, bool ReadOnly);

[AttributeUsage(AttributeTargets.Property)]
public sealed class InspectorAttribute : Attribute
{
    public string? DisplayName { get; init; }
    public bool Hidden { get; init; }
    public bool ReadOnly { get; init; }
}

/// <summary>Marker so the inspector recognises asset references (stable GUIDs, never paths).</summary>
public interface IAssetReference
{
    Guid AssetGuid { get; }
}

public static class PropertyInspector
{
    public static IReadOnlyList<PropertyDescriptor> Inspect(object target)
    {
        ArgumentNullException.ThrowIfNull(target);
        var type = target.GetType();
        var props = type.GetProperties(BindingFlags.Public | BindingFlags.Instance);
        var list = new List<PropertyDescriptor>(props.Length);
        foreach (var p in props)
        {
            var attr = p.GetCustomAttribute<InspectorAttribute>();
            if (attr?.Hidden == true) continue;
            if (p.GetIndexParameters().Length > 0) continue;
            if (p.GetMethod?.IsPublic != true) continue;
            var readOnly = attr?.ReadOnly == true || p.SetMethod?.IsPublic != true;
            list.Add(new PropertyDescriptor(
                Name: attr?.DisplayName ?? p.Name,
                Type: p.PropertyType,
                Widget: ClassifyWidget(p.PropertyType),
                Getter: () => p.GetValue(target),
                Setter: v =>
                {
                    if (readOnly) throw new InvalidOperationException($"{type.Name}.{p.Name} is read-only");
                    if (v is null && p.PropertyType.IsValueType && Nullable.GetUnderlyingType(p.PropertyType) is null)
                        throw new ArgumentException($"{p.Name} does not accept null", nameof(v));
                    if (v is not null && !p.PropertyType.IsInstanceOfType(v))
                        throw new ArgumentException($"{p.Name} requires {p.PropertyType.FullName}", nameof(v));
                    p.SetValue(target, v);
                },
                ReadOnly: readOnly));
        }
        return list;
    }

    private static EditorWidgetKind ClassifyWidget(Type t)
    {
        if (t == typeof(bool)) return EditorWidgetKind.Checkbox;
        if (t == typeof(string)) return EditorWidgetKind.Text;
        if (t.IsEnum) return EditorWidgetKind.Enum;
        if (IsNumeric(t)) return EditorWidgetKind.Number;
        if (t.Name is "Vector3" or "Vec3" or "Float3") return EditorWidgetKind.Vector3;
        if (t.Name is "Color" or "LinearColor") return EditorWidgetKind.Color;
        if (typeof(IAssetReference).IsAssignableFrom(t)) return EditorWidgetKind.AssetRef;
        return EditorWidgetKind.Nested;
    }

    private static bool IsNumeric(Type t) =>
        t == typeof(byte) || t == typeof(sbyte) || t == typeof(short) || t == typeof(ushort) ||
        t == typeof(int) || t == typeof(uint) || t == typeof(long) || t == typeof(ulong) ||
        t == typeof(float) || t == typeof(double) || t == typeof(decimal);
}
