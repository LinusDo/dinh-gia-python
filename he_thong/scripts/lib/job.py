"""One job (one ticker, one data date): its files under /tmp/rt, its snapshot and its per-role state."""
import json
import os
import time

from lib import config, sync


def path(*parts):
    p = os.path.join(config.ROOT, *parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p


def load(*parts, default=None):
    try:
        with open(path(*parts)) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(value, *parts):
    # Write then rename: a reader in another process never sees a half-written file.
    target = path(*parts)
    temp = f"{target}.{os.getpid()}.tmp"
    with open(temp, "w") as f:
        json.dump(value, f, ensure_ascii=False, sort_keys=True)
    os.replace(temp, target)


def next_dir(*parts):
    """A new numbered folder under parts: every call keeps its own files."""
    parent = os.path.join(config.ROOT, *parts)
    os.makedirs(parent, exist_ok=True)
    n = 1 + len([d for d in os.listdir(parent) if d[:2].isdigit()])
    folder = os.path.join(parent, f"{n:02d}")
    os.makedirs(folder)
    return folder


def find_file(folder, name):
    if not folder:
        return None
    for base, _, files in os.walk(folder):
        if name in files:
            return os.path.join(base, name)
    return None


def snapshot(snapshot_id):
    snap = load("snap", f"{snapshot_id}.json")
    if snap is None:
        raise KeyError(f"snapshot {snapshot_id} không tồn tại; node prepare gọi bundle_build trước")
    return snap


def run_state(snapshot_id):
    folder = os.path.join(config.ROOT, "state", snapshot_id)
    names = sorted(n for n in os.listdir(folder) if n.endswith(".json")) if os.path.isdir(folder) else []
    return {name[:-5]: load("state", snapshot_id, name) for name in names}


def update_state(snapshot_id, role, **fields):
    # One file per role: parallel roles run in separate sessions and sync per file.
    own = load("state", snapshot_id, role + ".json", default={})
    own.update(fields, updated_at=time.time())
    save(own, "state", snapshot_id, role + ".json")
    state = run_state(snapshot_id)
    sync.audit(snapshot_id, "state.json", json.dumps(state, ensure_ascii=False, sort_keys=True))
    return state
