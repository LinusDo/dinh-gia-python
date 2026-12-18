"""Áp các bản vá L1 ebf6234 trên bản sao tạm. Mỗi tổ hợp có bộ module riêng."""
from __future__ import annotations

import functools
import importlib.util
import json
import re
import shutil
import sys
import tempfile
import threading
from pathlib import Path

from quick_model import hybrid, service

from .common import Refuse

BASE = Path(service.__file__).resolve().parent
PATCHES = Path(__file__).with_name("l1_patches")
CONFIG = Path(__file__).resolve().parents[3] / "references/lo9f-l1.json"
SWITCHES = ("01", "02", "03", "04")
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@[^\n]*\n", re.M)
LOCK = threading.Lock()


def options(inp=None):
    """Chuẩn hoá và lưu đủ công tắc cùng đầu vào để có thể phát lại lượt cũ."""
    if inp is None:
        inp = {}
    if not isinstance(inp, dict) or inp.keys() - {"switches", "cash_dividend_per_share", "shares_outstanding", "dividend_policy", "one_offs"}:
        raise Refuse("INVALID_INPUT", [("l1", "cấu hình bản vá L1 không hợp lệ")])
    switches = inp.get("switches", {})
    if not isinstance(switches, dict) or any(k not in SWITCHES or type(v) is not bool for k, v in switches.items()):
        raise Refuse("INVALID_INPUT", [("l1/switches", "chọn true hoặc false cho mỗi bản vá 01–04")])
    try:
        defaults = json.loads(CONFIG.read_text(encoding="utf-8"))
    except FileNotFoundError:
        # Bản công cụ chép riêng, không kèm references của research-tools, vẫn chạy được L1 gốc.
        defaults = dict.fromkeys(SWITCHES, False)
    return {**inp, "switches": {k: switches.get(k, defaults[k]) for k in SWITCHES}}


def recorded(key):
    """Lượt lưu trước G30 chạy lại với L1 gốc."""
    return key.get("l1") or {"switches": dict.fromkeys(SWITCHES, False)}


def _changes(patch, root):
    """Kiểm cả ngữ cảnh trên bản gốc và giữ riêng các dòng thực sự thay đổi."""
    sections = re.split(r"(?m)^diff --git a/quick_model/", patch)
    if len(sections) < 2 or sections[0]:
        raise RuntimeError("Bản vá L1 thiếu phần chênh lệch mã nguồn")
    for section in sections[1:]:
        path = section.split(" b/quick_model/", 1)[0]
        original = (root / path).read_text(encoding="utf-8").splitlines(keepends=True)
        hunks = list(HUNK.finditer(section))
        if not hunks:
            raise RuntimeError(f"Bản vá L1 không có thay đổi cho {path}")
        for i, hunk in enumerate(hunks):
            start = int(hunk[1]) - 1
            end = hunks[i + 1].start() if i + 1 < len(hunks) else len(section)
            rows = section[hunk.end():end].splitlines(keepends=True)
            before = [line[1:] for line in rows if line[:1] in (" ", "-")]
            if start < 0 or len(before) != int(hunk[2] or 1) or original[start:start + len(before)] != before:
                raise RuntimeError(f"Bản vá L1 không khớp {path}, dòng {start + 1}")
            cursor, deleted, added = start, [], []
            for line in (*rows, " "):
                if line.startswith(" "):
                    if deleted or added:
                        yield path, (cursor, cursor + len(deleted), added)
                        cursor += len(deleted)
                        deleted, added = [], []
                    cursor += 1
                elif line.startswith("-"):
                    deleted.append(line[1:])
                elif line.startswith("+"):
                    added.append(line[1:])
                else:
                    raise RuntimeError(f"Dòng bản vá không hợp lệ ở {path}")


def _apply(root, enabled):
    changes = {}
    for number in enabled:
        patch, = PATCHES.glob(f"{number}-*.patch")
        for path, change in _changes(patch.read_text(encoding="utf-8"), root):
            changes.setdefault(path, []).append(change)
    for path, edits in changes.items():
        target = root / path
        lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
        result, cursor = [], 0
        for start, end, replacement in sorted(edits, key=lambda edit: edit[:2]):
            if start < cursor:
                raise RuntimeError(f"Các bản vá L1 chồng lên nhau ở {path}, dòng {start + 1}")
            result.extend(lines[cursor:start])
            result.extend(replacement)
            cursor = end
        target.write_text("".join(result + lines[cursor:]), encoding="utf-8")


@functools.lru_cache(maxsize=None)
def _model(enabled):
    tmp = tempfile.TemporaryDirectory(prefix="rt-l1-")
    root = Path(tmp.name) / "quick_model"
    namespace = "_rt_l1_" + Path(tmp.name).name.rsplit("-", 1)[-1]
    try:
        shutil.copytree(BASE, root, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        _apply(root, enabled)
        for path in root.rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            isolated = re.sub(r"(?m)^([ \t]*from )quick_model(?=[. ])", rf"\g<1>{namespace}", source)
            if source != isolated:
                path.write_text(isolated, encoding="utf-8")
        spec = importlib.util.spec_from_file_location(namespace, root / "__init__.py")
        package = importlib.util.module_from_spec(spec)
        sys.modules[namespace] = package
        spec.loader.exec_module(package)
        return importlib.import_module(f"{namespace}.service"), tmp
    except BaseException:
        for name in tuple(sys.modules):
            if name == namespace or name.startswith(namespace + "."):
                del sys.modules[name]
        tmp.cleanup()
        raise


def model(settings):
    enabled = tuple(k for k, on in settings["switches"].items() if on)
    if not enabled:
        return service
    with LOCK:
        return _model(enabled)[0]


def _dividend_schedule(policy, history, scenario):
    """Chi phần còn lại sau quý đã hạch toán. Số tiền hàm trả tính trên mỗi cổ phiếu."""
    plan = hybrid.make_plan(history, scenario.origin, scenario.horizon)
    approved, fallback = policy["plans"], policy["paid_dps"]
    result = {}
    for year in plan.years:
        dps = approved.get(year, fallback)
        if dps is None:
            continue
        quarters = plan.actual.get(year) or []
        cutoff = f"{year}-{('03-31', '06-30', '09-30', '12-31')[int(quarters[-1][-1]) - 1]}" if quarters else ""
        paid = sum(e["dps"] for e in policy["events"] if f"{year}-01-01" <= e["ex"] <= cutoff)
        result[year] = max(0.0, dps - paid)
    return result


def forecast_args(settings):
    """Giả định chuyển vào L1 khi bản vá tương ứng được bật."""
    kwargs = {}
    switches = settings["switches"]
    if switches["02"]:
        if "cash_dividend_per_share" in settings or "shares_outstanding" in settings:
            kwargs.update({k: settings[k] for k in ("cash_dividend_per_share", "shares_outstanding") if k in settings})
        elif policy := settings.get("dividend_policy"):
            kwargs.update(cash_dividend_per_share=functools.partial(_dividend_schedule, policy),
                          shares_outstanding=policy["shares"])
    if switches["04"] and "one_offs" in settings:
        kwargs["one_offs"] = settings["one_offs"]
    return kwargs
