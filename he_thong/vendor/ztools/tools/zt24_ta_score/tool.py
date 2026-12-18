"""ZT-24 ta_score: the technical score of the owner's scoring document (v3) for one ticker, 1 month and 3 months: component scores,
totals, five levels, support / resistance zones with their sources, reward / risk and the two technical targets, breakout votes, S4.

`python3 -m ztools ta_score --in in.json --out out.json [--workdir RUN]`; writes <workdir>/ta_score.json (schema ta_score.result@1) and
puts a summary in meta.result (ta_score.output@1). Data only: no client text, no chart, no CSV (owner relay 10/11: the 2-page report is
built by another team). No clock (the evaluation date is input or the bundle's), no network, no model. README.md beside it.
"""
from __future__ import annotations

import pathlib

from ...core import ArtifactRef, ToolResult, canonical_bytes, input_hash, sha256_hex
from .analysis import compute
from .common import Failed, Refused
from .data import load
from .ruleset import DEFAULT_PATH, load as load_ruleset

TOOL_NAME, TOOL_VERSION = "ta_score", "1.1.0"
OUTPUT_NAME, OUTPUT_FILE, OUTPUT_SCHEMA = "ta_score", "ta_score.json", "ta_score.result@1"


def _summary(doc: dict) -> dict:
    """meta.result, the ta_score.output@1 document: what a caller reads without opening the file."""
    return {"ticker": doc["ticker"], "as_of": doc["as_of"], "s4": doc["s4"], "s4_basis": doc["s4_basis"], "result_file": OUTPUT_FILE,
            "horizons": {h: {k: doc["horizons"][h][k] for k in ("total", "total_max8", "level_prelim", "level", "label_key")} for h in ("1m", "3m")},
            "rr": {k: doc["rr"][k] for k in ("target_1m", "target_1m_reason", "target_3m", "target_3m_reason", "stop", "entry")}}


def _invalid(inp) -> list[tuple[str, str]]:
    """Schema violations of the input (the CLI checks them too; a direct run() call gets the same refusal)."""
    import json
    import jsonschema
    schema = json.loads((pathlib.Path(__file__).resolve().parent / "schemas" / "ta_score.input@1.json").read_text(encoding="utf-8"))
    return [("/".join(str(p) for p in e.absolute_path) or "(input)", e.message) for e in jsonschema.Draft202012Validator(schema).iter_errors(inp)]


def build(inp: dict):
    """→ (result document, warnings [(code, detail)], reads [{"name", "sha256"}]). Raises Refused / Failed."""
    rules, raw, sha = load_ruleset(inp.get("ruleset"))
    loaded = load(inp["bundle_dir"], inp["ticker"], inp.get("reference_date"), inp.get("as_of"), inp.get("extra_history"), rules)
    ref = {"id": rules["ruleset_id"], "version": rules["version"], "sha256": sha}
    doc = compute(loaded, rules, ref)
    reads = loaded.reads + [{"name": "ruleset", "sha256": sha}]
    return doc, loaded.warnings, reads


def run(inp, ctx) -> ToolResult:
    problems = _invalid(inp)
    if problems:
        return ToolResult.refused("INVALID_INPUT", problems[:20])
    try:
        doc, warnings, reads = build(inp)
        data = canonical_bytes(doc) + b"\n"
        try:
            ref = ctx.write_output(OUTPUT_NAME, OUTPUT_FILE, data, OUTPUT_SCHEMA)
        except OSError as e:
            raise Failed("OUTPUT_UNWRITABLE", False, f"{type(e).__name__} writing {OUTPUT_FILE}")
    except Refused as e:
        return ToolResult.refused(e.code, e.missing)
    except Failed as e:
        return ToolResult.failed(e.code, e.retryable, e.detail)
    arts = [ArtifactRef(name=r["name"], path=None, sha256=r["sha256"]) for r in reads]
    return ToolResult(outputs=[ref], warnings=[f"{c}: {d}" for c, d in warnings],
                      meta={"result": _summary(doc), "read_artifacts": reads, "input_hash_with_reads": input_hash(inp, arts)})
