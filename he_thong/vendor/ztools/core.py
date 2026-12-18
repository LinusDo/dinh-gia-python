"""Tool contract for the Python tools (tool-specs/CONVENTIONS.md §3-§4), byte for byte the same as native/core (C++).

- canonical_bytes: the engine's hashing form (tools/modelkit/drivers_io.py:41)
      json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
- input_hash / output_hash: the provisional definitions of native/core/include/native/core/tool.hpp
- ToolResult: {"status", "outputs", "refusal", "error", "warnings", "meta", "claims": [], "usage": {}}; exit codes 0/10/20/30
- ToolResult@2 (CONVENTIONS §3, Appendix Z3 §Z3.5): the same plus `next` (valid next calls, on ok) at the top and `fix` (the call
  that fixes it) inside `refusal` and `error`, each a list of {"tool", "mcp_name", "args", "why"} (`tool` is the gateway_name,
  `mcp_name` the same tool's MCP / Claude API name; ztools/hints.py adds it). native/core (C++) still writes @1; the @1
  subset of an @2 document is the document without `next` and without the `fix` keys (tests/envelope_v1.py).
Checked against native/tests/vectors/core_vectors.json, the vectors the C++ core is tested with.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import os
import pathlib
from typing import Any

EXIT_OK, EXIT_REFUSED, EXIT_RETRYABLE, EXIT_FAILED = 0, 10, 20, 30


def canonical_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclasses.dataclass
class ArtifactRef:
    """An input artifact resolved by the caller: local file plus the sha256 the caller expects."""
    name: str
    path: pathlib.Path | None = None
    sha256: str = ""
    schema: str = ""


@dataclasses.dataclass
class OutputRef:
    name: str
    uri: str
    sha256: str
    schema: str


def input_hash(inp: Any, artifacts: list[ArtifactRef]) -> str:
    """sha256(canonical(input) ‖ for each artifact in name order: name ‖ raw 32-byte digest). Provisional."""
    h = hashlib.sha256(canonical_bytes(inp))
    for a in sorted(artifacts, key=lambda a: a.name.encode("utf-8")):
        h.update(a.name.encode("utf-8"))
        h.update(bytes.fromhex(a.sha256))
    return h.hexdigest()


def _staging_dirs(outputs: list[OutputRef]) -> list[str]:
    """The folders that hold the local files of `outputs` (the staging folder of the attempt), longest first."""
    import posixpath
    import urllib.parse
    dirs = set()
    for o in outputs:
        u = urllib.parse.urlparse(o.uri)
        if u.scheme == "file":
            dirs.add(posixpath.dirname(urllib.parse.unquote(u.path).rstrip("/")))
    return sorted((d for d in dirs if d not in ("", "/")), key=len, reverse=True)


def _without_staging_path(value, dirs: list[str]):
    """`value` with the staging folder replaced by `{STAGING}` in every string, so that a hint which points at a staged output
    hashes the same wherever the attempt's staging folder is."""
    if isinstance(value, str):
        for d in dirs:
            if value == d or value.startswith(d + "/"):
                return "{STAGING}" + value[len(d):]
        return value
    if isinstance(value, dict):
        return {k: _without_staging_path(v, dirs) for k, v in value.items()}
    if isinstance(value, list):
        return [_without_staging_path(v, dirs) for v in value]
    return value


def output_hash(outputs: list[OutputRef], hints: dict | None = None) -> str:
    """sha256(canonical([{"name", "sha256"}] in name order)). Provisional.

    ToolResult@2 puts the next-step hints inside the hash (Appendix Z3 §Z3.5): with `hints` = {"next": [...], "fix": [...]} and at
    least one hint, sha256(canonical({"outputs": that list, "next": ..., "fix": ...})). Without hints it is exactly the @1 value,
    so a result that suggests nothing keeps the hash the C++ core computes.

    PROVISIONAL (combine 2026-11-09): a hint argument that is the path of a staged output (`{output.<name>}` in next.yaml) names the
    attempt's staging folder, which differs on every run; inside the hash that folder reads `{STAGING}`, so the same input gives the
    same hash wherever it runs (10 runs, one hash). The hint the caller receives keeps the real path."""
    items = [{"name": o.name, "sha256": o.sha256} for o in sorted(outputs, key=lambda o: o.name.encode("utf-8"))]
    if hints and (hints.get("next") or hints.get("fix")):
        dirs = _staging_dirs(outputs)
        return sha256_hex(canonical_bytes({"outputs": items, "next": _without_staging_path(hints.get("next") or [], dirs),
                                           "fix": _without_staging_path(hints.get("fix") or [], dirs)}))
    return sha256_hex(canonical_bytes(items))


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclasses.dataclass
class ToolContext:
    run_id: str = "local"
    task_id: str = "local"
    attempt: int = 1
    fencing_token: int = 0
    workdir: pathlib.Path = dataclasses.field(default_factory=pathlib.Path.cwd)  # staging: the only place a tool writes
    inputs: list[ArtifactRef] = dataclasses.field(default_factory=list)

    def write_output(self, name: str, filename: str, data: bytes, schema: str) -> OutputRef:
        """Write one output file into the workdir (atomically) and return its reference."""
        path = pathlib.Path(self.workdir) / filename
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        return OutputRef(name, path.resolve().as_uri(), sha256_hex(data), schema)


@dataclasses.dataclass
class ToolResult:
    status: str = "ok"                                   # ok | refused | error
    outputs: list[OutputRef] = dataclasses.field(default_factory=list)
    refusal: dict | None = None                          # {"code", "missing": [{"field", "why"}], "fix"?: [hint]}
    error: dict | None = None                            # {"code", "retryable", "detail", "fix"?: [hint]}
    warnings: list[str] = dataclasses.field(default_factory=list)
    meta: dict = dataclasses.field(default_factory=dict)
    next: list[dict] = dataclasses.field(default_factory=list)   # @2, on ok: [{"tool": gateway_name, "mcp_name": ..., "args": {...}, "why": text}] (mcp_name: added by hints.resolve)

    @staticmethod
    def refused(code: str, missing: list[tuple[str, str]], fix: list[dict] | None = None) -> "ToolResult":
        refusal = {"code": code, "missing": [{"field": f, "why": w} for f, w in missing]}
        if fix:
            refusal["fix"] = list(fix)
        return ToolResult(status="refused", refusal=refusal)

    @staticmethod
    def failed(code: str, retryable: bool, detail: str, fix: list[dict] | None = None) -> "ToolResult":
        error = {"code": code, "retryable": retryable, "detail": detail}
        if fix:
            error["fix"] = list(fix)
        return ToolResult(status="error", error=error)

    def hints(self) -> dict:
        """The hints this result carries, as the output_hash takes them: {"next": [...], "fix": [...]}."""
        return {"next": list(self.next), "fix": list((self.refusal or self.error or {}).get("fix") or [])}

    def to_json(self) -> dict:
        """The @2 document: `next` always present, `fix` always present inside refusal and error ([] when there is none)."""
        refusal = None if self.refusal is None else {**self.refusal, "fix": list(self.refusal.get("fix") or [])}
        error = None if self.error is None else {**self.error, "fix": list(self.error.get("fix") or [])}
        return {"status": self.status,
                "outputs": [{"name": o.name, "uri": o.uri, "sha256": o.sha256, "schema": o.schema} for o in self.outputs],
                "refusal": refusal, "error": error, "next": list(self.next), "warnings": list(self.warnings),
                "meta": dict(self.meta), "claims": [], "usage": {}}

    def exit_code(self) -> int:
        if self.status == "ok":
            return EXIT_OK
        if self.status == "refused":
            return EXIT_REFUSED
        return EXIT_RETRYABLE if (self.error or {}).get("retryable") else EXIT_FAILED


@dataclasses.dataclass
class ToolSpec:
    """What a tool folder exports as SPEC (native/py/ztools/tools/<folder>/__init__.py)."""
    name: str
    version: str
    summary: str
    run: Any                                             # callable(input: dict, ctx: ToolContext) -> ToolResult
    folder: pathlib.Path | None = None                   # set by the registry: holds registry.yaml and schemas/
