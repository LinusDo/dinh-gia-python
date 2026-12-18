"""The research store: ZT-62 reads <stores>/research/<ticker>/<doc_id>.md; publish files a passed document there and in portal/."""
import datetime as dt
import json
import os
import re
import shutil
import tempfile

from lib import config, du_kien, job, sync, ztools
from lib.gate import split_doc
from lib.roles import ROLES, STORE_ROLES, spec

OPS = ["search", "get", "latest", "timeline", "sector_brief", "chunks"]
FIELDS = ["query", "ticker", "sector_key", "sector_group", "since", "until", "from", "to", "doc_id", "part", "limit"]
OWNER = {"id": "rt", "roles": ["head"]}
APPROVED_ONLY = {"id": "rt", "roles": ["internal"]}


def viewer():
    """Who reads through research_store: store_viewer in references/runtime.json, never the caller."""
    return config.STORE_VIEWER or APPROVED_ONLY


def read(op, who, **fields):
    """One ZT-62 call; (ToolResult, report or None)."""
    os.makedirs(config.RESEARCH, exist_ok=True)
    work = tempfile.mkdtemp(prefix="zt62-")
    try:
        inp = {"store": config.RESEARCH, "op": op, "viewer": who, **{k: v for k, v in fields.items() if v not in (None, "")}}
        result, files = ztools.run("research_store", inp, work)
        report = None
        if result.get("status") == "ok" and "research_store.json" in files:
            with open(files["research_store.json"]) as f:
                report = json.load(f)
        return result, report
    finally:
        shutil.rmtree(work, ignore_errors=True)


def file_doc(snap, role, markdown, replace=False):
    """Files a passed role document where ZT-62 reads it; (block, error). Same-day reruns supersede, as ZT-92 does.
    replace: a rewording of the same facts (same doc_id) replaces the stored text; the old one stays in the job audit."""
    if role not in STORE_ROLES:
        return {"state": "not_filed", "why": "bài vận hành của lần chạy, không phải tài liệu research"}, None
    front, agent = split_doc(markdown)[0], spec(role)["agent"]
    doc_id = front.get("doc_id", "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", doc_id) or front.get("agent") != agent:
        return None, f"front matter: doc_id {doc_id!r} hoặc agent {front.get('agent')!r} không hợp lệ"
    rel = f"{snap['ticker']}/{doc_id}.md"
    target = os.path.join(config.RESEARCH, rel)
    if os.path.exists(target):
        # ZT-71's doc_id hashes the facts, not the wording: a rewording of the same facts keeps the stored document.
        with open(target) as f:
            old = f.read()
        front_cu = split_doc(old)[0]
        kept = front_cu.get("content_sha256")
        same = kept and kept == front.get("content_sha256")
        nang_phien_ban = not du_kien.phien_ban_cu(front) and du_kien.phien_ban_cu(front_cu)
        if not nang_phien_ban and (same or not replace):
            return {"state": "already_filed" if same else "kept", "file": rel,
                    "why": None if same else "cùng dữ kiện (cùng doc_id), kho giữ bản đã lưu"}, None
        sync.audit(snap["snapshot_id"], f"replaced/{doc_id}.md", old)
        if (earlier := split_doc(old)[0].get("supersedes")) and "\nsupersedes:" not in markdown[:markdown.find("\n---", 3)]:
            end = markdown.find("\n---", 3)
            markdown = f"{markdown[:end]}\nsupersedes: {earlier}{markdown[end:]}"
        with open(target + ".tmp", "w") as f:
            f.write(markdown)
        os.replace(target + ".tmp", target)
        return {"state": "replaced", "file": rel, "why": "viết lại theo che_do, bản cũ ở replaced/ của job"}, None
    _, latest = read("latest", OWNER, ticker=snap["ticker"], agent=agent)
    same_day = [r["doc_id"] for r in (latest or {}).get("results") or []
                if r.get("data_as_of") == snap["data_as_of"] and r.get("doc_id") not in (None, doc_id)]
    supersedes = same_day[0] if len(same_day) == 1 else None
    if supersedes:
        end = markdown.find("\n---", 3)
        markdown = f"{markdown[:end]}\nsupersedes: {supersedes}{markdown[end:]}"
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target + ".tmp", "w") as f:
        f.write(markdown)
    os.replace(target + ".tmp", target)
    result, _ = read("get", OWNER, doc_id=doc_id, part="summary")
    if result.get("status") != "ok":
        os.remove(target)
        return None, f"ZT-62 không đọc được bài vừa ghi: {ztools.refusal_text(result)}"
    return {"state": "filed", "file": rel, "supersedes": supersedes, "ties": same_day if len(same_day) > 1 else None}, None


def upstream(snap, role):
    """role_pack's upstream from the store (flow.json): the store folder, and the role's last approved document."""
    entry = ROLES[role]
    up = {"research_store": config.RESEARCH} if entry.get("research_store") else {}
    if entry.get("last_approved"):
        before = (dt.date.fromisoformat(snap["data_as_of"]) - dt.timedelta(days=1)).isoformat()
        _, found = read("search", APPROVED_ONLY, ticker=snap["ticker"], agent=entry["ztools_role"], until=before)
        rows = (found or {}).get("results") or []
        last = max((r.get("data_as_of") or "" for r in rows), default=None)
        newest = [r for r in rows if r.get("data_as_of") == last]
        if len(newest) == 1:
            up["last_approved"] = os.path.join(config.RESEARCH, snap["ticker"], newest[0]["doc_id"] + ".md")
    return up


def publish(snap, role, markdown, replace=False):
    """A document that passed tier A: into the research store (roles with store in flow.json) and portal/<doc_id>.md; (block, error)."""
    filed, error = file_doc(snap, role, markdown, replace)
    if error:
        return None, error
    if filed.get("state") in ("kept", "already_filed", "filed", "replaced"):
        with open(os.path.join(config.RESEARCH, filed["file"])) as f:
            markdown = f.read()  # same doc_id, same text in store, drafts and portal
    # One id everywhere: ZT-71's facts hash from the front matter, the one the store files under.
    doc_id = split_doc(markdown)[0]["doc_id"]
    sid = snap["snapshot_id"]
    draft = job.path("drafts", sid, role + ".md")
    for target in (draft, job.path("portal", doc_id + ".md")):
        with open(target, "w") as f:
            f.write(markdown)
    sync.audit(sid, f"drafts/{role}.md", markdown)
    sync.audit(sid, f"portal/{doc_id}.md", markdown)
    job.update_state(sid, role, doc_id=doc_id, store=filed, rendered=draft, passed=True, failed=False,
                     pushed_at=dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
    # No portal API yet (contract pending): portal/ is the hand-off folder.
    return {"doc_id": doc_id, "store": filed, "portal": f"portal/{doc_id}.md",
            "review": {"state": "ai_draft", "label": "AI soạn · chưa duyệt"}}, None
