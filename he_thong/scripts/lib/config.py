"""Settings of skill research-tools: references/runtime.json, read once; RT_* variables override it in local tests."""
import json
import os
import urllib.parse

SKILL = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REFERENCES = os.path.join(SKILL, "references")
VENDOR = os.path.join(SKILL, "vendor")

with open(os.path.join(REFERENCES, "runtime.json")) as _f:
    SETTINGS = json.load(_f)
with open(os.path.join(REFERENCES, "lo9f-q.json"), encoding="utf-8") as _f:
    LO9F_Q = json.load(_f)

VERSION = "rt@0.5.0+ztools-80ef5c27"
# Fixed path: ztools stores keep absolute bundle paths in records that are never rewritten.
ROOT = os.environ.get("RT_DIR", "/tmp/rt")
BUCKET = os.environ.get("RT_S3_BUCKET", SETTINGS["bucket"])  # "" turns S3 off (local tests)
PREFIX = SETTINGS["prefix"]
REGION = SETTINGS["region"]
AIGW_URL = SETTINGS["aigw_url"]
AIGW_IP = SETTINGS.get("aigw_ip")
AIGW_SECRET = SETTINGS["aigw_secret"]
# FIIN through its AgentCore runtime (SigV4) instead of AIGW when runtime.json names it.
_FIIN_ARN = SETTINGS.get("fiin_runtime_arn")
FIIN_RUNTIME_URL = (f"https://bedrock-agentcore.{SETTINGS['region']}.amazonaws.com/runtimes/"
                    f"{urllib.parse.quote(_FIIN_ARN, safe='')}/invocations?qualifier=DEFAULT") if _FIIN_ARN else None
QUERY_WORKERS = int(SETTINGS.get("query_workers") or 6)
STORE_VIEWER = SETTINGS.get("store_viewer")
KB = SETTINGS.get("kb") or {}

STORES = os.path.join(ROOT, "stores")
RESEARCH = os.path.join(STORES, "research")
TERMS = os.path.join(REFERENCES, "terms.json")
SECTOR_KEYS = os.path.join(REFERENCES, "sector_keys.csv")
TICKER_PARAMS = os.path.join(REFERENCES, "tham-so-ma.csv")
SLOT_RULES = os.path.join(REFERENCES, "slot-rules.md")
BUNDLE_CHECK = os.path.join(VENDOR, "kiem_bundle.py")
KB_METRICS = os.path.join(REFERENCES, "kb-metrics.json")
