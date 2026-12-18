"""Công ty mẹ có công ty con niêm yết (holding v1.0, owner 2026-12-03; spec docs/thiet_ke_cong_ty_me.md).

Dự phóng hợp nhất (bước 1: chỉ kết quả kinh doanh) = Σ mô hình L1 của công ty con có dữ liệu + phần còn lại R.
R = công ty mẹ − Σ công ty con theo từng quý, từng dòng KQKD (dòng LNST mẹ / KKS tính theo tỷ lệ sở hữu); dự phóng R =
bình quân `window_quarters` quý thực tế gần nhất. Công ty con thiếu dữ liệu, không chạy được hoặc lệch quý công bố thì nằm
trong R (công bố trong meta và thông tin HOLD-EXCL-01). Cấu hình: config/holdings.json.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache

import pandas as pd

from quick_model.engine.forecast import DEFAULT_ANNUAL_HORIZON, default_origin, lines_for
from quick_model.engine.validation import Issue
from quick_model.families.base import forecast_periods
from quick_model.paths import CONFIG_DIR
from quick_model.periods import FREQ_ANNUAL, FREQ_QUARTER, fiscal_year

HOLDING_VERSION = "1.0"
PARENT, MINORITY = "npat_parent", "npat_minority"
ISSUE_COLUMNS = ["severity", "code", "block", "target", "period", "message"]
ONE_OFF_COLUMNS = ["line", "quarter", "amount", "rule", "description"]


@dataclass(frozen=True)
class Subsidiary:
    ticker: str
    family: str
    share: float  # tỷ lệ sở hữu (lợi ích kinh tế) của công ty mẹ
    as_of: str = ""
    source: str = ""


@dataclass(frozen=True)
class HoldingSpec:
    ticker: str
    family: str
    window_quarters: int
    subsidiaries: tuple[Subsidiary, ...]


@lru_cache(maxsize=1)
def _config() -> dict:
    path = CONFIG_DIR / "holdings.json"
    return json.loads(path.read_text(encoding="utf-8")).get("holdings", {}) if path.is_file() else {}


def holding_spec(ticker: str) -> HoldingSpec | None:
    c = _config().get(str(ticker).upper())
    if c is None:
        return None
    subs = tuple(Subsidiary(s["ticker"].upper(), s["family"], float(s["share"]), s.get("as_of", ""), s.get("source", ""))
                 for s in c["subsidiaries"])
    bad = [s.ticker for s in subs if not 0.0 < s.share <= 1.0]
    if bad:
        raise ValueError(f"holdings.json {ticker}: tỷ lệ sở hữu ngoài (0; 1] cho {bad}")
    return HoldingSpec(str(ticker).upper(), c["family"], int(c.get("residual", {}).get("window_quarters", 8)), subs)


def holding_tickers() -> list[str]:
    return sorted(_config())


def adjusted(line: str, values: pd.Series | float, parent: pd.Series | float, share: float):
    """Phần của công ty con trong số hợp nhất: dòng toàn bộ 100%; LNST mẹ = s × LNST mẹ con; KKS = KKS con + (1 − s) ×
    LNST mẹ con."""
    if line == PARENT:
        return share * parent
    if line == MINORITY:
        return values + (1.0 - share) * parent
    return values


@dataclass
class HoldingOutput:
    """Như service.ForecastOutput (meta, status, annual, quarterly, ratios, assumptions, issues, one_offs, to_dict) cộng
    thành phần: components {mã con: ForecastOutput}, residual (R thực tế + dự phóng), contributions (đóng góp từng ô)."""
    meta: dict
    status: dict
    annual: pd.DataFrame | None = None
    quarterly: pd.DataFrame | None = None
    ratios: dict = field(default_factory=dict)
    assumptions: pd.DataFrame | None = None
    issues: pd.DataFrame | None = None
    one_offs: pd.DataFrame | None = None
    components: dict = field(default_factory=dict, repr=False)
    residual: pd.DataFrame | None = field(default=None, repr=False)
    contributions: dict = field(default_factory=dict, repr=False)  # (dòng, kỳ) -> {mã con | "residual": số}
    _history: object = field(default=None, repr=False)
    _result: object = field(default=None, repr=False)  # không có ForecastResult: hợp nhất không chạy engine riêng

    def explain(self, line: str, period: str) -> dict:
        from quick_model.service import ServiceError, _num
        parts = self.contributions.get((line, str(period)))
        if parts is None:
            raise ServiceError(f"Holding: chỉ giải thích ô dự phóng KQKD; không có ({line!r}, {period!r})")
        label = dict(zip(self.quarterly.line_id, self.quarterly.label)).get(line, line)
        shares = {s["ticker"]: s["share"] for s in self.meta["holding"]["subsidiaries"]}
        bridge = []
        for k, v in parts.items():
            if k == "residual":
                bridge.append({"label": f"Phần còn lại (bình quân {self.meta['holding']['window_quarters']} quý)",
                               "amount": _num(v), "kind": "residual"})
            elif k not in shares:  # quý đã công bố của năm hiện hành: số thực tế hợp nhất
                bridge.append({"label": k, "amount": _num(v), "kind": "actual"})
            else:
                how = (f" × {shares[k]:.2%}" if line == PARENT else
                       f" + (1 − {shares[k]:.2%}) × LNST mẹ" if line == MINORITY else "")
                bridge.append({"label": f"{k} (mô hình L1 của {k}{how})", "amount": _num(v), "kind": "subsidiary"})
        return {"line": line, "label": label, "period": str(period), "value": _num(sum(parts.values())), "unit": "VND",
                "headline": f"{label} = Σ công ty con + phần còn lại", "formula": "Σᵢ phần của công ty con i + R̂",
                "compare_period": None, "prior_value": None, "change": None, "drivers": [], "bridge": bridge,
                "notes": ["Holding v1.0: công ty con chạy L1 của chính nó; phần còn lại = công ty mẹ − Σ công ty con, dự "
                          "phóng bằng bình quân các quý gần nhất."]}

    def to_dict(self) -> dict:
        from quick_model.service import ForecastOutput
        out = ForecastOutput.to_dict(self)
        out["components"] = {t: {"meta": o.meta, "status": o.status} for t, o in self.components.items()}
        return out


def _frames_for(ticker: str, frames: dict | None, sub_frames: dict | None) -> dict | None:
    if sub_frames and ticker in sub_frames:
        return sub_frames[ticker]
    return frames


def _quarter_history(out, lines: list[str], periods: list[str]) -> pd.DataFrame:
    from quick_model.presentation import _history_values, _quarter_source
    return _history_values(_quarter_source(out._history), lines, periods, out._result.template_id)


def _sub_values(out, lines: list[str], col: str) -> pd.Series:
    t = out.quarterly if col.split()[0].count("Q") else out.annual
    return t.set_index("line_id")[col].reindex(lines).astype(float).fillna(0.0)  # dòng con không báo cáo = 0


def forecast_holding(spec: HoldingSpec, *, frames: dict | None = None, sub_frames: dict | None = None,
                     folder=None, years: int | None = None, requested: str | None = None) -> HoldingOutput:
    from quick_model import service as S
    from quick_model.presentation import _history_values, history_window, period_source
    tid = spec.family
    h = S._load(spec.ticker, spec.family, frames, folder)
    origin = default_origin(h, FREQ_ANNUAL)
    if origin is None:
        raise S.ServiceError(f"{spec.ticker}: chưa có báo cáo cả năm để làm năm gốc")
    quarters = list(h.periods_by(FREQ_QUARTER))
    last_q = quarters[-1] if quarters else None
    horizon = years or DEFAULT_ANNUAL_HORIZON
    periods = forecast_periods(origin, horizon)
    is_lines = [l for l in lines_for(tid) if l.statement == "IS"]
    lines = [l.line_id for l in is_lines]
    win = spec.window_quarters
    hq = quarters[-win:]
    issues: list[Issue] = []
    included, excluded, comps = [], [], {}
    if len(hq) < win:
        excluded = [{"ticker": s.ticker, "reason": f"công ty mẹ chỉ có {len(hq)} quý < {win} quý"} for s in spec.subsidiaries]
    else:
        for sub in spec.subsidiaries:
            reason, out = None, None
            src = _frames_for(sub.ticker, frames, sub_frames)
            try:
                out = S.forecast(sub.ticker, sub.family, frames=src, folder=None if src is not None else folder,
                                 years=horizon, holding=False)
            except S.ServiceError as e:
                reason = f"không có dữ liệu / không chạy được: {e}"
            if reason is None and not out.status.get("usable"):
                reason = "mô hình L1 có lỗi chặn"
            elif reason is None and (out.meta["last_reported_quarter"] != last_q or out.meta["origin_year"] != origin):
                reason = (f"quý công bố mới nhất {out.meta['last_reported_quarter']} / năm gốc {out.meta['origin_year']} "
                          f"khác công ty mẹ {last_q} / {origin}")
            if reason is None:
                sh = _quarter_history(out, lines, hq)
                if sh.loc["net_revenue"].isna().any():
                    reason = f"thiếu số thực tế trong {win} quý {hq[0]}–{hq[-1]}"
            if reason is not None:
                excluded.append({"ticker": sub.ticker, "reason": reason})
                continue
            included.append(sub)
            comps[sub.ticker] = out
    for e in excluded:
        issues.append(Issue("info", "HOLD-EXCL-01", None, e["ticker"], None,
                            f"{spec.ticker}: không trừ {e['ticker']} ({e['reason']}); nằm trong phần còn lại."))
    if not included:
        out = S.forecast(spec.ticker, requested or spec.family, frames=frames, folder=folder, years=years, holding=False)
        out.meta["holding"] = {"version": HOLDING_VERSION, "subsidiaries": [], "excluded": excluded,
                               "window_quarters": win, "applied": False}
        extra = issues + [Issue("warning", "HOLD-NONE-01", None, None, None,
                                f"{spec.ticker}: không công ty con nào đủ điều kiện trừ; chạy L1 trực tiếp.")]
        out.issues = pd.concat([out.issues, pd.DataFrame([i.__dict__ for i in extra], columns=ISSUE_COLUMNS)],
                               ignore_index=True)
        return out

    # phần còn lại R (thực tế, cửa sổ hq) và dự phóng R̂ = bình quân
    P = _history_values(period_source(h, FREQ_QUARTER), lines, hq, tid).astype(float)
    R = P.copy()
    for sub in included:
        sh = _quarter_history(comps[sub.ticker], lines, hq).astype(float).fillna(0.0)
        for l in lines:
            R.loc[l] = R.loc[l] - adjusted(l, sh.loc[l], sh.loc[PARENT], sub.share)
    r_hat = R.mean(axis=1, skipna=True).where(R.notna().any(axis=1))

    first = next(iter(comps.values()))
    fq = list(first.meta["forecast_quarters"] or [])
    contrib: dict = {}

    def combine(col: str, n_resid: float) -> pd.Series:
        tot = pd.Series(0.0, index=lines)
        for sub in included:
            v = _sub_values(comps[sub.ticker], lines, col)
            part = pd.Series({l: adjusted(l, v[l], v[PARENT], sub.share) for l in lines})
            tot = tot + part
            for l in lines:
                contrib.setdefault((l, col.split()[0]), {})[sub.ticker] = float(part[l])
        res = r_hat * n_resid
        for l in lines:
            contrib.setdefault((l, col.split()[0]), {})["residual"] = float(res[l]) if pd.notna(res[l]) else float("nan")
        return tot + res

    qF = {q: combine(f"{q} F", 1.0) for q in fq}
    qsrc = _history_values(period_source(h, FREQ_QUARTER), lines, quarters, tid).astype(float)

    def quarter_value(q: str) -> pd.Series | None:
        if q in qF:
            return qF[q]
        return qsrc[q] if q in qsrc.columns else None

    yF = {}
    for y in periods:
        qs = [f"{y}Q{i}" for i in range(1, 5)]
        if any(q in qF for q in qs):
            vals = [quarter_value(q) for q in qs]
            if any(v is None for v in vals):
                raise S.ServiceError(f"{spec.ticker}: thiếu quý thực tế của năm {y}")
            yF[y] = sum(vals)
            parts: dict = {}
            for q in qs:
                for l in lines:
                    got = contrib.get((l, q)) if q in qF else {"công ty mẹ (thực tế)": float(qsrc.loc[l, q])}
                    for k, v in got.items():
                        parts.setdefault(l, {})[k] = parts.setdefault(l, {}).get(k, 0.0) + v
            for l in lines:
                contrib[(l, y)] = parts[l]
        else:
            yF[y] = combine(f"{y} F", 4.0)

    labels = {l.line_id: l.label_vn for l in is_lines}
    units = {l.line_id: l.unit for l in is_lines}

    def frame(cols: dict) -> pd.DataFrame:
        head = pd.DataFrame({"line_id": lines, "label": [labels[l] for l in lines], "statement": "IS",
                             "unit": [units[l] for l in lines]}, index=lines)
        return pd.concat([head, pd.DataFrame(cols, index=lines)], axis=1).reset_index(drop=True)

    qcols = {f"{q} A": qsrc[q] for q in quarters[-8:]}
    qcols.update({f"{q} F": v for q, v in qF.items()})
    ah = history_window(h, origin, 5)
    asrc = _history_values(period_source(h, FREQ_ANNUAL), lines, ah, tid).astype(float)
    acols = {f"{p} A": asrc[p] for p in ah}
    pub = [q for q in quarters if str(fiscal_year(q)) == periods[0]]
    if pub:
        acols[f"{3 * len(pub)}T{periods[0]} A"] = qsrc[pub].sum(axis=1)
    acols.update({f"{y} F": v for y, v in yF.items()})

    resid = pd.concat([R.rename(columns=lambda c: f"{c} A"),
                       pd.DataFrame({f"{q} F": r_hat for q in fq}),
                       pd.DataFrame({f"{y} F": r_hat * 4 for y in periods if y not in {str(fiscal_year(q)) for q in fq}})],
                      axis=1)
    subs_meta = [{"ticker": s.ticker, "family": s.family, "share": s.share, "as_of": s.as_of, "source": s.source,
                  "model_version": comps[s.ticker].meta["model_version"], "requested_family": s.family,
                  "run_family": comps[s.ticker].meta["family"]} for s in included]
    issues.insert(0, Issue("info", "HOLD-01", None, None, None,
                           f"{spec.ticker}: holding v{HOLDING_VERSION} = Σ L1 công ty con ("
                           + ", ".join(f"{s.ticker} {s.share:.2%}" for s in included)
                           + f") + phần còn lại bình quân {win} quý; chỉ KQKD."))
    for t, o in comps.items():
        n_err = int(o.status.get("errors", 0))
        if n_err:
            issues.append(Issue("warning", "HOLD-SUB-01", None, t, None, f"{t}: mô hình công ty con có {n_err} lỗi."))
    flags = ["holding_is_only"] + [f"{t}:{f}" for t, o in comps.items() for f in o.status.get("flags", [])]
    status = {"ok": all(o.status.get("ok") for o in comps.values()), "usable": True, "publishable": False,
              "errors": 0, "warnings": sum(i.severity == "warning" for i in issues), "flags": flags}
    meta = {"ticker": spec.ticker, "family": spec.family, "requested_family": requested or spec.family,
            "method": "holding", "model_version": S.MODEL_VERSION, "origin_year": origin, "last_reported_quarter": last_q,
            "forecast_years": periods, "forecast_quarters": fq, "overrides": [], "statements": ["IS"],
            "disclaimer": S.DISCLAIMER,
            "holding": {"version": HOLDING_VERSION, "applied": True, "subsidiaries": subs_meta, "excluded": excluded,
                        "window_quarters": win, "residual_quarters": hq}}
    arows = [{"assumption_id": f"holding_share_{s.ticker}", "label": f"Tỷ lệ sở hữu {s.ticker}", "unit": "ratio",
              "source": "analyst", "note": f"Nguồn {s.source or 'chưa ghi'} ngày {s.as_of or 'chưa ghi'}; áp cho cả lịch sử.",
              **{p: s.share for p in periods}} for s in included]
    arows.append({"assumption_id": "holding_residual_window", "label": "Số quý bình quân của phần còn lại",
                  "unit": "quarters", "source": "explicit_policy", "note": "config/holdings.json",
                  **{p: float(win) for p in periods}})
    return HoldingOutput(meta, status, annual=frame(acols), quarterly=frame(qcols), assumptions=pd.DataFrame(arows),
                         issues=pd.DataFrame([i.__dict__ for i in issues], columns=ISSUE_COLUMNS),
                         one_offs=pd.DataFrame(columns=ONE_OFF_COLUMNS), components=comps, residual=resid,
                         contributions=contrib, _history=h)
