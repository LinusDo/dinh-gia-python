"""The work folder /tmp/rt of one call, kept on S3 under <prefix>rt/ between calls, and the audit copy of a job.

runtime empties the folder before each call. pull() copies the files of one snapshot (and the tool stores),
from the sandbox cache /tmp/rt_cache when S3 still has the same ETag (a warm sandbox serves many calls);
push() uploads what the call wrote or changed and deletes what it removed. Parallel roles write different
files, so per-file sync never loses another role's work.
"""
import os
import shutil
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor

from lib import config

SKIP_SUFFIXES = (".lock", ".tmp", ".part")
SKIP_TOP = ("trace",)
WORKERS = 32
CACHE = "/tmp/rt_cache"
CACHE_MAX_BYTES = 512 * 1024 ** 2
_client = []


def s3():
    if not _client:
        import boto3
        _client.append(boto3.Session(region_name=config.REGION).client("s3"))
    return _client[0]


def scope(snapshot_id):
    """(prefix, test) pairs: the files of snapshot TICKER-YYYYMMDD a tool may read; of the research store, its ticker only."""
    if not snapshot_id:
        return [("stores/", None)]
    ticker, day = snapshot_id.split("-", 1)
    return [(f"snap/{snapshot_id}.json", None), (f"state/{snapshot_id}/", None), (f"runs/{snapshot_id}/", None),
            (f"drafts/{snapshot_id}/", None), (f"results/{snapshot_id}.json", None), (f"answers/{ticker}/", None),
            (f"data/{ticker}/", lambda rel: f"/{day}/" in rel), (f"portal/{ticker}.", lambda rel: f".{day}." in rel),
            ("stores/", lambda rel: not rel.startswith("stores/research/") or rel.startswith(f"stores/research/{ticker}/"))]


def audit(snapshot_id, name, data):
    """Copies one file to the job's audit folder <prefix><snapshot_id>/; a failure is returned, never raised."""
    if not config.BUCKET or not snapshot_id:
        return None
    kind = "text/markdown; charset=utf-8" if name.endswith(".md") else "application/json"
    try:
        s3().put_object(Bucket=config.BUCKET, Key=f"{config.PREFIX}{snapshot_id}/{name}",
                        Body=data.encode() if isinstance(data, str) else data, ContentType=kind)
        return None
    except Exception as error:  # noqa: BLE001
        print(f"rt: audit copy of {snapshot_id}/{name} failed: {error}", file=sys.stderr, flush=True)
        return f"{type(error).__name__}: {error}"


def _trim_cache():
    """Empties the cache once it outgrows CACHE_MAX_BYTES; it only ever saves downloads."""
    try:
        size = sum(entry.stat().st_size for entry in os.scandir(CACHE) if entry.is_file())
    except FileNotFoundError:
        return
    if size > CACHE_MAX_BYTES:
        shutil.rmtree(CACHE, ignore_errors=True)


class Store:
    def __init__(self):
        self.bucket, self.prefix, self.root = config.BUCKET, config.PREFIX + "rt/", config.ROOT
        self.seen = {}
        self.cache_hits = 0

    def _keys(self, sub):
        """(rel, etag) of every object under sub."""
        pages = s3().get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=self.prefix + sub)
        for page in pages:
            for item in page.get("Contents", []):
                yield item["Key"][len(self.prefix):], item["ETag"].strip('"')

    def _stamp(self, rel):
        info = os.stat(os.path.join(self.root, rel))
        return info.st_size, info.st_mtime_ns

    def pull(self, pairs):
        items = [(rel, etag) for sub, test in pairs for rel, etag in self._keys(sub)
                 if not rel.endswith("/") and (test is None or test(rel))]
        _trim_cache()
        os.makedirs(CACHE, exist_ok=True)
        hits = []

        def get(item):
            rel, etag = item
            target = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            # Cache entries are named by ETag: an object S3 still holds unchanged is copied, never fetched again.
            cached = os.path.join(CACHE, etag.replace("/", "_"))
            if os.path.exists(cached):
                hits.append(rel)
            else:
                part = f"{cached}.{uuid.uuid4().hex}.part"
                try:
                    body = s3().get_object(Bucket=self.bucket, Key=self.prefix + rel, IfMatch=etag)["Body"]
                    with open(part, "wb") as f:
                        shutil.copyfileobj(body, f, 1024 * 1024)
                    os.replace(part, cached)
                except Exception:  # noqa: BLE001 - changed since listed: fetch it as it is now, uncached
                    if os.path.exists(part):
                        os.remove(part)
                    s3().download_file(self.bucket, self.prefix + rel, target)
                    self.seen[rel] = self._stamp(rel)
                    return
            shutil.copyfile(cached, target)
            self.seen[rel] = self._stamp(rel)

        with ThreadPoolExecutor(WORKERS) as pool:
            list(pool.map(get, items))
        self.cache_hits = len(hits)
        return len(items)

    def push(self):
        changed, present = [], set()
        for base, _, files in os.walk(self.root):
            for name in files:
                rel = os.path.relpath(os.path.join(base, name), self.root)
                if rel.split(os.sep, 1)[0] in SKIP_TOP or name.endswith(SKIP_SUFFIXES):
                    continue
                present.add(rel)
                if self.seen.get(rel) != self._stamp(rel):
                    changed.append(rel)
        gone = [rel for rel in self.seen if rel not in present]

        def put(rel):
            s3().upload_file(os.path.join(self.root, rel), self.bucket, self.prefix + rel)
            self.seen[rel] = self._stamp(rel)

        with ThreadPoolExecutor(WORKERS) as pool:
            list(pool.map(put, changed))
        for start in range(0, len(gone), 1000):
            batch = [{"Key": self.prefix + rel} for rel in gone[start:start + 1000]]
            reply = s3().delete_objects(Bucket=self.bucket, Delete={"Objects": batch, "Quiet": True})
            if reply.get("Errors"):
                # A key left behind would come back on the next pull as stale state.
                first = reply["Errors"][0]
                raise RuntimeError(f"S3 không xoá được {len(reply['Errors'])} tệp, ví dụ {first['Key']}: {first['Code']}")
        for rel in gone:
            self.seen.pop(rel, None)
        return len(changed), len(gone)
