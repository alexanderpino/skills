#!/usr/bin/env python3
"""Incremental asset cooker with a content-addressed derived-data cache (DDC).

COPY TO: tools/asset-pipeline/asset_cooker.py in the target repo (blueprint: assets-providers-and-cooker).
Replace the passthrough backends with real ones (KTX2 texture encode, meshoptimizer, shader compile, audio
encode); keep the GUID, graph, key, snapshot, publish and manifest machinery unchanged.

Pipeline:
    discover/manifest -> GUIDs from the registry -> CookGraph (DAG, Kahn topo sort, cycle named) -> ready levels
    -> per asset: hash source -> DDC key -> DDC hit? verified copy : snapshot + backend.cook
    -> hash output -> DDC put -> atomic publish of <output>/<platform>/<ab>/<cd>/<64-hex key>.bin
    -> (no failures) <platform>/manifest.json (GUID -> key, output hash, type, dep GUIDs, blob)
       + <platform>/reload.json (hot-reload list vs the previous manifest) + stale-blob prune
    -> <platform>/cook_report.json (always)

Identity: a GUID is a random 128-bit id (32 hex) assigned once, the first time a source is cooked, and stored
in the committed registry (default <input>/../asset_guids.json, {"version": 1, "guids": {rel: guid}}). It is
never derived from the path: moving a source moves its registry key (--rename-guid OLD NEW), the GUID stays.
CI cooks with --frozen-guids, so a source without a committed GUID fails instead of getting a fresh random one.

DDC key (one hasher over length-prefixed fields, domain "engine-ddc/v1"):
    hash namespace | cooker identity | platform | kind | backend identity | tool versions (sorted JSON)
    | cook params (sorted JSON, NaN/Inf rejected) | source content hash | sorted (dep GUID, dep output hash) pairs

Hashing: BLAKE3 when the `blake3` package is importable; otherwise hashlib.blake2b-256 with a loud warning.
The algorithm is the key namespace ("blake3:" or "blake2b-fallback:"), entries live under <ddc>/<namespace>/,
and a DDC root records its namespace in NAMESPACE: one root never mixes algorithms. Use --require-blake3 in CI
to turn the fallback into an error. Everything else is the Python standard library (Python >= 3.9).

Usage:
    python3 tools/asset-pipeline/asset_cooker.py --platform linux --input assets/raw \
        --output assets/cooked --ddc build/ddc [--manifest assets/cook_manifest.json] [--jobs 8] \
        [--guids assets/asset_guids.json] [--frozen-guids]
    python3 tools/asset-pipeline/asset_cooker.py --input assets/raw --rename-guid OLD_REL NEW_REL
    python3 tools/asset-pipeline/asset_cooker.py --selftest

Manifest (optional; without it every regular file under --input is cooked, kind chosen by extension):
    {"version": 1, "assets": [{"source": "textures/rock_albedo.png", "kind": "texture",
      "params": {"format": "bc7", "color_space": "srgb"}, "deps": []}]}

Exit codes: 0 all assets cooked or cache-hit; 1 one or more assets failed (or a self-test check failed);
2 bad arguments or environment.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType
from typing import Dict, List, Mapping, Optional, Protocol, Sequence, Tuple

try:
    import blake3 as _blake3  # type: ignore[import-not-found]
except ImportError:
    _blake3 = None

log = logging.getLogger("asset_cooker")

COOKER_IDENTITY = "engine-asset-cooker/v3"
KEY_DOMAIN = b"engine-ddc/v1"

if _blake3 is not None:
    HASH_NAMESPACE = "blake3"
    HASH_WARNING: Optional[str] = None
else:
    HASH_NAMESPACE = "blake2b-fallback"
    HASH_WARNING = ("blake3 is not importable: using hashlib.blake2b-256 under the 'blake2b-fallback' key "
                    "namespace. Keys are not interchangeable with blake3 keys; install blake3 for production "
                    "cooks (pip install blake3) or pass --require-blake3 to fail instead.")

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_GUID = re.compile(r"^[0-9a-f]{32}$")
_PLATFORM_ID = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
KINDS = ("texture", "mesh", "audio", "shader", "material", "level", "raw")
EXT_TO_KIND = {
    ".png": "texture", ".exr": "texture", ".ktx2": "texture",
    ".gltf": "mesh", ".glb": "mesh",
    ".wav": "audio", ".flac": "audio", ".ogg": "audio",
    ".hlsl": "shader", ".slang": "shader",
    ".material": "material", ".level": "level",
}


def _new_hasher():
    return _blake3.blake3() if _blake3 is not None else hashlib.blake2b(digest_size=32)


def content_hash(path: Path, *, chunk: int = 1 << 20) -> str:
    """Namespaced digest of a regular, non-symlink file."""
    if path.is_symlink() or not path.is_file():
        raise OSError(f"hash input must be a regular, non-symlink file: {path}")
    h = _new_hasher()
    with path.open("rb") as f:
        for buf in iter(lambda: f.read(chunk), b""):
            h.update(buf)
    return f"{HASH_NAMESPACE}:{h.hexdigest()}"


def canonical_json(value: object) -> str:
    """Deterministic JSON: sorted keys, no whitespace, NaN/Inf rejected (they break key stability)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=True)


def ddc_key(fields: Sequence[str]) -> str:
    """Length-prefixed fold so ("ab", "c") and ("a", "bc") never collide."""
    h = _new_hasher()
    h.update(KEY_DOMAIN)
    for item in fields:
        data = item.encode("utf-8")
        h.update(len(data).to_bytes(8, "little"))
        h.update(data)
    return f"{HASH_NAMESPACE}:{h.hexdigest()}"


def _split_key(key: str) -> Tuple[str, str]:
    ns, sep, hex_ = key.partition(":")
    if not sep or ns != HASH_NAMESPACE or not _HEX64.match(hex_):
        raise ValueError(f"malformed or foreign-namespace digest: {key!r}")
    return ns, hex_


def _atomic_copy_verified(src: Path, dest: Path, expected_hash: str) -> str:
    """Copy to a same-directory unique temp, verify, then os.replace (atomic on one filesystem)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f"{dest.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        shutil.copyfile(src, tmp)
        actual = content_hash(tmp)
        if actual != expected_hash:
            raise ValueError(f"content hash mismatch: expected {expected_hash}, got {actual}")
        os.replace(tmp, dest)
        return actual
    finally:
        tmp.unlink(missing_ok=True)


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class GuidRegistry:
    """Committed source -> GUID map. GUIDs are random, assigned once and never derived from paths."""

    def __init__(self, path: Path, *, frozen: bool = False) -> None:
        self.path, self.frozen, self.added = path, frozen, []  # type: Path, bool, List[str]
        doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"version": 1, "guids": {}}
        guids = doc.get("guids") if isinstance(doc, dict) else None
        if not isinstance(doc, dict) or doc.get("version") != 1 or not isinstance(guids, dict):
            raise ValueError(f"{path}: expected {{\"version\": 1, \"guids\": {{rel: guid}}}}")
        bad = [r for r, g in guids.items() if not isinstance(g, str) or not _GUID.match(g)]
        if bad or len(set(guids.values())) != len(guids):
            raise ValueError(f"{path}: malformed or duplicate GUIDs ({', '.join(bad) or 'duplicate values'})")
        self.guids: Dict[str, str] = dict(guids)

    def guid_for(self, rel: str) -> str:
        if rel not in self.guids:
            if self.frozen:
                raise ValueError(f"{rel} has no GUID in {self.path} (--frozen-guids): cook once without the flag "
                                 "and commit the registry")
            taken = set(self.guids.values())
            guid = uuid.uuid4().hex
            while guid in taken:
                guid = uuid.uuid4().hex
            self.guids[rel] = guid
            self.added.append(rel)
        return self.guids[rel]

    def assign(self, graph: "CookGraph") -> Dict[str, str]:
        return {d.rel: self.guid_for(d.rel) for d in graph.descriptors()}

    def rename(self, old: str, new: str) -> str:
        if old not in self.guids or new in self.guids:
            raise ValueError(f"cannot move GUID: {old!r} unknown or {new!r} already has one")
        self.guids[new] = self.guids.pop(old)
        self.added.append(new)
        return self.guids[new]

    def save(self) -> None:
        if self.added:
            _atomic_write_text(self.path, json.dumps({"version": 1, "guids": self.guids}, indent=2, sort_keys=True)
                               + "\n")
            self.added = []


class Ddc:
    """Content-addressed store: <root>/<namespace>/<ab>/<cd>/<hex>.bin plus <hex>.hash (output digest)."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        marker = self.root / "NAMESPACE"
        if marker.exists():
            recorded = marker.read_text(encoding="ascii").strip()
            if recorded != HASH_NAMESPACE:
                raise ValueError(f"DDC root {self.root} holds '{recorded}' keys; this cooker produces "
                                 f"'{HASH_NAMESPACE}' keys. Use a separate --ddc root per namespace.")
        else:
            marker.write_text(HASH_NAMESPACE + "\n", encoding="ascii")

    def path_for(self, key: str) -> Path:
        ns, hex_ = _split_key(key)
        path = (self.root / ns / hex_[:2] / hex_[2:4] / f"{hex_}.bin").resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("DDC key escapes cache root")
        return path

    def get(self, key: str, dest: Path) -> Optional[str]:
        """Publish a verified entry to dest and return its output hash; discard corrupt entries."""
        blob = self.path_for(key)
        meta = blob.with_suffix(".hash")
        try:
            expected = meta.read_text(encoding="ascii").strip()
            _split_key(expected)
        except (OSError, UnicodeError, ValueError):
            return None
        if blob.is_symlink() or not blob.is_file():
            return None
        try:
            return _atomic_copy_verified(blob, dest, expected)
        except (OSError, ValueError):
            log.warning("discarding corrupt DDC entry %s", key)
            for p in (blob, meta):
                p.unlink(missing_ok=True)
            return None

    def put(self, key: str, src: Path, output_hash: str) -> None:
        """Insert src under key. Concurrent writers of one key are equivalent: last rename wins."""
        blob = self.path_for(key)
        _atomic_copy_verified(src, blob, output_hash)
        meta = blob.with_suffix(".hash")
        tmp = meta.with_name(f"{meta.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
        try:
            tmp.write_text(output_hash + "\n", encoding="ascii")
            os.replace(tmp, meta)
        finally:
            tmp.unlink(missing_ok=True)


@dataclass(frozen=True)
class AssetDescriptor:
    """One source asset. `rel` (POSIX, relative to --input) names the source; its identity is the registry GUID."""
    source: Path
    rel: str
    kind: str
    params: Mapping[str, object] = field(default_factory=dict)
    deps: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        parts = self.rel.split("/")
        if not self.rel or self.rel.startswith("/") or any(p in ("", ".", "..") for p in parts) or "\\" in self.rel:
            raise ValueError(f"asset id must be a contained relative POSIX path: {self.rel!r}")
        if self.kind not in KINDS:
            raise ValueError(f"unknown asset kind {self.kind!r} for {self.rel}")
        if len(set(self.deps)) != len(self.deps) or self.rel in self.deps:
            raise ValueError(f"duplicate or self dependency in {self.rel}")
        canonical_json(dict(self.params))


class CookGraph:
    """DAG of descriptors; edges point from an asset to the assets it consumes."""

    def __init__(self) -> None:
        self._nodes: Dict[str, AssetDescriptor] = {}

    def add(self, d: AssetDescriptor) -> None:
        if d.rel in self._nodes:
            raise ValueError(f"duplicate asset id: {d.rel}")
        self._nodes[d.rel] = d

    def __len__(self) -> int:
        return len(self._nodes)

    def descriptor(self, asset_id: str) -> AssetDescriptor:
        return self._nodes[asset_id]

    def descriptors(self) -> List[AssetDescriptor]:
        return [self._nodes[k] for k in sorted(self._nodes)]

    def levels(self) -> List[List[AssetDescriptor]]:
        """Kahn's algorithm, O(V+E), grouped into ready levels sorted by id (deterministic order)."""
        indeg = {n: 0 for n in self._nodes}
        users: Dict[str, List[str]] = {n: [] for n in self._nodes}
        for d in self._nodes.values():
            for dep in d.deps:
                if dep not in self._nodes:
                    raise ValueError(f"missing dependency: {dep} (required by {d.rel})")
                indeg[d.rel] += 1
                users[dep].append(d.rel)
        level = sorted(n for n, k in indeg.items() if k == 0)
        out: List[List[AssetDescriptor]] = []
        seen = 0
        while level:
            out.append([self._nodes[n] for n in level])
            seen += len(level)
            nxt: List[str] = []
            for n in level:
                for u in users[n]:
                    indeg[u] -= 1
                    if indeg[u] == 0:
                        nxt.append(u)
            level = sorted(nxt)
        if seen != len(self._nodes):
            raise ValueError("cycle in cook graph: " + " -> ".join(self._find_cycle(indeg)))
        return out

    def _find_cycle(self, indeg: Mapping[str, int]) -> List[str]:
        remaining = {n for n, k in indeg.items() if k > 0}
        node = min(remaining)
        path: List[str] = []
        index: Dict[str, int] = {}
        while node not in index:
            index[node] = len(path)
            path.append(node)
            node = min(dep for dep in self._nodes[node].deps if dep in remaining)
        return path[index[node]:] + [node]


@dataclass(frozen=True)
class CookContext:
    """Read-only per-asset inputs: verified snapshots of every dependency's cooked artifact."""
    platform: str
    dependency_artifacts: Mapping[str, Path]
    dependency_hashes: Mapping[str, str]


class CookBackend(Protocol):
    """Output MUST be a pure function of (source bytes, params, platform, dependency artifacts):
    no timestamps, absolute paths, hostnames or iteration-order effects, or the DDC thrashes."""
    cache_identity: str

    def tool_versions(self) -> Mapping[str, str]:
        """Versions of every external tool that affects output bytes (folded into the key)."""
        raise NotImplementedError

    def cook(self, d: AssetDescriptor, ctx: CookContext, dest: Path) -> None:
        """Write exactly one regular file at dest."""
        raise NotImplementedError


class PassthroughBackend:
    """Byte copy. Stand-in for real backends during bring-up."""
    cache_identity = "passthrough/copyfile/v1"

    def tool_versions(self) -> Mapping[str, str]:
        return {}

    def cook(self, d: AssetDescriptor, ctx: CookContext, dest: Path) -> None:
        shutil.copyfile(d.source, dest)


class ExternalToolBackend:
    """Runs a command-line converter without a shell. argv tokens may contain {src}, {dst}, {platform}
    and {param:NAME}. The tool's version line is probed once and becomes part of every key."""

    def __init__(self, name: str, argv: Sequence[str], version_argv: Sequence[str], timeout_s: float = 600.0):
        self.name, self.argv, self.version_argv, self.timeout_s = name, list(argv), list(version_argv), timeout_s
        self.cache_identity = f"external/{name}/v1"
        self._version: Optional[str] = None

    def tool_versions(self) -> Mapping[str, str]:
        if self._version is None:
            proc = subprocess.run(self.version_argv, capture_output=True, text=True, timeout=60, check=True)
            lines = (proc.stdout or proc.stderr).strip().splitlines()
            if not lines:
                raise RuntimeError(f"{self.name}: version probe printed nothing")
            self._version = lines[0].strip()
        return {self.name: self._version}

    def cook(self, d: AssetDescriptor, ctx: CookContext, dest: Path) -> None:
        def expand(tok: str) -> str:
            tok = tok.replace("{src}", str(d.source)).replace("{dst}", str(dest)).replace("{platform}", ctx.platform)
            for m in re.findall(r"\{param:([A-Za-z0-9_]+)\}", tok):
                if m not in d.params:
                    raise KeyError(f"{d.rel}: argv needs param '{m}'")
                tok = tok.replace("{param:%s}" % m, str(d.params[m]))
            return tok
        proc = subprocess.run([expand(t) for t in self.argv], capture_output=True, text=True, timeout=self.timeout_s)
        if proc.returncode != 0:
            raise RuntimeError(f"{self.name} exited {proc.returncode}: {proc.stderr.strip()[-2000:]}")


def default_backends() -> Dict[str, CookBackend]:
    pt = PassthroughBackend()
    return {k: pt for k in KINDS}


@dataclass
class CookResult:
    asset_id: str
    ok: bool
    cache_hit: bool
    seconds: float
    key: Optional[str] = None
    output_hash: Optional[str] = None
    error: Optional[str] = None


def blob_rel(key: str) -> str:
    """<ab>/<cd>/<64-hex>.bin for a DDC key: cooked output is content-addressed by its key."""
    _, hex_ = _split_key(key)
    return f"{hex_[:2]}/{hex_[2:4]}/{hex_}.bin"


def output_path(root: Path, platform: str, key: str) -> Path:
    """<root>/<platform>/<ab>/<cd>/<hex>.bin, verified to stay inside <root>/<platform>."""
    base = (root / platform).resolve()
    dest = (base / blob_rel(key)).resolve()
    if not dest.is_relative_to(base):
        raise ValueError(f"asset output escapes output root: {key}")
    return dest


class CookWorker:
    def __init__(self, *, platform: str, output_root: Path, ddc: Optional[Ddc], guids: Mapping[str, str],
                 backends: Optional[Mapping[str, CookBackend]] = None, jobs: int = 8) -> None:
        if not _PLATFORM_ID.match(platform):
            raise ValueError(f"platform id must match {_PLATFORM_ID.pattern}: {platform!r}")
        self.platform = platform
        self.guids = dict(guids)
        self.output_root = output_root.resolve()
        self.ddc = ddc
        self.backends = dict(backends or default_backends())
        self.jobs = max(1, jobs)
        self._tool_versions = {k: canonical_json(dict(b.tool_versions())) for k, b in self.backends.items()}

    def run(self, graph: CookGraph) -> List[CookResult]:
        missing = [d.rel for d in graph.descriptors() if d.rel not in self.guids]
        if missing:
            raise ValueError("assets without a GUID: " + ", ".join(missing))
        levels = graph.levels()
        done: Dict[str, CookResult] = {}
        ordered: List[CookResult] = []
        with ThreadPoolExecutor(max_workers=self.jobs) as pool:
            for level in levels:
                futures = []
                for d in level:
                    failed = [dep for dep in d.deps if not done[dep].ok]
                    if failed:
                        done[d.rel] = CookResult(d.rel, False, False, 0.0,
                                                 error="blocked by failed dependencies: " + ", ".join(failed))
                        continue
                    dep_hashes = {dep: str(done[dep].output_hash) for dep in d.deps}
                    dep_keys = {dep: str(done[dep].key) for dep in d.deps}
                    futures.append((d, pool.submit(self._cook_one, d, dep_hashes, dep_keys)))
                for d, fut in futures:
                    done[d.rel] = fut.result()
                ordered.extend(done[d.rel] for d in level)
        return ordered

    def key_for(self, d: AssetDescriptor, source_hash: str, dep_hashes: Mapping[str, str]) -> str:
        backend = self.backends[d.kind]
        if not backend.cache_identity:
            raise ValueError(f"backend for {d.kind} has no cache identity")
        # Dependencies enter by GUID (sorted), so renaming a dependency's source never changes a key.
        deps = sorted([self.guids[dep], dep_hashes[dep]] for dep in d.deps)
        return ddc_key([HASH_NAMESPACE, COOKER_IDENTITY, self.platform, d.kind, backend.cache_identity,
                        self._tool_versions[d.kind], canonical_json(dict(d.params)), source_hash,
                        canonical_json(deps)])

    def _cook_one(self, d: AssetDescriptor, dep_hashes: Mapping[str, str],
                  dep_keys: Mapping[str, str]) -> CookResult:
        """Never raises: failures are reported in the result so the pool keeps draining."""
        start = time.perf_counter()
        key: Optional[str] = None
        tmp: Optional[Path] = None
        try:
            source_hash = content_hash(d.source)
            key = self.key_for(d, source_hash, dep_hashes)
            dest = output_path(self.output_root, self.platform, key)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if self.ddc is not None:
                hit = self.ddc.get(key, dest)
                if hit is not None:
                    return CookResult(d.rel, True, True, time.perf_counter() - start, key, hit)
            tmp = dest.with_name(f"{dest.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
            with tempfile.TemporaryDirectory(prefix="asset-cook-") as snap_dir:
                snap_root = Path(snap_dir)
                src_snap = snap_root / ("source" + d.source.suffix)
                shutil.copyfile(d.source, src_snap)
                if content_hash(src_snap) != source_hash:
                    raise OSError(f"source changed while snapshotting: {d.rel}")
                dep_snaps: Dict[str, Path] = {}
                for i, dep in enumerate(d.deps):
                    artifact = output_path(self.output_root, self.platform, dep_keys[dep])
                    snap = snap_root / "deps" / str(i) / artifact.name
                    snap.parent.mkdir(parents=True)
                    shutil.copyfile(artifact, snap)
                    if content_hash(snap) != dep_hashes[dep]:
                        raise OSError(f"dependency artifact changed while snapshotting: {dep}")
                    dep_snaps[dep] = snap
                ctx = CookContext(self.platform, MappingProxyType(dep_snaps), MappingProxyType(dict(dep_hashes)))
                self.backends[d.kind].cook(replace(d, source=src_snap), ctx, tmp)
            if tmp.is_symlink() or not tmp.is_file():
                raise OSError("backend did not produce a regular output file")
            out_hash = content_hash(tmp)
            if self.ddc is not None:
                self.ddc.put(key, tmp, out_hash)
            os.replace(tmp, dest)
            return CookResult(d.rel, True, False, time.perf_counter() - start, key, out_hash)
        except Exception as ex:  # report, never crash the pool
            log.error("cook failed: %s: %s: %s", d.rel, type(ex).__name__, ex)
            return CookResult(d.rel, False, False, time.perf_counter() - start, key,
                              error=f"{type(ex).__name__}: {ex}")
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)


def discover(input_root: Path) -> CookGraph:
    """Every regular file under input_root, kind by extension; symlinks rejected."""
    root = input_root.resolve(strict=True)
    graph = CookGraph()
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"symlinked content is not allowed: {path}")
        if path.is_file():
            rel = path.relative_to(root).as_posix()
            graph.add(AssetDescriptor(path, rel, EXT_TO_KIND.get(path.suffix.lower(), "raw")))
    return graph


def load_manifest(input_root: Path, manifest: Path) -> CookGraph:
    root = input_root.resolve(strict=True)
    doc = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or doc.get("version") != 1 or not isinstance(doc.get("assets"), list):
        raise ValueError("manifest must be an object with \"version\": 1 and an \"assets\" list")
    graph = CookGraph()
    for entry in doc["assets"]:
        rel = str(entry["source"])
        d = AssetDescriptor(root / rel, rel, str(entry.get("kind", "raw")),
                            dict(entry.get("params", {})), tuple(str(x) for x in entry.get("deps", [])))
        src = d.source.resolve(strict=True)
        if d.source.is_symlink() or not src.is_relative_to(root):
            raise ValueError(f"manifest source escapes input root or is a symlink: {rel}")
        graph.add(d)
    return graph


def publish_manifest(output_root: Path, platform: str, graph: CookGraph, guids: Mapping[str, str],
                     results: Sequence[CookResult]) -> Dict[str, object]:
    """After a cook with no failures: write <platform>/manifest.json (GUID -> key, output hash, type, dep GUIDs,
    blob, source), <platform>/reload.json (assets whose output changed since the previous manifest, the
    hot-reload input {asset_guid, old_hash, new_hash, type, payload}) and delete blobs no manifest entry names.
    Both files are pure functions of the cook (no timestamps), so two cooks of one tree are byte-identical."""
    if any(not r.ok for r in results):
        raise ValueError("manifest is published only after a cook without failures")
    base = (output_root / platform).resolve()
    by_id = {r.asset_id: r for r in results}
    assets: Dict[str, Dict[str, object]] = {}
    for d in graph.descriptors():
        r = by_id[d.rel]
        assets[guids[d.rel]] = {"key": r.key, "output_hash": r.output_hash, "type": d.kind,
                                "deps": sorted(guids[dep] for dep in d.deps), "blob": blob_rel(str(r.key)),
                                "source": d.rel}
    manifest_path = base / "manifest.json"
    try:
        old = json.loads(manifest_path.read_text(encoding="utf-8")).get("assets", {})
    except (OSError, ValueError, AttributeError):
        old = {}
    changes = []
    for guid in sorted(set(old) | set(assets)):
        before, after = old.get(guid) or {}, assets.get(guid)
        old_hash, new_hash = before.get("output_hash"), (after or {}).get("output_hash")
        if old_hash != new_hash:
            changes.append({"asset_guid": guid, "old_hash": old_hash, "new_hash": new_hash,
                            "type": (after or before).get("type"), "payload": after["blob"] if after else None})
    doc = {"version": 1, "cooker": COOKER_IDENTITY, "platform": platform, "hash_namespace": HASH_NAMESPACE,
           "assets": assets}
    _atomic_write_text(manifest_path, json.dumps(doc, indent=2, sort_keys=True) + "\n")
    _atomic_write_text(base / "reload.json", json.dumps({"version": 1, "changes": changes}, indent=2,
                                                        sort_keys=True) + "\n")
    live = {base / str(a["blob"]) for a in assets.values()}
    for blob in sorted(base.glob("[0-9a-f][0-9a-f]/[0-9a-f][0-9a-f]/*.bin")):
        if blob not in live:
            blob.unlink()
    return doc


def write_report(path: Path, platform: str, results: Sequence[CookResult]) -> None:
    report = {
        "cooker": COOKER_IDENTITY, "platform": platform, "hash_namespace": HASH_NAMESPACE,
        "hash_warning": HASH_WARNING,
        "summary": {"assets": len(results), "cache_hits": sum(r.cache_hit for r in results),
                    "failures": sum(not r.ok for r in results)},
        "assets": [{"id": r.asset_id, "ok": r.ok, "cache_hit": r.cache_hit, "key": r.key,
                    "output_hash": r.output_hash, "error": r.error} for r in results],
        "timings_s": {r.asset_id: round(r.seconds, 4) for r in results},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def warn_if_fallback() -> None:
    if HASH_WARNING is not None:
        bar = "!" * 78
        print(f"{bar}\nWARNING: {HASH_WARNING}\n{bar}", file=sys.stderr)


# --------------------------------------------------------------------------------------------- self-test


class _ParamStampBackend:
    """Fixture backend: output = canonical params + every dependency's bytes + source bytes."""
    cache_identity = "selftest/param-stamp/v1"

    def __init__(self, version: str = "1.0", fail_on: str = "") -> None:
        self.version, self.fail_on = version, fail_on

    def tool_versions(self) -> Mapping[str, str]:
        return {"stamp": self.version}

    def cook(self, d: AssetDescriptor, ctx: CookContext, dest: Path) -> None:
        if self.fail_on and d.rel == self.fail_on:
            raise RuntimeError("fixture failure")
        with dest.open("wb") as out:
            out.write(canonical_json(dict(d.params)).encode() + b"\n")
            for dep in d.deps:
                out.write(ctx.dependency_artifacts[dep].read_bytes())
            out.write(d.source.read_bytes())


def selftest() -> int:
    failures: List[str] = []

    def check(name: str, cond: bool) -> None:
        print(f"  [{'PASS' if cond else 'FAIL'}] {name}")
        if not cond:
            failures.append(name)

    print(f"asset_cooker self-test (hash namespace: {HASH_NAMESPACE})")
    with tempfile.TemporaryDirectory(prefix="asset-cooker-selftest-") as td:
        base = Path(td)
        raw, out, ddc_root = base / "raw", base / "cooked", base / "ddc"
        (raw / "textures").mkdir(parents=True)
        (raw / "textures" / "rock.png").write_bytes(b"\x89PNG fixture rock")
        (raw / "rock.material").write_bytes(b'{"albedo": "textures/rock.png"}')
        (raw / "notes.txt").write_bytes(b"raw passthrough")

        def graph(tex_params: Optional[Dict[str, object]] = None) -> CookGraph:
            g = CookGraph()
            g.add(AssetDescriptor(raw / "textures" / "rock.png", "textures/rock.png", "texture",
                                  tex_params or {"format": "bc7", "color_space": "srgb"}))
            g.add(AssetDescriptor(raw / "rock.material", "rock.material", "material", {}, ("textures/rock.png",)))
            g.add(AssetDescriptor(raw / "notes.txt", "notes.txt", "raw"))
            return g

        registry_path = base / "asset_guids.json"

        def cook(g: CookGraph, version: str = "1.0", jobs: int = 4, fail_on: str = "") -> Dict[str, CookResult]:
            be = _ParamStampBackend(version, fail_on)
            reg = GuidRegistry(registry_path)
            guids = reg.assign(g)
            reg.save()
            w = CookWorker(platform="linux", output_root=out, ddc=Ddc(ddc_root), guids=guids,
                           backends={k: be for k in KINDS}, jobs=jobs)
            results = w.run(g)
            if all(r.ok for r in results):
                publish_manifest(out, "linux", g, guids, results)
            return {r.asset_id: r for r in results}

        def manifest() -> Dict[str, object]:
            return json.loads((out / "linux" / "manifest.json").read_text(encoding="utf-8"))

        first = cook(graph())
        check("cold cook: all ok, no hits", all(r.ok and not r.cache_hit for r in first.values()))
        check("keys carry the hash namespace", all(str(r.key).startswith(HASH_NAMESPACE + ":") for r in first.values()))
        mat = output_path(out, "linux", str(first["rock.material"].key))
        check("dependent consumed dependency artifact", b"PNG fixture rock" in mat.read_bytes())
        hex_ = str(first["notes.txt"].key).split(":", 1)[1]
        check("cooked layout is <platform>/<ab>/<cd>/<64-hex key>.bin",
              (out / "linux" / hex_[:2] / hex_[2:4] / f"{hex_}.bin").is_file())
        guids = GuidRegistry(registry_path).guids
        m1 = manifest()
        check("GUIDs persisted: 32-hex, random, one per source", sorted(guids) == sorted(first)
              and all(_GUID.match(g) for g in guids.values()) and len(set(guids.values())) == 3)
        tex_guid, mat_guid = guids["textures/rock.png"], guids["rock.material"]
        check("manifest maps GUID -> key, type, dep GUIDs, blob",
              m1["assets"][mat_guid]["deps"] == [tex_guid] and m1["assets"][mat_guid]["type"] == "material"
              and m1["assets"][tex_guid]["key"] == first["textures/rock.png"].key
              and m1["assets"][tex_guid]["blob"] == blob_rel(str(first["textures/rock.png"].key)))
        reload1 = json.loads((out / "linux" / "reload.json").read_text(encoding="utf-8"))
        check("first cook: every asset is a reload change from nothing",
              {c["asset_guid"] for c in reload1["changes"]} == set(guids.values())
              and all(c["old_hash"] is None for c in reload1["changes"]))

        m1_bytes = (out / "linux" / "manifest.json").read_bytes()
        second = cook(graph(), jobs=1)
        check("warm cook: all cache hits", all(r.ok and r.cache_hit for r in second.values()))
        check("warm output hashes identical (jobs=1 vs jobs=4)",
              all(second[k].output_hash == first[k].output_hash for k in first))
        check("double cook: manifest byte-identical, GUIDs unchanged, empty reload list",
              (out / "linux" / "manifest.json").read_bytes() == m1_bytes
              and GuidRegistry(registry_path).guids == guids
              and json.loads((out / "linux" / "reload.json").read_text(encoding="utf-8"))["changes"] == [])

        changed = cook(graph({"format": "bc7", "color_space": "linear"}))
        check("param change invalidates the asset", not changed["textures/rock.png"].cache_hit)
        check("changed dependency output propagates to dependents", not changed["rock.material"].cache_hit)
        check("unrelated asset still hits", changed["notes.txt"].cache_hit)
        reload2 = json.loads((out / "linux" / "reload.json").read_text(encoding="utf-8"))["changes"]
        check("reload list names exactly the changed assets with old and new hashes",
              {c["asset_guid"] for c in reload2} == {tex_guid, mat_guid}
              and all(c["old_hash"] == m1["assets"][c["asset_guid"]]["output_hash"] and c["new_hash"] != c["old_hash"]
                      for c in reload2))
        check("stale blobs pruned after publish",
              not output_path(out, "linux", str(first["textures/rock.png"].key)).exists()
              and output_path(out, "linux", str(changed["textures/rock.png"].key)).is_file())
        check("GUIDs survive a param change", GuidRegistry(registry_path).guids == guids)

        bumped = cook(graph(), version="1.1")
        check("tool version change invalidates every key", not any(r.cache_hit for r in bumped.values()))

        (raw / "notes.txt").write_bytes(b"raw passthrough v2")
        src_change = cook(graph(), version="1.1")
        check("source edit invalidates only that asset",
              not src_change["notes.txt"].cache_hit and src_change["rock.material"].cache_hit)

        key = src_change["notes.txt"].key
        Ddc(ddc_root).path_for(str(key)).write_bytes(b"bit rot")
        healed = cook(graph(), version="1.1")
        check("corrupt DDC entry discarded and re-cooked",
              healed["notes.txt"].ok and not healed["notes.txt"].cache_hit
              and healed["notes.txt"].output_hash == src_change["notes.txt"].output_hash)

        before_fail = (out / "linux" / "manifest.json").read_bytes()
        broken = cook(graph({"format": "bc5"}), version="1.2", fail_on="textures/rock.png")
        check("failed dependency blocks dependents",
              not broken["textures/rock.png"].ok and not broken["rock.material"].ok
              and "blocked by failed dependencies" in str(broken["rock.material"].error))
        check("a failed cook leaves the last good manifest in place",
              (out / "linux" / "manifest.json").read_bytes() == before_fail)

        # Identity is not the path: moving a source keeps its GUID, and dependents' keys do not change.
        reg = GuidRegistry(registry_path)
        reg.rename("textures/rock.png", "textures/stone.png")
        reg.save()
        (raw / "textures" / "rock.png").rename(raw / "textures" / "stone.png")
        moved = CookGraph()
        moved.add(AssetDescriptor(raw / "textures" / "stone.png", "textures/stone.png", "texture",
                                  {"format": "bc7", "color_space": "srgb"}))
        moved.add(AssetDescriptor(raw / "rock.material", "rock.material", "material", {}, ("textures/stone.png",)))
        moved.add(AssetDescriptor(raw / "notes.txt", "notes.txt", "raw"))
        after_move = cook(moved, version="1.1")
        check("renamed source keeps its GUID and every key (cache hits)",
              GuidRegistry(registry_path).guids["textures/stone.png"] == tex_guid
              and all(r.cache_hit for r in after_move.values()))
        frozen = GuidRegistry(registry_path, frozen=True)
        try:
            frozen.guid_for("textures/new.png")
            check("--frozen-guids rejects a source without a committed GUID", False)
        except ValueError:
            check("--frozen-guids rejects a source without a committed GUID", True)
        try:
            publish_manifest(out, "linux", graph(), guids, list(broken.values()))
            check("publish refuses a cook with failures", False)
        except ValueError:
            check("publish refuses a cook with failures", True)

        cyc = CookGraph()
        cyc.add(AssetDescriptor(raw / "notes.txt", "a", "raw", {}, ("b",)))
        cyc.add(AssetDescriptor(raw / "notes.txt", "b", "raw", {}, ("a",)))
        try:
            cyc.levels()
            check("cycle detected and named", False)
        except ValueError as ex:
            check("cycle detected and named", "a -> b -> a" in str(ex))

        missing = CookGraph()
        missing.add(AssetDescriptor(raw / "notes.txt", "a", "raw", {}, ("ghost",)))
        try:
            missing.levels()
            check("missing dependency rejected", False)
        except ValueError as ex:
            check("missing dependency rejected", "ghost" in str(ex))

        for bad in ("../escape.txt", "/abs.txt", "a//b", ""):
            try:
                AssetDescriptor(raw / "notes.txt", bad, "raw")
                check(f"path {bad!r} rejected", False)
            except ValueError:
                check(f"path {bad!r} rejected", True)
        try:
            AssetDescriptor(raw / "notes.txt", "n", "raw", {"x": float("nan")})
            check("NaN cook param rejected", False)
        except ValueError:
            check("NaN cook param rejected", True)

        k1 = ddc_key(["ab", "c"])
        check("length-prefixed key fields do not alias", k1 != ddc_key(["a", "bc"]))

        foreign = base / "foreign-ddc"
        foreign.mkdir()
        (foreign / "NAMESPACE").write_text("some-other-hash\n", encoding="ascii")
        try:
            Ddc(foreign)
            check("DDC root refuses a foreign namespace", False)
        except ValueError:
            check("DDC root refuses a foreign namespace", True)

        tool = ExternalToolBackend(
            "pycopy", [sys.executable, "-c",
                       "import sys,shutil; shutil.copyfile(sys.argv[1], sys.argv[2])", "{src}", "{dst}"],
            [sys.executable, "--version"])
        ext_graph = moved
        ext = CookWorker(platform="linux", output_root=base / "ext", ddc=None,
                         guids=GuidRegistry(registry_path).assign(ext_graph), backends={k: tool for k in KINDS})
        ext_res = ext.run(ext_graph)
        check("external tool backend cooks and probes its version",
              all(r.ok for r in ext_res) and tool.tool_versions()["pycopy"].startswith("Python"))

        report = base / "report.json"
        write_report(report, "linux", list(healed.values()))
        doc = json.loads(report.read_text(encoding="utf-8"))
        check("report records namespace and fallback warning",
              doc["hash_namespace"] == HASH_NAMESPACE and (doc["hash_warning"] is None) == (_blake3 is not None))

    print(f"self-test: {'FAILED ' + str(len(failures)) if failures else 'all checks passed'}")
    return 1 if failures else 0


# --------------------------------------------------------------------------------------------- CLI


def parse_args(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Incremental asset cooker with a content-addressed DDC")
    p.add_argument("--selftest", action="store_true", help="run fixture checks in a temp dir and exit")
    p.add_argument("--platform", help="cook target id, e.g. linux, win64, macos, android, ios")
    p.add_argument("--input", type=Path, help="content source root (e.g. assets/raw)")
    p.add_argument("--output", type=Path, help="cooked output root; the platform id is appended once")
    p.add_argument("--ddc", type=Path, help="derived-data cache root (omit to disable incremental cooking)")
    p.add_argument("--manifest", type=Path, help="cook manifest JSON; default: discover by extension")
    p.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    p.add_argument("--require-blake3", action="store_true", help="exit 2 when blake3 is not importable")
    p.add_argument("--guids", type=Path, help="GUID registry (default: <input>/../asset_guids.json; commit it)")
    p.add_argument("--frozen-guids", action="store_true", help="fail on a source without a GUID (CI)")
    p.add_argument("--rename-guid", nargs=2, metavar=("OLD_REL", "NEW_REL"),
                   help="move a source's GUID to its new path in the registry and exit")
    p.add_argument("--verbose", action="store_true")
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(name)s: %(message)s")
    warn_if_fallback()
    if args.require_blake3 and _blake3 is None:
        log.error("--require-blake3 given but blake3 is not importable")
        return 2
    if args.selftest:
        return selftest()
    if args.input is None or not args.input.is_dir():
        log.error("input root does not exist: %s", args.input)
        return 2
    try:
        registry = GuidRegistry(args.guids or args.input.resolve().parent / "asset_guids.json",
                                frozen=args.frozen_guids)
        if args.rename_guid:
            guid = registry.rename(*args.rename_guid)
            registry.save()
            log.info("GUID %s now names %s", guid, args.rename_guid[1])
            return 0
        if not (args.platform and args.output):
            log.error("--platform and --output are required (or pass --selftest / --rename-guid)")
            return 2
        graph = load_manifest(args.input, args.manifest) if args.manifest else discover(args.input)
        guids = registry.assign(graph)
        registry.save()
        worker = CookWorker(platform=args.platform, output_root=args.output, guids=guids,
                            ddc=Ddc(args.ddc) if args.ddc else None, jobs=args.jobs)
        wall = time.perf_counter()
        results = worker.run(graph)
        wall = time.perf_counter() - wall
        fails = [r for r in results if not r.ok]
        if not fails:
            publish_manifest(args.output.resolve(), args.platform, graph, guids, results)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as ex:
        log.error("cook setup failed: %s: %s", type(ex).__name__, ex)
        return 2
    write_report(args.output.resolve() / args.platform / "cook_report.json", args.platform, results)
    log.info("cooked %d assets (%d cache hits, %d failures) in %.2fs", len(results),
             sum(r.cache_hit for r in results), len(fails), wall)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
