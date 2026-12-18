"""The roles of a job, from references/flow.json: their ztools names, sections and what each reads from the others.

Role ids are whatever the designer names them in flow.json; no code here knows any of them.
"""
import json
import os

from lib import config
from lib.job import find_file

with open(os.path.join(config.REFERENCES, "flow.json"), encoding="utf-8") as _f:
    FLOW = json.load(_f)

ROLES = FLOW["roles"]
RUN_NOTE = FLOW["run_note"]["id"]
STORE_ROLES = [r for r, spec in ROLES.items() if spec.get("store")]
# Vai do agent viết qua role_pack/role_render; vai `built_by_code` (bài Z2) do script dựng, không có gói ZT-71.
AGENT_ROLES = [r for r in STORE_ROLES if not ROLES[r].get("built_by_code")]
CODE_ROLES = [r for r in STORE_ROLES if ROLES[r].get("built_by_code")]


def spec(role):
    """What tier A and the store need of a role or of the run note: agent (ztools name), sections, checks."""
    if role == RUN_NOTE:
        note = FLOW["run_note"]
        return {"agent": note["ztools_role"], "sections": note["sections"], "tool_checks_numbers": False}
    entry = ROLES[role]
    return {"agent": entry["ztools_role"], "sections": entry["sections"],
            "tool_checks_numbers": bool(entry.get("tool_checks_numbers"))}


def role_of_agent(agent):
    """The role id of a ztools role name (front matter `agent`), or None."""
    if agent == FLOW["run_note"]["ztools_role"]:
        return RUN_NOTE
    return next((r for r, entry in ROLES.items() if entry["ztools_role"] == agent), None)


def resolve(source, state, need_pass=True):
    """One flow.json source: a file of a role's pack, a role's document, or several documents; (value, [missing roles])."""
    def document(r):
        entry = state.get(r) or {}
        return entry.get("rendered") if entry.get("passed") else None
    if "documents" in source:
        files = [document(r) for r in source["documents"]]
        lacking = [r for r, f in zip(source["documents"], files) if not f]
        if source.get("allow_missing"):
            # B10: bài thiếu không làm hỏng gói (không còn `upstream/files/1: None`); công cụ ghi THIẾU ĐẦU VÀO cho vai đó.
            return [f for f in files if f], lacking
        return files, lacking
    entry = state.get(source["from"]) or {}
    if need_pass and not entry.get("passed"):
        return None, [source["from"]]
    value = document(source["from"]) if source.get("document") else find_file(entry.get("pack_dir"), source["pack_file"])
    return value, [] if value else [source["from"]]


def upstream_of(role, state):
    """The earlier roles' files a role's pack reads; (upstream, missing roles joined, or None). Only passed documents count.
    Nguồn `post_pack` (bài Z2 của bản tổng hợp) không vào đầu vào ZT-71: role_pack gắn sau gói."""
    up, missing = {}, []
    for field, source in (ROLES[role].get("upstream") or {}).items():
        if source.get("post_pack"):
            continue
        value, lacking = resolve(source, state)
        if value:
            up[field] = value
        elif not source.get("optional"):
            missing += [r for r in lacking if r not in missing]
    return (None, ", ".join(missing)) if missing else (up, None)


def runtime_sector_key(snap):
    """The sector key the ztools runtime knows (sector_keys.csv runtime_du_kien), None for the general frame.
    Older snapshots carry only sector_key (or forecast_sector_key)."""
    for field in ("runtime_sector_key", "forecast_sector_key"):
        if field in snap:
            return snap[field]
    return snap.get("sector_key")
