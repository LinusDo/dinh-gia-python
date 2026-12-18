"""Công cụ dự phóng gọi L1 với các bản vá được bật cho lượt chạy.

op run          (ticker, com_type_code, icb_code, dataset_dir) -> nhóm báo cáo tài chính -> dự phóng -> cổng kiểm -> câu trả lời ngắn; lượt chạy lưu theo nội dung đầu vào
op view         hình dạng khác của một lượt đã lưu, không tính lại
op explain      một ô: công thức và các phần đóng góp lớn nhất
op assumptions  giả định được phép nhập, theo nhóm
Cùng dữ liệu, cùng phiên bản mô hình và công cụ, cùng giả định: cùng `run_id` và trả lại bản đã lưu. Theo quy tắc của mô hình (v2.6.8, v2.7.0): dùng số khi
`usable` là true; thiếu vốn, LNST âm, đổi phạm vi hợp nhất là cờ (`flags`), không chặn; `publishable` chỉ quyết định đăng tự động.
Lô 8 (L1 v2.7.6, PROVISIONAL): mã công ty mẹ của holdings.json (VIC) chạy L1 trực tiếp; cách công ty mẹ (chỉ KQKD) chỉ để đối chiếu (settings.HOLDING)."""
from __future__ import annotations

import csv
import functools
import json
import math
import os
import pathlib
import re
import shutil
import statistics
import tempfile
from decimal import Decimal

from quick_model import service
from quick_model.families.nonfinancial.engine import FUNDING_GAP_MATERIAL
from quick_model.paths import CONFIG_DIR

from . import l1_overlay, settings
from .common import BILLION, Fail, Refuse, bn, canonical, clean, edge, need, sha_file, sha_hex, vi

SCHEMA = "quick_model_tools.run@1"
SUFFIX = {"INCOME_STATEMENT": "is", "BALANCE_SHEET": "bs", "CASH_FLOW": "cf", "STX_FSC_NOTECOMPANY": "note", "STX_FSC_NOTEBANK": "notes"}
MONTHS = {1: 3, 2: 3, 3: 3, 4: 3, 5: 12, 6: 6, 9: 9}
VIEWS = ("brief", "thesis", "table", "assumptions", "issues", "one_offs", "ratios")


# ------------------------------------------------------------------------------------------------------------ định danh
@functools.lru_cache(maxsize=1)
def engine() -> dict:
    """Phiên bản mô hình và mã băm của mã nguồn, cấu hình mô hình và công cụ: đổi một dòng là `run_id` đổi."""
    here = pathlib.Path(__file__).resolve().parent
    model = CONFIG_DIR.parent
    files = [p for p in sorted(model.rglob("*")) if p.is_file() and "__pycache__" not in p.parts]
    tools = sorted([*here.glob("*.py"), *l1_overlay.PATCHES.glob("*.patch")])
    return {"model_version": service.MODEL_VERSION, "model_sha256": sha_hex(canonical({p.relative_to(model).as_posix(): sha_file(p) for p in files})),
            "tool_sha256": sha_hex(canonical({p.name: sha_file(p) for p in tools}))}


def dataset_files(folder: pathlib.Path, ticker: str) -> dict[str, pathlib.Path]:
    return {t: p for t, s in SUFFIX.items() if (p := folder / f"{ticker.lower()}_{s}.csv").is_file()}


def holding_subs(ticker: str) -> dict[str, str]:
    """Lô 8: {mã công ty con: nhóm BCTC} của mã công ty mẹ khai báo trong quick_model/config/holdings.json (L1 v2.7.6, holding v1.0; hiện VIC:
    VHM, VPL, VEF, VNB); {} với mã khác hay bản mô hình chưa có holding. Phía gọi kéo BCTC của các mã này vào cùng thư mục dữ liệu."""
    try:
        from quick_model.holding import holding_spec
    except ImportError:                                       # bản mô hình trước v2.7.6
        return {}
    spec = holding_spec(str(ticker).upper())
    return {s.ticker: s.family for s in spec.subsidiaries} if spec else {}


def dataset_id(folder: pathlib.Path, ticker: str) -> dict:
    """Mã nội dung của dữ liệu một lượt. Lô 8: mã công ty mẹ băm cả BCTC công ty con có trong thư mục (`holding_subs`), nên lượt đối chiếu cách
    công ty mẹ đổi khi dữ liệu công ty con đổi; mã khác giữ đúng mã cũ."""
    ps = list(dataset_files(folder, ticker).values())
    if not ps:
        raise Refuse("INPUT_MISSING", [need("dataset_dir", f"không có tệp {ticker.lower()}_is.csv … trong thư mục dữ liệu")])
    ps += [p for sub in holding_subs(ticker) for p in dataset_files(folder, sub).values()]
    got = sorted(({"path": p.name, "sha256": sha_file(p)} for p in ps), key=lambda f: f["path"])
    return {"id": "data:" + sha_hex(canonical(got)), "files": got}


def audit(folder: pathlib.Path, ticker: str) -> dict:
    """Quý mới nhất có ở cả kết quả kinh doanh và cân đối, dù mô hình có dùng hay không (để báo quý bị bỏ lặng lẽ)."""
    latest = {}
    for table, p in dataset_files(folder, ticker).items():
        qs = set()
        with open(p, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                g = {k.replace("_", "").upper(): v for k, v in r.items() if k}
                if (g.get("TICKER") or "").upper() != ticker:
                    continue
                try:
                    y, ln = int(float(g.get("YEARREPORT"))), int(float(g.get("LENGTHREPORT")))
                except (TypeError, ValueError):
                    continue
                if ln in (1, 2, 3, 4):
                    qs.add(f"{y}Q{ln}")
        latest[table] = qs
    both = latest.get("INCOME_STATEMENT", set()) & latest.get("BALANCE_SHEET", set())
    return {"latest_quarter": max(both) if both else None}


def route(ticker: str, com_type_code, icb_code, family: str | None = None) -> str:
    """Nhóm của mã theo dòng ORGANIZATION. Chứng khoán, bảo hiểm, bất động sản và loại lạ bị từ chối: mô hình vẫn ra số cho các mã này nhưng là
    số sai (một mã chứng khoán chạy như phi tài chính không có cảnh báo nào). Khoá `settings.ROUTING["real_estate_on"]` (mặc định tắt, như
    Production) bật thì bất động sản CT, ICB 8633, 8637 đi nhóm `real_estate` của mô hình (L1 BĐS v1.0, từ v2.7.2; lô 40b)."""
    r = settings.ROUTING
    ctype, icb = str(com_type_code).strip().upper(), str(icb_code).strip()
    icb = icb.zfill(4) if icb.isdigit() else icb
    if ctype in r["unsupported_com_type"]:
        raise Refuse("FAMILY_UNSUPPORTED", [("com_type_code", f"{ticker}: {r['unsupported_com_type'][ctype]} — {r['waiting']}")])
    by_icb = r.get("family_by_icb", {}) if r.get("real_estate_on") else {}
    fam = by_icb.get(ctype, {}).get(icb)
    if fam is None:
        for prefix, name in r["unsupported_icb_prefix"].items():
            if icb.startswith(prefix):
                # tên họ giữ nguyên chữ "bất động sản" (phía gọi đọc tên họ từ câu này để in bài, F2), kể cả mã 86xx ngoài 8633, 8637
                raise Refuse("FAMILY_UNSUPPORTED", [("icb_code", f"{ticker}: {name} — {r['waiting']}")])
    fam = fam or r["family_by_com_type"].get(ctype)
    if fam is None or fam not in service.FAMILIES:
        raise Refuse("FAMILY_UNSUPPORTED", [("com_type_code", f"{ticker}: COM_TYPE_CODE {ctype!r} chưa có trong cấu hình")])
    if not (icb.isdigit() and len(icb) == 4):
        raise Refuse("INVALID_INPUT", [("icb_code", f"{icb_code!r} không phải mã ICB 4 chữ số")])
    if family and family != fam:
        raise Refuse("INVALID_INPUT", [("family", f"{family!r} khác nhóm {fam!r} suy từ COM_TYPE_CODE {ctype}")])
    return fam


# ------------------------------------------------------------------------------------------------------------ cổng kiểm
STATEMENT_VI = {"IS": "kết quả kinh doanh", "CF": "lưu chuyển tiền tệ"}


def notes_v27(out) -> list[tuple[str, dict]]:
    """Cờ lưu ý từ ghi chú (issues) mới của mô hình v2.6.9–v2.7.3, theo thứ tự cố định; không cờ nào chặn (settings.GATE)."""
    iss = out.issues
    if not len(iss):
        return []
    rows = [{k: (v if isinstance(v, str) else None) for k, v in r.items()} for _, r in iss.iterrows()]  # ô trống (NaN) thành None
    label = {}
    for frame in (out.annual, out.quarterly):
        if frame is not None and "label" in frame.columns:
            label.update({k: v for k, v in zip(frame["line_id"], frame["label"]) if isinstance(v, str) and v})
    res = []
    derived = {}
    for r in rows:
        if r["code"] == "quarter_derived" and r["period"]:
            st = str(r["message"] or "").split(" ")[0]
            derived.setdefault(r["period"], set()).add(STATEMENT_VI.get(st, st))
    if derived:
        res.append(("QUARTER_DERIVED", {"what": ", ".join(f"{q} ({', '.join(sorted(v))})" for q, v in sorted(derived.items()))}))
    bal = {}
    for r in rows:
        if r["code"] not in ("unclassified_balance", "blank_filled_from_parent"):
            continue
        m = re.search(r"\((\d+(?:\.\d+)?)%\)", r["message"] or "")
        pct = f" {vi(float(m.group(1)), 2)}%" if m else ""
        if r["code"] == "unclassified_balance":
            side = "nguồn vốn" if r["target"] == "unclassified_resources" else "tài sản"
            text = f"tổng {side} trong nguồn lệch tổng các khoản mục đã gán{pct}, mô hình gom phần chênh vào dòng chưa phân loại"
        else:
            text = (f"{label.get(r['target'], r['target'])} để trống trong nguồn nhưng đã nằm trong tổng nhóm, mô hình gán phần chênh{pct} "
                    "cho khoản mục này")
        bal.setdefault(r["period"] or "?", []).append(text)
    for period in sorted(bal):
        res.append(("BALANCE_UNCLASSIFIED", {"period": period, "what": "; ".join(dict.fromkeys(bal[period]))}))
    capped = sorted({r["period"] for r in rows if r["code"] == "dep_capped" and r["period"]})
    if capped:
        res.append(("DEP_CAPPED", {"periods": ", ".join(capped)}))
    for r in rows:
        if r["code"] == "debt_cap_exceeded":
            res.append(("DEBT_CAP_EXCEEDED", {"period": r["period"], "what": r["message"]}))
    return res


def loss_in_path(annual, quarterly) -> str | None:
    """Nơi LNST cổ đông công ty mẹ không dương: quý báo cáo mới nhất, hoặc một trong ba năm dự phóng đầu (nhân bội số sẽ vô nghĩa).
    Mã chỉ có báo cáo năm (không quý thực tế nào, ví dụ A32 03/12/2026: IndexError ở đây làm lượt dự phóng lỗi) thì chỉ xét năm dự phóng."""
    a, q = annual.set_index("line_id").loc["npat_parent"], quarterly.set_index("line_id").loc["npat_parent"]
    acts = [c for c in quarterly.columns if c.endswith(" A")]
    last = acts[-1] if acts else None
    bad = [last[:-2]] if last and q[last] == q[last] and q[last] <= 0 else []
    bad += [c[:-2] for c in [c for c in annual.columns if c.endswith(" F")][:3] if a[c] == a[c] and a[c] <= 0]
    return ", ".join(bad) or None


def scope_break(quarterly) -> tuple[str, str] | None:
    """(quý đầu của mặt bằng mới, cái gì đổi): tỷ trọng lợi ích cổ đông không kiểm soát, hoặc lãi công ty liên kết trên LNTT, nhảy sang một mức
    khác và ở lại đó. Chỉ xét phi tài chính (ngân hàng không có các dòng này)."""
    c = settings.GATE["scope"]
    df = quarterly.set_index("line_id")
    cols = [x for x in df.columns if x.endswith(" A")]
    if not {"npat", "npat_minority", "pbt", "jv_associates"} <= set(df.index):
        return None

    def share(a, b):
        return [None if df.loc[b, x] != df.loc[b, x] or df.loc[b, x] <= 0 or df.loc[a, x] != df.loc[a, x] else float(df.loc[a, x] / df.loc[b, x]) for x in cols]
    mi, jv = share("npat_minority", "npat"), share("jv_associates", "pbt")
    for k in range(max(c["min_before"], len(cols) - c["max_after"]), len(cols)):
        for name, v, test in (("lợi ích cổ đông không kiểm soát", mi, lambda m, x: m >= c["minority_min_share"] and x <= m * c["minority_ratio"]),
                              ("lãi công ty liên kết", jv, lambda m, x: x >= c["jv_min_share"] and x >= max(m, 0.01) * c["jv_ratio"])):
            before, after = v[:k], v[k:]
            if None in after or sum(x is not None for x in before) < c["min_before"]:
                continue
            m = statistics.median(x for x in before if x is not None)
            if all(test(m, x) for x in after):
                return cols[k][:-2], f"{name} {m * 100:.0f}% → {statistics.median(after) * 100:.0f}%"
    return None


def auto_rebase_default(family: str) -> bool:
    """Nghi đổi phạm vi hợp nhất thì báo SCOPE_SUSPECT (phía gọi chạy lại với rebase) hay SCOPE_SUSPECT_KEPT (không chạy lại): theo
    `settings.REBASE["auto_off"]` (lô 40b; mặc định chưa tắt nhóm nào)."""
    return family not in settings.REBASE["auto_off"]


def gate(out, aud: dict, overrides: dict, rebased: dict | None = None, *, family: str | None = None, auto_rebase: bool = True) -> tuple[list[dict], list[dict]]:
    """(lý do chặn, cờ). Chặn chỉ khi mô hình nói không dùng được (`status.usable` false); mọi thứ khác là cờ. `auto_rebase` false: nghi đổi
    phạm vi hợp nhất báo SCOPE_SUSPECT_KEPT (không mời phía gọi chạy lại với rebase)."""
    g, st, iss = settings.GATE, out.status, out.issues
    block, flags = [], []

    def add(dst, texts, code, **kw):
        dst.append({"code": code, "text": texts[code].format(**kw), **({"quarter": kw["q"]} if "q" in kw else {})})
    if not st.get("usable", st.get("ok")) or out.annual is None:
        err = iss[iss["severity"] == "error"] if len(iss) else iss
        need = sorted({str(t) for c, t in zip(err.get("code", []), err.get("target", [])) if c == "needs_input" and t})
        if need:
            add(block, g["block_texts"], "NEEDS_INPUT", ids=", ".join(need))
        other = [f"{c}: {m}" for c, m in zip(err.get("code", []), err.get("message", [])) if c != "needs_input"]
        if other or not need:
            add(block, g["block_texts"], "NO_RESULT", detail="; ".join(dict.fromkeys(other)) [:300] or "xem view issues")
        return block, flags
    if out.quarterly is None or not any(str(c).endswith(" A") for c in out.quarterly.columns):
        add(block, g["block_texts"], "NO_QUARTER_ACTUAL")
        return block, flags
    up = st.get("flags") or []
    gap, material = st.get("funding_gap_max") or 0, st.get("funding_gap_material")
    if gap > 0 or "funding_gap" in up or "funding_gap_minor" in up:
        # v2.7.0: thiếu vốn đáng kể (> 10% tổng tài sản) mới là FUNDING_GAP; nhỏ hơn là FUNDING_GAP_MINOR (thông tin). Không có trường
        # funding_gap_material (bản mô hình cũ): như trước, có thiếu vốn là FUNDING_GAP.
        big = "funding_gap" in up or (material is None and "funding_gap_minor" not in up)
        ratio = st.get("funding_gap_ratio_max")
        add(flags, g["flag_texts"], "FUNDING_GAP" if big else "FUNDING_GAP_MINOR", gap=f"{gap / 1e9:,.0f}".replace(",", "."),
            ratio=f", bằng {vi(float(ratio) * 100, 1)}% tổng tài sản" if isinstance(ratio, (int, float)) and math.isfinite(ratio) else "",
            period=(st.get("first_material_gap_period") if big else None) or st.get("first_gap_period") or "?", limit=f"{vi(FUNDING_GAP_MATERIAL * 100, 0)}%")
    for code, what in notes_v27(out):
        add(flags, g["flag_texts"], code, **what)
    loss = loss_in_path(out.annual, out.quarterly)
    if "negative_earnings" in up or loss:
        add(flags, g["flag_texts"], "NEGATIVE_EARNINGS", what=loss or "kỳ dự phóng")
    if "not_balanced" in up:
        add(flags, g["flag_texts"], "NOT_BALANCED")
    if not st.get("publishable"):
        add(flags, g["flag_texts"], "NOT_PUBLISHABLE")
    raw, used = aud["latest_quarter"], out.meta.get("last_reported_quarter")
    if raw and used and raw > used:
        add(flags, g["flag_texts"], "LATEST_QUARTER_NOT_USED", raw=raw, used=used)
    if out.quarterly is not None and (sb := scope_break(out.quarterly)):
        code = "REBASED" if rebased else "SCOPE_SUSPECT" if auto_rebase else "SCOPE_SUSPECT_KEPT"
        why = settings.REBASE["auto_off"].get(family) or "người gọi tắt: auto_rebase false"
        add(flags, g["flag_texts"], code, q=sb[0], what=sb[1], y=out.meta["forecast_years"][0], **({"why": why} if code == "SCOPE_SUSPECT_KEPT" else {}))
    hit = sorted({r["target"] for _, r in iss.iterrows() if r["code"] in g["warn_codes_override"] and r["target"] in overrides and r["target"] not in (rebased or {})}) if len(iss) else []
    if hit:
        add(flags, g["flag_texts"], "OVERRIDE_OUTSIDE_HISTORY", ids=", ".join(hit))
    return block, flags


# ------------------------------------------------------------------------------------------------------------ lượt chạy
def check_overrides(overrides: dict | None, family: str, years: int | None) -> dict:
    """Giả định nhập tay theo đúng dạng mô hình nhận; mọi lỗi được nêu một lần (bản thân mô hình dừng ở lỗi đầu)."""
    cat = {a["assumption_id"]: a for a in service.assumption_catalog(family)}
    out, bad = {}, []
    for aid, v in sorted((overrides or {}).items()):
        if aid not in cat:
            bad.append((f"overrides/{aid}", "không có giả định này"))
            continue
        vals = list(v.values()) if isinstance(v, dict) else list(v) if isinstance(v, list) else [v]
        if not vals or any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in vals):
            bad.append((f"overrides/{aid}", "phải là số, danh sách số hoặc {năm: số}"))
            continue
        lo, hi = cat[aid]["valid_min"], cat[aid]["valid_max"]
        if any((lo is not None and x < lo) or (hi is not None and x > hi) for x in vals):
            bad.append((f"overrides/{aid}", f"ngoài miền hợp lệ [{lo}, {hi}]"))
            continue
        out[aid] = v
    if bad:
        raise Refuse("OVERRIDE_INVALID", bad)
    return out


def _compute(ticker, family, folder, years, overrides, l1):
    """Lô 8 (PROVISIONAL, settings.HOLDING): luôn chạy L1 trực tiếp (`holding=False`); với mã không khai báo holding thì như trước."""
    model = l1_overlay.model(l1)
    try:
        return model.forecast(ticker, family, folder=folder, years=years, overrides=overrides or None, holding=False,
                              **l1_overlay.forecast_args(l1))
    except model.ServiceError as e:
        if "one_offs" in l1 and isinstance(e.__context__, ValueError):
            raise Refuse("ONE_OFF_INVALID", [("one_offs", str(e))]) from None
        raise Refuse("DATA_INVALID", [("dataset_dir", str(e))]) from None
    except Exception as e:                                    # mô hình không có lớp lỗi riêng cho các trường hợp còn lại
        raise Fail("MODEL_FAILED", f"{type(e).__name__}: {str(e)[:200]}") from None


def holding_ref(ticker: str, family: str, folder, years) -> dict | None:
    """Lô 8 (10/12/2026, PROVISIONAL): số của cách công ty mẹ (holding v1.0 của mô hình) để đối chiếu, không dùng cho lượt. None khi mã không
    khai báo holding; {"applied": False, "why"} khi tắt, lỗi hoặc không công ty con nào đủ điều kiện (thiếu dữ liệu, lệch quý...; `excluded`
    là lý do của mô hình); còn lại: công ty con đã trừ (tỷ lệ, nhóm chạy), bị loại, LNST mẹ `HOLDING["nam"]` năm dự phóng đầu (tỷ đồng), cờ."""
    from quick_model.holding import holding_spec
    spec = holding_spec(ticker) if holding_subs(ticker) else None
    if spec is None:
        return None
    base = {"applied": False, "window_quarters": spec.window_quarters}
    if not settings.HOLDING["tham_khao"]:
        return {**base, "why": "tắt chạy đối chiếu (settings.HOLDING)"}
    try:
        out = service.forecast(ticker, family, folder=folder, years=years)
    except Exception as e:                                    # đối chiếu lỗi không làm hỏng lượt trực tiếp
        return {**base, "why": f"{type(e).__name__}: {str(e)[:200]}"}
    h = out.meta.get("holding") or {}
    ex = [{"ticker": x.get("ticker"), "reason": str(x.get("reason"))[:200]} for x in h.get("excluded") or []]
    if not h.get("applied") or out.annual is None:
        return {**base, "why": "không công ty con nào đủ điều kiện trừ", "excluded": ex}
    a = out.annual.set_index("line_id")
    fc = [c for c in out.annual.columns if str(c).endswith(" F")][:settings.HOLDING["nam"]]
    return {**base, "applied": True, "version": h.get("version"),
            "subsidiaries": [{"ticker": s["ticker"], "share": s["share"], "family": s.get("run_family")} for s in h.get("subsidiaries") or []],
            "excluded": ex, "publishable": bool(out.status.get("publishable")), "flags": [str(f) for f in out.status.get("flags") or []],
            "npat_parent": {c[:4]: edge(a.loc["npat_parent", c], "VND") if "npat_parent" in a.index else None for c in fc}}


def holding_flag(ticker: str, ref: dict) -> dict:
    """Cờ HOLDING_CHI_KQKD của lượt mã công ty mẹ (lô 8): lượt dự phóng trực tiếp; số đối chiếu của cách công ty mẹ bằng lời thường (lý do kỹ
    thuật chỉ ở khối `holding` của lượt)."""
    if ref.get("applied"):
        nam = ", ".join(f"{y} {vi(float(v))} tỷ đồng" for y, v in ref["npat_parent"].items() if v is not None)
        subs = ", ".join(f"{s['ticker']} {vi(float(s['share']) * 100, 2)}%" for s in ref["subsidiaries"])
        loai = ", ".join(str(x["ticker"]) for x in ref.get("excluded") or [])
        what = f"LNST công ty mẹ theo cách công ty mẹ (trừ {subs}" + (f"; chưa trừ {loai}" if loai else "") + f"), chỉ để đối chiếu: {nam}"
    elif ref.get("excluded") is not None:
        what = "cách công ty mẹ không chạy được ở lượt này vì không công ty con nào có đủ số liệu cùng kỳ với công ty mẹ"
    else:
        what = "cách công ty mẹ không chạy được ở lượt này"
    return {"code": "HOLDING_CHI_KQKD", "text": settings.GATE["flag_texts"]["HOLDING_CHI_KQKD"].format(
        ticker=ticker, win=ref.get("window_quarters") or 8, tham_khao=what)}


def _grid(df) -> dict:
    head = ("line_id", "label", "statement", "unit")
    cols = [c for c in df.columns if c not in head]
    return {"columns": cols, "rows": [{**{h: r[h] for h in head}, "values": [edge(r[c], r["unit"]) for c in cols]} for _, r in df.iterrows()]}


def _keep(root: pathlib.Path, folder: pathlib.Path, ticker: str, ds: dict) -> pathlib.Path:
    """Bản sao dữ liệu trong kho, đặt tên theo mã nội dung: lần giải thích sau (tiến trình khác, dịch vụ) vẫn tìm thấy."""
    dst = root / "data" / ds["id"].split(":")[1]
    if not dst.is_dir():
        tmp = dst.with_name(f"{dst.name}.{os.getpid()}.tmp")
        tmp.mkdir(parents=True)
        for f in ds["files"]:
            shutil.copyfile(folder / f["path"], tmp / f["path"])
        try:
            os.replace(tmp, dst)
        except OSError:                                        # lượt khác vừa ghi cùng nội dung
            shutil.rmtree(tmp, ignore_errors=True)
    if dataset_id(dst, ticker)["id"] != ds["id"]:
        raise Refuse("RUN_TAMPERED", [("store", "dữ liệu đã lưu không còn khớp mã của nó")])
    return dst


def rebase_overrides(doc: dict, first: str) -> dict:
    """Giả định đọc từ các quý từ `first` (mặt bằng hợp nhất mới), tính bằng mã: biên, tỷ lệ chi phí, thuế, phần cổ đông không kiểm soát, lãi
    liên kết và thu nhập tài chính quy ra năm. Áp từ năm dự phóng thứ hai; năm đang chạy giữ đúng giá trị của lượt gốc. Tăng trưởng doanh
    thu vẫn của mô hình."""
    q, y = doc["quarterly"], doc["annual"]
    qs = [i for i, c in enumerate(q["columns"]) if c.endswith(" A") and c[:-2] >= first]
    fc = [c for c in y["columns"] if c.endswith(" F")]
    now = {r["line_id"]: sum(Decimal(r["values"][i]) for i in qs) for r in q["rows"] if all(r["values"][i] is not None for i in qs)}
    run = {r["line_id"]: Decimal(r["values"][y["columns"].index(fc[0])]) for r in y["rows"] if r["values"][y["columns"].index(fc[0])] is not None}

    def shape(v: dict, yearly) -> dict:
        rev = v["net_revenue"]
        return {"gross_margin": v["gross_profit"] / rev, "selling_expense_ratio": -v["selling_expense"] / rev, "selling_fixed_cost": Decimal(0),
                "admin_expense_ratio": -v["admin_expense"] / rev, "admin_fixed_cost": Decimal(0), "other_financial_expense_ratio": -v["other_financial_expense"] / rev,
                "minority_share": max(Decimal(0), v["npat_minority"] / v["npat"]), "effective_tax_rate": -v["income_tax"] / v["pbt"],
                "jv_associates_run_rate": v["jv_associates"] * yearly * BILLION, "financial_income_run_rate": v["financial_income"] * yearly * BILLION}
    a, b = shape(run, Decimal(1)), shape(now, Decimal(4) / len(qs))
    return {k: {c[:4]: round(float(a[k] if i == 0 else b[k]), 10) for i, c in enumerate(fc)} for k in a}


def execute(store, ticker: str, org: dict, folder, *, family: str | None = None, years: int | None = None, overrides: dict | None = None, rebase: bool = False,
            auto_rebase: bool | None = None, l1: dict | None = None, model=None, variant=None) -> dict:
    """Bản ghi lượt chạy (tính mới, hoặc đọc lại khi đã có cùng đầu vào; `_cached` cho biết). `auto_rebase` None: theo nhóm
    (`auto_rebase_default`); khác mặc định của nhóm thì vào khoá lượt chạy (cờ khác nhau, số như nhau)."""
    family = route(ticker, org["com_type_code"], org["icb_code"], family)
    if auto_rebase is not None and not isinstance(auto_rebase, bool):
        raise Refuse("INVALID_INPUT", [("auto_rebase", "phải là true hoặc false")])
    ar_default = auto_rebase_default(family)
    ar = ar_default if auto_rebase is None else auto_rebase
    root, folder = pathlib.Path(store).resolve(), pathlib.Path(folder).resolve()
    if not folder.is_dir():
        raise Refuse("INPUT_MISSING", [need("dataset_dir", "thư mục dữ liệu không tồn tại")])
    ds = dataset_id(folder, ticker)
    ov = check_overrides(overrides, family, years)
    l1 = l1_overlay.recorded({}) if model is not None and l1 is None else l1_overlay.options(l1)
    key = {"dataset": ds["id"], "engine": engine(), "ticker": ticker, "family": family, "org": {k: str(org[k]) for k in ("com_type_code", "icb_code")}, "years": years or 5, "overrides": ov, "l1": l1, **({"rebase": True} if rebase else {}),
           **({"auto_rebase": ar} if ar != ar_default else {}), **({"variant": variant} if variant else {})}
    run_id = "qmt:" + sha_hex(canonical(key))
    path = root / run_id[4:] / "run.json"
    if path.is_file():
        return {**read(root, run_id), "_cached": True}
    kept = _keep(root, folder, ticker, ds)
    rb = None
    if rebase:
        base = execute(store, ticker, org, kept, family=family, years=years, overrides=overrides, auto_rebase=auto_rebase,
                       l1=l1, model=model, variant=variant)
        sc = next((r for r in base["flags"] if r["code"] in ("SCOPE_SUSPECT", "SCOPE_SUSPECT_KEPT")), None)
        if sc is None:
            raise Refuse("REBASE_NOT_NEEDED", [("rebase", "lượt chạy không có dấu hiệu đổi phạm vi hợp nhất: chạy không kèm rebase")])
        rb = {"first_quarter": sc["quarter"], "base_run": base["run_id"], "overrides": rebase_overrides(base, sc["quarter"])}
        ov = {**rb["overrides"], **ov}
    out = (model(ticker, family, kept, years, ov) if model is not None
           else _compute(ticker, family, kept, years, ov, l1))
    reasons, flags = gate(out, audit(kept, ticker), ov, rb["overrides"] if rb else None, family=family, auto_rebase=ar)
    # lô 8: mã công ty mẹ: lượt là L1 trực tiếp; cách công ty mẹ chỉ để đối chiếu (khối `holding`, cờ HOLDING_CHI_KQKD, không chặn)
    hold = holding_ref(ticker, family, kept, years) if not reasons else None
    if hold is not None:
        flags.append(holding_flag(ticker, hold))
    doc = {"schema": SCHEMA, "run_id": run_id, "key": key, "dataset": ds, "meta": clean(out.meta), "rebase": rb, "usable": not reasons, "model_ok": not reasons,
           "reasons": reasons, "flags": flags, "publishable": bool(out.status.get("publishable")),
           "annual": _grid(out.annual) if out.annual is not None else None, "quarterly": _grid(out.quarterly) if out.quarterly is not None else None,
           "ratios": {k: {"columns": list(v.columns), "rows": [{"ratio": i, "values": [edge(x) for x in r]} for i, r in zip(v.index, v.to_numpy().tolist())]}
                      for k, v in out.ratios.items()},
           "assumptions": [{**{k: r[k] for k in ("assumption_id", "label", "unit", "source", "note")}, **{k: edge(v, r["unit"]) for k, v in r.items() if k[:1].isdigit()}}
                           for r in out.assumptions.to_dict("records")] if out.assumptions is not None else [],
           "one_offs": clean(out.one_offs.to_dict("records")) if out.one_offs is not None else [], "issues": clean(out.issues.to_dict("records")),
           **({"holding": clean(hold)} if hold is not None else {})}
    path.parent.mkdir(parents=True, exist_ok=True)
    data = canonical(doc)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix="run.", suffix=".tmp", delete=False) as stream:
        tmp = pathlib.Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    return {**json.loads(data), "_cached": False}


def read(store, run_id: str) -> dict:
    p = pathlib.Path(store).resolve() / run_id[4:] / "run.json"
    if not run_id.startswith("qmt:") or len(run_id) != 68 or not p.is_file():
        raise Refuse("RUN_NOT_FOUND", [("run_id", "không có lượt này trong kho: gọi op run trước")])
    doc = json.loads(p.read_text(encoding="utf-8"))
    if doc.get("run_id") != run_id or "qmt:" + sha_hex(canonical(doc["key"])) != run_id:
        raise Refuse("RUN_TAMPERED", [("run_id", "bản ghi không còn khớp mã của nó")])
    return doc


def rerun_l1(store, doc, l1):
    """Tính lại từ dữ liệu và giả định của lượt đã lưu, với cấu hình bản vá được truyền vào."""
    key = doc["key"]
    folder = pathlib.Path(store) / "data" / doc["dataset"]["id"].split(":")[1]
    if not folder.is_dir() or dataset_id(folder, key["ticker"])["id"] != key["dataset"]:
        raise Refuse("DATASET_CHANGED", [("run_id", "dữ liệu của lượt này đã mất hoặc đổi")])
    return execute(store, key["ticker"], key["org"], folder, family=key["family"], years=key["years"],
                   overrides=key["overrides"], rebase=bool(key.get("rebase")), auto_rebase=key.get("auto_rebase"), l1=l1)


def explain(store, run_id: str, line: str, period: str) -> dict:
    doc = read(store, run_id)
    if doc["annual"] is None:
        raise Refuse("NO_NUMBERS", [("run_id", "mô hình dừng vì lỗi: lượt này không có số")])
    if line not in {r["line_id"] for r in doc["annual"]["rows"]}:
        raise Refuse("LINE_UNKNOWN", [("line", f"{line!r} không phải dòng của lượt này (view=table liệt kê)")])
    if period not in {c.split(" ")[0] for g in ("annual", "quarterly") for c in doc[g]["columns"] if "T" not in c.split(" ")[0]}:
        raise Refuse("PERIOD_UNKNOWN", [("period", f"{period!r} không phải kỳ của lượt này")])
    k = doc["key"]
    folder = pathlib.Path(store).resolve() / "data" / k["dataset"].split(":")[1]
    if not folder.is_dir() or dataset_id(folder, k["ticker"])["id"] != k["dataset"]:
        raise Refuse("DATASET_CHANGED", [("run_id", "dữ liệu của lượt này đã mất hoặc đổi: gọi op run lại")])
    ov = {**(doc["rebase"]["overrides"] if doc["rebase"] else {}), **k["overrides"]}
    e = _compute(k["ticker"], k["family"], folder, k["years"], ov, l1_overlay.recorded(k)).explain(line, period)
    money = e.get("unit") == "VND"
    return {**{n: clean(v, "VND" if money and n in ("value", "prior_value", "change") else None) for n, v in e.items() if n != "bridge"},
            "bridge": [{"label": b["label"], "kind": b["kind"], "amount": edge(b["amount"], "VND" if money else None)} for b in e["bridge"]]}


# ------------------------------------------------------------------------------------------------------------ các dạng câu trả lời
class Grid:
    """Bảng năm hoặc quý của một lượt, đọc theo mã dòng."""

    def __init__(self, doc: dict, freq: str):
        if doc["annual"] is None:
            raise Refuse("NO_NUMBERS", [("run_id", "mô hình dừng vì lỗi: lượt này không có số")])
        g = doc["annual" if freq == "year" else "quarterly"]
        self.cols, self.rows = g["columns"], {x["line_id"]: x for x in g["rows"]}

    def actual(self) -> list[str]:
        return [c for c in self.cols if c.endswith(" A") and "T" not in c]

    def forecast(self) -> list[str]:
        return [c for c in self.cols if c.endswith(" F")]

    def v(self, line: str, col: str):
        return self.rows[line]["values"][self.cols.index(col)] if line in self.rows and col in self.cols else None


def brief(doc: dict) -> dict:
    k = doc["key"]
    out = {"ticker": k["ticker"], "run_id": doc["run_id"], "family": k["family"], "model": doc["meta"]["model_version"], "data_to": doc["meta"]["last_reported_quarter"],
           "usable": doc["usable"], "model_ok": doc["model_ok"], "reasons": [r["text"] for r in doc["reasons"]], "flags": [f"{x['code']}: {x['text']}" for x in doc["flags"]],
           "publishable": doc["publishable"], "disclaimer": doc["meta"]["disclaimer"]}
    if doc["annual"] is None:
        out["errors"] = [i["message"][:160] for i in doc["issues"] if i["severity"] == "error"][:3]
        return out
    g, q = Grid(doc, "year"), Grid(doc, "quarter")
    act, fc = g.actual()[-1], g.forecast()[:settings.BRIEF_YEARS]
    use = [act, *fc]
    out["unit"], out["cols"] = "tỷ đồng", [x.replace(" ", "") for x in use]
    out["rows"] = {ln: [bn(g.v(ln, x)) for x in use] for ln in settings.KEY_LINES[k["family"]] if ln in g.rows}
    h = settings.HEADLINE
    if q.forecast():
        out["next_quarter"] = {"period": q.forecast()[0].replace(" ", ""), h: bn(q.v(h, q.forecast()[0]))}
    f, prev = g.v(h, fc[0]), g.v(h, act)
    if f is not None:
        gr = float(f) / float(prev) - 1 if prev is not None and float(prev) > 0 else None
        out["text"] = f"{g.rows[h]['label']} {fc[0][:4]} dự phóng {vi(float(f))} tỷ đồng" + (f" ({'+' if gr >= 0 else '−'}{vi(abs(gr) * 100, 1)}% so với {act[:4]})" if gr is not None else "")
    return out


def thesis(doc: dict) -> dict:
    """Số làm bằng chứng cho luận điểm: quý gần nhất, so cùng kỳ, dự phóng hai năm, tỷ trọng lãi liên kết trên LNTT. Không viết lời."""
    g, q = Grid(doc, "year"), Grid(doc, "quarter")
    h = settings.HEADLINE
    act_q = q.actual()[-1]
    same = next((c for c in q.actual() if c == f"{int(act_q[:4]) - 1}{act_q[4:]}"), None)
    yoy = float(q.v(h, act_q)) / float(q.v(h, same)) - 1 if same and q.v(h, same) and float(q.v(h, same)) > 0 else None
    jv, pbt = q.v("jv_associates", act_q), q.v("pbt", act_q)
    share = float(jv) / float(pbt) if jv is not None and pbt is not None and float(pbt) > 0 else None
    return {"ticker": doc["key"]["ticker"], "run_id": doc["run_id"], "usable": doc["usable"], "model_ok": doc["model_ok"], "reasons": [r["text"] for r in doc["reasons"]],
            "flags": [f"{x['code']}: {x['text']}" for x in doc["flags"]],
            "latest_quarter": {"period": act_q[:-2], h: bn(q.v(h, act_q)), "yoy": None if yoy is None else round(yoy, 4)},
            "forecast": {c[:4]: {h: bn(g.v(h, c)), **{ln: bn(g.v(ln, c)) for ln in settings.KEY_LINES[doc["key"]["family"]][:2]}} for c in g.forecast()[:2]},
            "associates_share_of_pbt": None if share is None else round(share, 4), "one_offs": len(doc["one_offs"])}


def table(doc: dict, freq: str = "year") -> dict:
    g = Grid(doc, freq)
    return {"run_id": doc["run_id"], "unit": "tỷ đồng", "cols": [c.replace(" ", "") for c in g.cols], "rows": [{"id": i, "label": r["label"], "v": r["values"]} for i, r in g.rows.items()]}


def view(doc: dict, name: str, freq: str = "year") -> dict:
    if name == "brief":
        return brief(doc)
    if name == "thesis":
        return thesis(doc)
    if name == "table":
        return table(doc, freq)
    if name == "issues":
        return {"run_id": doc["run_id"], "issues": doc["issues"]}
    if name in ("assumptions", "one_offs", "ratios"):
        return {"run_id": doc["run_id"], name: doc[name]}
    raise Refuse("INVALID_INPUT", [("view", f"{name!r}: chọn một trong {', '.join(VIEWS)}")])


def run(inp: dict) -> dict:
    """Điểm vào: một đối tượng JSON vào, một đối tượng JSON ra. Lỗi đầu vào -> {"status": "refused", "code", "missing"}."""
    try:
        op = inp.get("op", "run")
        if op == "assumptions":
            return {"status": "ok", "result": {"family": inp["family"], "cols": ["id", "label", "unit", "min", "max"], "rows": [[a["assumption_id"], a["label"], a["unit"], a["valid_min"], a["valid_max"]] for a in service.assumption_catalog(inp["family"])]}}
        miss = [need(n, f"op {op} cần trường này") for n in {"run": ("ticker", "com_type_code", "icb_code", "dataset_dir", "store"), "view": ("run_id", "store"), "explain": ("run_id", "store", "line", "period")}.get(op, ()) if inp.get(n) in (None, "")]
        if miss:
            raise Refuse("INPUT_MISSING", miss)
        if op == "run":
            d = execute(inp["store"], inp["ticker"].upper(), inp, inp["dataset_dir"], family=inp.get("family"), years=inp.get("years"), overrides=inp.get("overrides"), rebase=bool(inp.get("rebase")),
                        auto_rebase=inp.get("auto_rebase"), l1=inp.get("l1"))
            return {"status": "ok", "cached": d["_cached"], "result": view(d, inp.get("view", "brief"), inp.get("freq", "year"))}
        if op == "view":
            return {"status": "ok", "result": view(read(inp["store"], inp["run_id"]), inp.get("view", "brief"), inp.get("freq", "year"))}
        if op == "explain":
            return {"status": "ok", "result": explain(inp["store"], inp["run_id"], inp["line"], inp["period"])}
        raise Refuse("INVALID_INPUT", [("op", f"{op!r}: run | view | explain | assumptions")])
    except Refuse as e:
        return {"status": "refused", "code": e.code, "missing": [{"field": a, "why": w} for a, w in e.missing]}
    except Fail as e:
        return {"status": "error", "code": e.code, "detail": e.detail}
    except KeyError as e:
        return {"status": "refused", "code": "INPUT_MISSING", "missing": [{"field": str(e.args[0]), "why": "thiếu trường"}]}
