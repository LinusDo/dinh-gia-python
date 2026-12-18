"""What every tool script does around its own work: stdin JSON in, S3 sync of /tmp/rt, audit record, envelope out."""
import datetime as dt
import json
import math
import os
import re
import shutil
import sys
import time

from lib import config, job, sync
from lib.envelope import digest, fail, refuse

SNAPSHOT = re.compile(r"([A-Za-z0-9]{3,5})-(\d{4})-?(\d{2})-?(\d{2})")


def snapshot_id_of(tool, args):
    """TICKER-YYYYMMDD of a call: from snapshot_id (FPT-2026-10-28 too) or, for bundle_build, ticker and data_as_of."""
    text = f"{args.get('ticker', '')}-{args.get('data_as_of', '')}" if tool == "bundle_build" else str(args.get("snapshot_id", ""))
    m = SNAPSHOT.fullmatch(text.strip())
    return f"{m.group(1).upper()}-{m.group(2)}{m.group(3)}{m.group(4)}" if m else None


def call(tool, fn, args, required=()):
    """Runs one tool function on /tmp/rt as it is, records the call; returns the envelope. No S3 sync."""
    started = time.time()
    if args.get("snapshot_id") and tool != "bundle_build":
        args = {**args, "snapshot_id": snapshot_id_of(tool, args) or args["snapshot_id"]}
    missing = [k for k in required if args.get(k) in (None, "")]
    try:
        body = refuse(", ".join(missing), "đối số bắt buộc") if missing else fn(args)
    except KeyError as error:
        body = fail("NOT_FOUND", str(error).strip("'\""))
    except Exception as error:  # noqa: BLE001
        body = fail("TOOL_ERROR", f"{type(error).__name__}: {error}")
    body["meta"].update({"tool": tool, "input_hash": digest(args)[:16], "ms": int((time.time() - started) * 1000)})
    at = dt.datetime.now(dt.timezone.utc)
    record = {"tool": tool, "role": args.get("role"), "input_hash": body["meta"]["input_hash"], "status": body["status"],
              "output_hash": body["meta"]["output_hash"], "ms": body["meta"]["ms"], "at": at.strftime('%Y-%m-%dT%H:%M:%S.%fZ')}
    sid = args.get("snapshot_id") or (body.get("data") or {}).get("snapshot_id")
    full = json.dumps({**record, "input": args, "output": body}, ensure_ascii=False, default=str)
    record["s3_error"] = sync.audit(sid, f"calls/{at.strftime('%Y%m%dT%H%M%S%f')}-{tool}-{record['input_hash'][:8]}.json", full)
    with open(job.path("trace", "calls.jsonl"), "a") as f:
        f.write(json.dumps({**record, "snapshot_id": sid}) + "\n")
    return body


def _print(body):
    default = lambda v: None if isinstance(v, float) and math.isnan(v) else str(v)  # noqa: E731
    print(json.dumps(body, ensure_ascii=False, default=default))


def main(tool, fn, required=()):
    """The script entry: one call of `tool` under skill_run, its arguments a JSON object on stdin
    (or, when stdin is empty, as the one command-line argument)."""
    try:
        text = sys.stdin.read().strip() or (sys.argv[1].strip() if len(sys.argv) == 2 else "")
        args = json.loads(text or "{}")
        if not isinstance(args, dict):
            raise ValueError("cần một đối tượng JSON")
    except ValueError as error:
        _print(fail("BAD_JSON", f"stdin không phải đối tượng JSON: {error}"))
        return 2
    if "RT_DIR" not in os.environ:
        # A warm Code Interpreter session must carry nothing from the last call.
        shutil.rmtree(config.ROOT, ignore_errors=True)
    store = sync.Store() if config.BUCKET else None
    started = time.time()
    pulled = store.pull(sync.scope(snapshot_id_of(tool, args))) if store else 0
    ran = time.time()
    body = call(tool, fn, args, required)
    done = time.time()
    pushed, deleted = store.push() if store else (0, 0)
    body["meta"]["sync"] = {"pulled": pulled, "cached": store.cache_hits if store else 0, "pushed": pushed,
                            "deleted": deleted, "pull_s": round(ran - started, 1),
                            "call_s": round(done - ran, 1), "push_s": round(time.time() - done, 1)}
    _print(body)
    return 0
