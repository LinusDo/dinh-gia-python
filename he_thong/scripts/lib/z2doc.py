"""Bài Z2 (SPEC-07, vai `z2.document.role` của flow.json): dựng bằng code, không gọi mô hình, từ lượt L1 đã chốt của job.

Số đọc lại: bảng năm và tỷ số của lượt L1 (`quick_model_forecast` op `view` `table`, `ratios`), EPS, BVPS, phương pháp và FA3 của
định giá L1 (`drafts/<sid>/z2.quick_model.json`), giá 12 tháng trường hợp 3 của ZT-27, giá đóng cửa và cổ tức của bundle. Phép tính
của bài (tăng trưởng, tỷ trọng, bình quân, P/E và P/B tại giá ngày chốt, upside, tổng lợi suất, nhãn) là phép chia trên các số đó.
Dạng ti-data là hợp đồng với node F2: `hop-dong/z2-ti-data.md`. Cùng đầu vào cho cùng bài và cùng `doc_id`.

Nhánh ztools (bất động sản, khu công nghiệp… mà mô hình L1 từ chối, 01/12/2026): khi ZT-95 forecast.flow xong và khoá FA hiệu lực có
giá 12 tháng, `after_lock` dựng bài Z2 cùng khuôn, cùng id ti-data và cùng `summary` từ `forecast_run.json` của lượt (dự phóng năm và
FA3), bản ghi lượt trong kho dự phóng (`stores/fstore/runs/<run>/run.json`: dòng BCTC năm thực hiện và dự phóng), khoá FA (`fa_lock`)
và tệp target_price.json của khoá (giá 12 tháng, mục tiêu kỹ thuật, tỷ trọng); dòng theo họ ở `flow.json` → `z2.document.families`
(`ztools_<mô hình>`). Giá 12 tháng và giá trị FA3 của khoá cũng ghi vào trạng thái Z2 (`price_12m`, `value`) như nhánh L1.

Nhánh định giá không dự phóng (02/12/2026, lô 38, lib/khong_du_phong.py; engine `khong_du_phong`): bài cùng khuôn, cùng id ti-data
(KdpInputs): bảng năm là BCTC năm đã công bố của bundle (năm thực hiện), năm dự phóng để trống với lý do; phương pháp `pb_cong_bo_p50`
(P/B trung vị 5 năm × BVPS theo P/B của FIIN), cờ KHONG_DU_PHONG ghi lý do (L1 không hỗ trợ họ này, ztools không cho giá trị).

Nhãn theo điểm và cờ thị trường (lô 38, PROVISIONAL; lib/nhan_diem.py, lib/co_thi_truong.py): khi trạng thái Z2 có `nhan_theo_diem` (đo ở
op start) thì nhãn rec.label theo điểm = tổng lợi suất + beta × độ rẻ tương đối so với rổ 100 mã (giá mục tiêu không đổi), bài in một dòng
mô tả và các số đo (nguồn S5: số của rổ), cờ NHAN_NGUOC_PHIA_GIA khi nhãn ngược phía giá mục tiêu; có `co_thi_truong` thì bài in một dòng
về cờ (chỉ hiển thị). Job trước lô 38 (không có hai khoá) giữ bài như cũ.
"""
import csv
import hashlib
import json
import os
import re
from decimal import ROUND_HALF_UP, Decimal

from lib import chu_noi_bo, co_thi_truong, config, demo_trong_so, job, label, nhan_diem, phu_thi_truong, qm, sac_thai
from lib import khong_du_phong as kdp
from lib.gate import body_sha256, check
from lib.packedit import tidata_text
from lib.roles import FLOW, ROLES, spec
from lib.store import publish

DOC = FLOW["z2"]["document"]
ROLE = DOC["role"]  # bài Dự phóng (vai du-phong)
ROLE_DG = DOC.get("role_dinh_gia") or "dinh-gia"  # bài Định giá (lô 39)
# Chữ chung của bài Dự phóng và bài Định giá (lô 39, 02/12/2026, PROVISIONAL).
TEXT_DP = {
    "ve_dinh_gia": "Bài này chỉ có phần dự phóng; giá trị, giá mục tiêu 12 tháng và nhãn ở bài Định giá của cùng lần chạy.",
    "eps_note": "EPS, BVPS và bội số tại giá ngày chốt ở bài Định giá (công cụ định giá). Ô — là số chưa có.",
    "limits": "Dự phóng của mô hình L1 là luật tạm, chưa phải công thức cuối cùng Phòng Phân tích chốt; sai số điển hình của lợi nhuận "
              "cả năm ghi ở bài Định giá [S2].",
}
TEXT_DG = {"khong_nhan_dinh": "Không có nhận định riêng của AI cho lần chạy này."}
UNIT_WORD = {"vnd": " đồng", "bn_vnd": " tỷ đồng", "%": "%", "x": " lần"}
# Tên phương pháp định giá in trong bài (L1: pe, pb, pb_roe, residual_income; ZT-95 có thêm các phương pháp của forecast.valuation).
METHOD_NAMES = {"pe": "P/E", "pb": "P/B", "pb_roe": "P/B theo ROE", "residual_income": "Thu nhập thặng dư",
                "dcf_fcff": "Chiết khấu dòng tiền tự do của doanh nghiệp", "dcf_fcfe": "Chiết khấu dòng tiền tự do của cổ đông",
                "ddm": "Chiết khấu cổ tức", "ev_ebitda": "EV/EBITDA", "sotp": "Tổng giá trị từng phần", "nav": "Giá trị tài sản ròng",
                kdp.PP: kdp.TEN}
# Bội số và cơ sở 12 tháng tới của một phương pháp ZT-95 (khoá `inputs` của fa3.methods[] trong forecast_run.json).
ZT_MULTIPLE = ("target_pe", "target_pb", "pb_justified", "target_ev_ebitda")
ZT_BASE = ("eps_forward", "bvps_forward", "ebitda_forward")


def show(value, decimals):
    """Số theo dạng nhà của ti.research_md@1: `.` nhóm nghìn, `,` thập phân, làm tròn nửa lên (như ZT-71 house.show)."""
    d = Decimal(repr(float(value)))
    q = d.quantize(Decimal(1).scaleb(-decimals) if decimals else Decimal(1), rounding=ROUND_HALF_UP)
    if q == 0:
        q = abs(q)
    whole, _, frac = format(abs(q), "f").partition(".")
    groups = []
    while len(whole) > 3:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    groups.insert(0, whole)
    return ("-" if q < 0 else "") + ".".join(groups) + ("," + frac if decimals else "")


def decimals_of(unit, value):
    """Số chữ số thập phân khi in: đồng 0, tỷ đồng 0 trong bảng, lần 2, % 2 khi dưới 10 điểm, else 1."""
    if unit == "%":
        return 2 if value is not None and abs(value) < 10 else 1
    return {"vnd": 0, "bn_vnd": 0, "x": 2}.get(unit, 2)


def cell(value, unit, decimals=None):
    return "—" if value is None else show(value, decimals_of(unit, value) if decimals is None else decimals)


def row_cells(values, unit):
    """Ô của một dòng bảng cùng số thập phân: % in 2 chữ khi mọi giá trị dưới 10 điểm, else 1."""
    known = [abs(v) for v in values if v is not None]
    dec = (2 if known and max(known) < 10 else 1) if unit == "%" else None
    return [cell(v, unit, dec) for v in values]


def full(value, unit):
    return show(value, decimals_of(unit, value)) + UNIT_WORD.get(unit, "")


def _f(v):
    return None if v in (None, "") else float(v)


def _ho(family):
    """Luật bài của họ trong flow.json z2.document.families; họ có `giong` (vd real_estate giống nonfinancial, khong_du_phong giống
    ztools_nonfin) lấy luật của họ đó, khoá riêng đè lên."""
    fam = DOC["families"][family]
    return ({**DOC["families"][fam["giong"]], **{k: v for k, v in fam.items() if k not in ("giong", "_doc")}} if fam.get("giong") else fam)


DONG_CO_TUC = {"cash", "equity_parent", "total_assets", "total_resources"}
DONG_VAY_BU = {"cash", "total_assets", "total_resources", "total_debt"}
GHI_CHU_CO_PHIEU = "EPS và BVPS các năm đã công bố tính trên số cổ phiếu hiện tại."
EPS_TOI = re.compile(r"\bEPS\s+(?:12 tháng tới|tới)\b", re.I)
EPS_TANG_GIAM = re.compile(r"\b(?:tăng|giảm)\b", re.I)
EPS_KY_SO_SANH = re.compile(r"\bso với\s+(?:EPS\s+)?(?:\d+\s+(?:quý|tháng)|\d{4}[AF]?\b|bốn quý|năm|quý|cùng kỳ)", re.I)


def ly_do_co_ky_eps(reason):
    """Bổ sung kỳ so sánh của số tăng trưởng EPS 12 tháng tới trong lý do đã chọn."""
    sentences = re.split(r"(?<=[.!?])\s+", reason)
    for i, sentence in enumerate(sentences):
        eps = EPS_TOI.search(sentence)
        if not eps or EPS_KY_SO_SANH.search(sentence[eps.start():]):
            continue
        pct = re.search(r"[+−-]?\d+(?:[.,]\d+)?\s*%", sentence[eps.end():])
        if pct is None:
            continue
        end = eps.end() + pct.end()
        if EPS_TANG_GIAM.search(sentence[:end]):
            sentences[i] = sentence[:end] + " so với 4 quý gần nhất đã công bố" + sentence[end:]
    return " ".join(sentences)


def _sau_co_tuc(snap, doc, rows, shares, dps):
    out = {}
    for year, cash in qm.dividend_adjustments(snap, doc, shares, dps).items():
        period = f"{year}F"
        vals = {ident: rows.get(ident, {}).get(period) for ident in DONG_CO_TUC}
        if any(vals[k] is None for k in ("cash", "equity_parent", "total_assets")):
            continue
        if doc["key"]["family"] == "bank":
            resources = vals["total_resources"]
            if resources is None or abs(vals["total_assets"] - resources) > 0.0001:
                continue
        out[year] = cash
    return out


def _vay_bu_tien(rows, periods, sau_co_tuc):
    """Số vay ngắn hạn giả định tại cuối từng năm để bù tiền âm trong bảng in."""
    cash = rows.get("cash", {})
    return {int(p[:4]): sau_co_tuc.get(int(p[:4]), 0) - cash[p] for p in periods
            if p.endswith("F") and cash.get(p) is not None and cash[p] < sau_co_tuc.get(int(p[:4]), 0)}


def _co_du_phong_bang(doc, rows, sau_co_tuc, shares, dps, vay_bu=None):
    """Các lưu ý về bảng dự phóng, dùng cùng dạng cờ của mô hình."""
    tool = qm.tools()["forecast"]
    q = tool.Grid(doc, "quarter")
    latest = q.actual()[-1] if q.actual() else None
    quarter = f"{latest[4:6]}/{latest[:4]}" if latest else None
    forecasts = tool.Grid(doc, "year").forecast()
    periods = [(int(p[:4]), p.replace(" ", "")) for p in forecasts]
    flags, texts = [], tool.settings.GATE["flag_texts"]

    def add(code, **values):
        flags.append({"code": code, "text": texts[code].format(**values)})

    def annual(ident, period):
        return rows.get(ident, {}).get(period)

    if vay_bu is None:
        vay_bu = _vay_bu_tien(rows, [p for _, p in periods], sau_co_tuc)
    if vay_bu:
        amounts = ", ".join(f"{show(v, 1)} tỷ đồng năm {y}F" for y, v in vay_bu.items())
        add("FORECAST_CASH_NEGATIVE", periods=amounts)
        large = []
        for y, v in vay_bu.items():
            gross = annual("total_assets", f"{y}F")
            if gross is not None:
                total = gross - sau_co_tuc.get(y, 0)
                if total > 0 and v / total > 0.10:
                    large.append(f"{y}F ({show(v / total * 100, 1)}%)")
        if large:
            add("FORECAST_CASH_FUNDING_HIGH", periods=", ".join(large))
    if dps and periods and not shares:
        add("FORECAST_DIVIDEND_UNCHECKED")
    debt = _f(q.v("total_debt", latest))
    same_debt = [p for _, p in periods if debt and annual("total_debt", p) is not None
                 and abs(annual("total_debt", p) - debt) < 0.0001]
    if same_debt:
        add("FORECAST_DEBT_FLAT", periods=", ".join(same_debt), quarter=quarter)
    if doc["key"]["family"] != "bank":
        return flags
    if dps and shares and any(y not in sau_co_tuc for y, _ in periods):
        add("BANK_DIVIDEND_BALANCE")
    if latest:
        low = []
        for ident, label in (("gross_loans", "dư nợ cho vay"), ("customer_deposits", "tiền gửi khách hàng"),
                             ("total_assets", "tổng tài sản"), ("equity_parent", "vốn chủ sở hữu")):
            prior = _f(q.v(ident, latest))
            for _, p in periods:
                v = annual(ident, p)
                if prior and prior > 0 and v is not None and v < prior * 0.95:
                    low.append(f"{label} {p} thấp hơn {show((1 - v / prior) * 100, 1)}%")
        if low:
            add("BANK_FORECAST_LOW_BALANCE", detail=", ".join(low), quarter=quarter)
    for y, _ in periods:
        p3, p4 = f"{y}Q3", f"{y}Q4"
        a = _f(q.v("nii", f"{p3} A"))
        if a is None:
            a = _f(q.v("nii", f"{p3} F"))
        b = _f(q.v("nii", f"{p4} F"))
        if a and b is not None and abs(b - a) > 0.20 * abs(a):
            add("BANK_FORECAST_NII_JUMP", q4=f"Q4/{y}", q3=f"Q3/{y}", direction="tăng" if b > a else "giảm",
                pct=show(abs(b - a) / abs(a) * 100, 1))
            break
    return flags


class Inputs:
    """Mọi số bài Z2 cần, đọc một lần từ job."""

    def __init__(self, snap, state, gia=True):
        z2 = state.get("z2") or {}
        l1 = z2.get("engine") == "quick_model" or (not gia and kdp.co_du_phong_l1(z2))  # l1-v273: bất động sản định giá không dự phóng
        if not l1 or not z2.get("run_id") or (gia and z2.get("status") != "done"):
            raise ValueError(f"bài {'Định giá' if gia else 'Dự phóng'} chỉ dựng khi lượt L1 đã "
                             f"{'định giá xong' if gia else 'dự phóng xong'} (hiện: {z2.get('engine')}, {z2.get('status')})")
        self.snap, self.state, self.z2 = snap, state, z2
        self.run_id = z2["run_id"]
        self.family = z2["family"]
        if self.family not in DOC["families"]:
            raise ValueError(f"flow.json z2.document không có họ {self.family}")
        self.fam = _ho(self.family)
        table = qm.view(snap, self.run_id, "table")
        self.cols = table["cols"]
        self.rows = {r["id"]: {c: _f(v) for c, v in zip(self.cols, r["v"])} for r in table["rows"]}
        self.line_label = {r["id"]: r["label"] for r in table["rows"]}
        annual = qm.view(snap, self.run_id, "ratios")["ratios"]["annual"]
        rcols = [c.replace(" ", "") for c in annual["columns"]]
        self.ratios = {r["ratio"]: {c: _f(v) for c, v in zip(rcols, r["values"])} for r in annual["rows"]}
        if not gia:  # lô 39, bài Dự phóng: chưa có lựa chọn định giá; cờ là cờ của lượt dự phóng
            self.value = {"flags": list(co_du_phong(z2)), "methods": []}
            try:
                basis, _ = qm.share_basis(state, snap["data_as_of"])
            except (OSError, ValueError):
                basis = None
            self.shares, self.price, self.tp, self.ta, self.weights, self.tp_file = (basis or {}).get("million"), {}, None, None, {}, None
            try:
                self.close, self.close_src = qm.close(snap)
            except (OSError, RuntimeError):
                self.close, self.close_src = None, "không có"
            self.dps12, self.dps12_dates = qm.dps_12m(snap)
            self.dps_year = qm.dividends_by_year(snap)
            self.dps_model = qm.dividend(snap)[0]
            doc = qm.model_doc(snap, self.run_id)
            self.dps_l1 = qm.modeled_dps(doc)
            self.sau_co_tuc = _sau_co_tuc(snap, doc, self.rows, self.shares, self.dps_model)
            # Khi mô hình đã cân nguồn theo trần, không cộng khoản vay thứ hai vào bảng in.
            self.vay_bu = {} if doc["meta"].get("funding_policy") else _vay_bu_tien(self.rows, self.cols, self.sau_co_tuc)
            self.value["flags"] += _co_du_phong_bang(doc, self.rows, self.sau_co_tuc, self.shares, self.dps_model, self.vay_bu)
            y = DOC["years"]
            self.years = list(range(int(y["first"]), int(y["last"]) + 1))
            self.ratio_years = list(range(int(y["ratio_first"]), int(y["last"]) + 1))
            return
        self.value = z2.get("gia_tri_f2") or qm.value_of(snap, state)
        self.shares = float(self.value["shares_million"])
        self.close, self.close_src = qm.close(snap)
        self.dps12, self.dps12_dates = qm.dps_12m(snap)
        self.dps_year = qm.dividends_by_year(snap)
        self.dps_model = qm.dividend(snap)[0]
        doc = qm.model_doc(snap, self.run_id)
        self.dps_l1 = qm.modeled_dps(doc)
        self.sau_co_tuc = _sau_co_tuc(snap, doc, self.rows, self.shares, self.dps_model)
        self.price = z2.get("price_12m") or {}
        self.tp = _f(self.price.get("tp"))
        tp_doc = self._target_price_doc()
        self.ta = _f(self.price.get("ta")) if self.price.get("ta") is not None else _f(((tp_doc.get("ta") or {}).get("scale") or {}).get("value_on_adjusted_scale"))
        self.weights = self.price.get("weights") or tp_doc.get("weights") or {}
        self.tp_file = tp_doc.get("_file")
        y = DOC["years"]
        self.years = list(range(int(y["first"]), int(y["last"]) + 1))
        self.ratio_years = list(range(int(y["ratio_first"]), int(y["last"]) + 1))

    def _target_price_doc(self):
        """Tệp target_price.json của ZT-27 mà price_12m dùng (đường dẫn trong state, else lần chạy cuối của job)."""
        rel = self.price.get("file")
        path = os.path.join(config.ROOT, rel) if rel else None
        if not path or not os.path.exists(path):
            base = os.path.join(config.ROOT, "runs", self.snap["snapshot_id"], "z2", "qm", "target_price")
            runs = sorted(d for d in os.listdir(base) if d[:2].isdigit()) if os.path.isdir(base) else []
            path = job.find_file(os.path.join(base, runs[-1]), "target_price.json") if runs else None
        if not path:
            return {}
        with open(path) as f:
            doc = json.load(f)
        doc["_file"] = path
        return doc

    def bvps_forward(self):
        """BVPS 12 tháng tới của lượt L1 (đồng/cp): cơ sở `bvps_forward` của dòng P/B trong bảng đo của công cụ định giá, cùng phép
        `forward` mà P/B theo ROE và P/B tương đương dùng (kết quả có lựa chọn không trả số này). None khi bảng đo không có P/B."""
        basis, _ = qm.share_basis(self.state, self.snap["data_as_of"])
        if basis is None:
            return None
        menu = qm.valuation(qm.valuation_input(self.snap, basis, self.run_id))
        row = next((r for r in (menu.get("result") or {}).get("methods") or [] if r.get("id") == "pb" and r.get("available")), None)
        return _f(((row or {}).get("base") or {}).get("bvps_forward"))

    def period(self, year):
        """Nhãn kỳ của một năm trong lượt L1: `YYYYA` khi có cột năm thực hiện, else `YYYYF`, else None."""
        for p in (f"{year}A", f"{year}F"):
            if p in self.cols:
                return p
        return None

    def line(self, ident, year):
        p = self.period(year)
        vay = getattr(self, "vay_bu", {})
        if ident == "cash_funding_st" and p == f"{year}F":
            return vay.get(year, 0)
        v = self.rows.get(ident, {}).get(p) if p else None
        if v is not None and p.endswith("F"):
            co_tuc = getattr(self, "sau_co_tuc", {})
            if ident in DONG_CO_TUC:
                v -= co_tuc.get(year, 0)
            if ident in DONG_VAY_BU:
                v += vay.get(year, 0)
            if ident in ("cff", "net_cash_flow"):
                v += (vay.get(year, 0) - vay.get(year - 1, 0)
                      - co_tuc.get(year, 0) + co_tuc.get(year - 1, 0))
        return v

    def eps(self, year):
        npat = self.line("npat_parent", year)
        return None if npat is None else npat * 1000 / self.shares

    def eps_cot_loi(self, year):
        v = _f((self.value.get("eps") or {}).get(str(year)))
        eps = self.eps(year)
        return v if v is not None and eps is not None and show(v, 0) != show(eps, 0) else None

    def bvps(self, year):
        if self.period(year) == f"{year}F" and hasattr(self, "sau_co_tuc"):
            eq = self.line("equity_parent", year)
            return None if eq is None else eq * 1000 / self.shares
        if str(year) in (self.value.get("bvps") or {}):
            return float(self.value["bvps"][str(year)])
        eq = self.line("equity_parent", year)
        return None if eq is None else eq * 1000 / self.shares

    def dps(self, year):
        p = self.period(year)
        if p and p.endswith("F"):
            if year in self.dps_l1:
                return self.dps_l1[year], "S2"
            return float(self.dps_model), "S3"
        return float(self.dps_year.get(str(year), 0.0)), "S1"

    # Chữ và nguồn riêng của nhánh L1 (ZtoolsInputs thay bằng chữ của nhánh ztools; bài L1 giữ đúng từng chữ).
    texts = {
        "fa3_label": "Giá trị FA3 của mô hình L1",
        "fa3_line": "Giá trị FA3{ref} của mô hình L1",
        "price_row_fa3": "FA3 của mô hình L1",
        "price_intro": "Giá mục tiêu của mọi bản lấy từ Z2: giá một năm tới ghép giá trị FA3 của mô hình L1 với mục tiêu kỹ thuật theo tỷ "
                       "trọng của công cụ giá mục tiêu (quyết định của Phòng Phân tích); giá theo ruleset tạm không dùng.",
        "eps_note": "EPS theo LNST báo cáo và chưa trừ quỹ khen thưởng, phúc lợi. Ô — là số chưa có.",
        "limits": "Luật định giá của mô hình L1 là luật tạm, chưa phải công thức cuối cùng Phòng Phân tích chốt; khoảng FA3 dựa trên sai số "
                  "backtest của lợi nhuận cả năm [S3]. Mục tiêu kỹ thuật là thành phần của giá 12 tháng, không phải dự phóng [S4].",
        "eps_basis": "truoc_quy_khen_thuong_phuc_loi",
        "missing_line": "L1 không có {ident} năm {year}",
    }

    def dividend_note(self):
        if self.dps_l1:
            return " Cổ tức tiền [S2] là phần dự phóng còn chi đã được tính vào mô hình."
        return f" Mô hình định giá giữ cổ tức {full(self.dps_model, 'vnd')} [S3] cho mọi năm dự phóng."

    def source_lines(self, v, ticker, day):
        return [f"- [S1] snapshot dữ liệu {ticker} ngày {day}, hash {self.snap['hash']} (giá đóng cửa: {self.close_src}; cổ tức: dividends.csv).",
                f"- [S2] lượt mô hình L1 {self.run_id} ({FLOW['z2']['quick_model']['source']}), view table và ratios.",
                f"- [S3] định giá L1 (quick_model_valuation), choice_sha256 {v.get('choice_sha256', '')}, số cổ phiếu {show(self.shares, 6)} triệu ({v.get('shares_source', '')}).",
                f"- [S4] kết quả công cụ target_price (ZT-27), trường hợp {self.price.get('case') or '—'}, lớp {self.price.get('active_layer') or '—'}."]

    def salt(self, v):
        return [self.run_id, v.get("choice_sha256"), self.tp, self.close, self.dps12, DOC["version"]]

    def sources(self, v):
        day, sid = self.snap["data_as_of"], self.snap["snapshot_id"]
        return [{"as_of": day, "hash": self.snap["hash"], "id": "S1", "kind": "gbq", "ref": f"snapshot {self.snap['ticker']} {day}"},
                {"as_of": day, "hash": _sha(os.path.join(qm.folder(sid, "store"), self.run_id[4:], "run.json")), "id": "S2", "kind": "tool",
                 "ref": f"quick_model_forecast {self.run_id}"},
                {"as_of": day, "hash": v.get("choice_sha256") or "", "id": "S3", "kind": "tool", "ref": "quick_model_valuation"},
                {"as_of": day, "hash": _sha(self.tp_file) if self.tp_file else "", "id": "S4", "kind": "tool", "ref": "report2p.target_price"}]

    def tool_calls(self, tp_ok):
        return ['  - {"tool": "quick_model_forecast", "status": "ok"}', '  - {"tool": "quick_model_valuation", "status": "ok"}',
                '  - {"tool": "report2p.target_price", "status": "' + ("ok" if tp_ok else "missing") + '"}']

    def depends_roles(self):
        return _depends_roles()


class ZtoolsInputs(Inputs):
    """Số bài Z2 của nhánh ztools (ZT-95 forecast.flow rồi khoá FA), cùng giao diện với Inputs để `build` dựng cùng khuôn.

    Đọc: `forecast_run.json` của lượt (trạng thái z2.run; dự phóng năm, FA3 và phương pháp, cờ), bản ghi lượt trong kho dự phóng
    (`stores/fstore/runs/<run>/run.json`: dòng BCTC năm thực hiện và dự phóng; thiếu thì chỉ các dòng dự phóng của forecast_run.json),
    khoá FA (`state/<sid>/fa_lock.json`: lock_status active, price_12m) và tệp target_price.json của khoá (mục tiêu kỹ thuật, tỷ trọng),
    giá đóng cửa và cổ tức của bundle (thiếu bundle thì giá ngày dữ liệu trong tệp target_price.json)."""

    texts = {
        "fa3_label": "Giá trị FA3 đã khoá của mô hình dự phóng",
        "fa3_line": "Giá trị FA3{ref} đã khoá của mô hình dự phóng",
        "price_row_fa3": "FA3 đã khoá của mô hình dự phóng",
        "price_intro": "Giá mục tiêu của mọi bản lấy từ Z2: giá một năm tới ghép giá trị FA3 đã khoá của mô hình dự phóng (ZT-95, khoá FA "
                       "hiệu lực) với mục tiêu kỹ thuật theo tỷ trọng của công cụ giá mục tiêu (quyết định của Phòng Phân tích); giá theo "
                       "ruleset tạm không dùng.",
        "eps_note": "EPS, BVPS, cổ tức năm dự phóng lấy từ mô hình dự phóng [S2]; năm thực hiện tính trên số cổ phiếu của lượt dự phóng "
                    "[S2]. Ô — là số chưa có.",
        "limits": "Bộ giả định của mô hình dự phóng là giả định tạm, chưa phải công thức cuối cùng Phòng Phân tích chốt; giá trị FA3 đã "
                  "qua các tiêu chí của khoá FA [S3]. Mục tiêu kỹ thuật là thành phần của giá 12 tháng, không phải dự phóng [S4].",
        "missing_line": "mô hình dự phóng không có {ident} năm {year}",
    }

    def __init__(self, snap, state):  # noqa: D107 - không gọi Inputs.__init__ (nhánh L1)
        z2 = state.get("z2") or {}
        lock = state.get("fa_lock") or {}
        price = lock.get("price_12m") or {}
        if z2.get("engine") != "ztools" or z2.get("status") != "done":
            raise ValueError(f"bài Z2 nhánh ztools chỉ dựng khi Z2 đã xong (hiện: {z2.get('engine')}, {z2.get('status')})")
        if lock.get("lock_status") != "active" or _f(price.get("tp")) is None:
            raise ValueError(f"bài Z2 nhánh ztools chỉ dựng khi khoá FA hiệu lực và có giá 12 tháng (khoá: {lock.get('lock_status')})")
        self.snap, self.state, self.z2, self.lock = snap, state, z2, lock
        sid = snap["snapshot_id"]
        run_file = z2.get("run")
        if not run_file or not os.path.exists(run_file):
            run_file = job.find_file(z2.get("flow_dir"), "forecast_run.json")
        if not run_file or not os.path.exists(run_file):
            raise ValueError(f"không có forecast_run.json của lượt Z2 (z2.run {z2.get('run')})")
        self.run_file = run_file
        with open(run_file, encoding="utf-8") as f:
            self.fr = json.load(f)
        run = self.fr.get("run") or {}
        self.run_id = run.get("model_run_id") or ""
        self.output_hash = run.get("output_hash") or ""
        model = str(run.get("model_version") or "").split("@")[0]
        self.family = f"ztools_{model}"
        if self.family not in DOC["families"]:
            raise ValueError(f"flow.json z2.document không có họ {self.family} (mô hình {run.get('model_version')})")
        self.fam = DOC["families"][self.family]
        self.store_file = os.path.join(config.STORES, "fstore", "runs", self.run_id.split(":", 1)[-1], "run.json")
        self.statements = self._statements()
        self.cols = sorted({p for line in self.statements.values() for p in line})
        self.ratios = {}
        self.shares = float(((run.get("bound_inputs") or {}).get("valuation") or {}).get("shares_million"))
        fa3 = self.fr.get("fa3") or {}
        methods = []
        for m in fa3.get("methods") or []:
            if m.get("refused") or m.get("per_share") in (None, ""):
                continue
            inp = m.get("inputs") or {}
            methods.append({"id": m.get("method"), "weight": m.get("weight"), "value": m.get("per_share"), "reason": m.get("reason") or "",
                            "multiple": next((inp[k] for k in ZT_MULTIPLE if inp.get(k) not in (None, "")), None),
                            "base": next((inp[k] for k in ZT_BASE if inp.get(k) not in (None, "")), None)})
        self.value = {"value_per_share": price.get("fa3") or fa3.get("per_share"), "range": None, "methods": methods,
                      "flags": [{"code": i.get("code"), "text": i.get("detail")} for i in self.fr.get("issues") or [] if i.get("code")],
                      "decided_by": "ztools", "lock_id": ((lock.get("steps") or {}).get("propose") or {}).get("lock_id")}
        self.tp_doc, self.tp_file = lock_target_file(snap, price)
        try:
            self.close, self.close_src = qm.close(snap)
        except (OSError, RuntimeError):
            anchors = ((self.tp_doc.get("layers") or {}).get("standard") or {}).get("anchors") or {}
            if anchors.get("price_date") != snap["data_as_of"] or _f(anchors.get("price")) is None:
                raise ValueError(f"không có giá đóng cửa ngày {snap['data_as_of']} (bundle và target_price.json)")
            self.close, self.close_src = float(anchors["price"]), "target_price.json (giá ngày dữ liệu của công cụ giá mục tiêu)"
        self.dps12, self.dps12_dates = qm.dps_12m(snap)
        self.dps_year = qm.dividends_by_year(snap)
        self.price = lock_price(price, self.tp_doc, self.tp_file)
        self.tp = _f(self.price.get("tp"))
        self.ta = _f(self.price.get("ta"))
        self.weights = self.price.get("weights") or {}
        y = DOC["years"]
        self.years = list(range(int(y["first"]), int(y["last"]) + 1))
        self.ratio_years = list(range(int(y["ratio_first"]), int(y["last"]) + 1))
        self.sid = sid

    def _statements(self):
        """{dòng: {kỳ YYYYA|YYYYF: số}} theo năm FYxxxx của bản ghi lượt trong kho dự phóng; thiếu bản ghi thì dự phóng năm của
        forecast_run.json (chỉ năm dự phóng)."""
        out = {}
        if os.path.exists(self.store_file):
            with open(self.store_file, encoding="utf-8") as f:
                rec = json.load(f)
            if rec.get("model_run_id") not in (None, self.run_id):
                raise ValueError(f"bản ghi {self.store_file} là lượt {rec.get('model_run_id')}, không phải {self.run_id}")
            for name, cells in ((rec.get("model_outputs") or {}).get("statements") or {}).items():
                for period, c in (cells or {}).items():
                    if not str(period).startswith("FY") or (c or {}).get("value") in (None, ""):
                        continue
                    kind = {"actual": "A", "forecast": "F"}.get((c or {}).get("kind"))
                    if kind:
                        out.setdefault(name, {})[f"{period[2:]}{kind}"] = float(c["value"])
            return out
        self.store_file = None
        for period, row in (self.fr.get("projections") or {}).items():
            for name, v in (row or {}).items():
                if v not in (None, "") and str(period).startswith("FY"):
                    out.setdefault(name, {})[f"{period[2:]}F"] = float(v)
        return out

    def period(self, year):
        for p in (f"{year}A", f"{year}F"):
            if p in self.cols:
                return p
        return None

    def line(self, ident, year):
        p = self.period(year)
        src = (self.fam.get("lines") or {}).get(ident, ident)
        names = src if isinstance(src, list) else [src]
        vals = [(self.statements.get(n) or {}).get(p) for n in names] if p else [None]
        return None if any(v is None for v in vals) else sum(vals)

    def eps(self, year):
        p = self.period(year)
        v = (self.statements.get("eps") or {}).get(p) if p and p.endswith("F") else None
        if v is not None:
            return v
        npat = self.line("npat_parent", year)
        return None if npat is None else npat * 1000 / self.shares

    def bvps(self, year):
        p = self.period(year)
        v = (self.statements.get("bvps") or {}).get(p) if p and p.endswith("F") else None
        if v is not None:
            return v
        eq = self.line("equity_parent", year)
        return None if eq is None else eq * 1000 / self.shares

    def dps(self, year):
        p = self.period(year)
        if p and p.endswith("F"):
            v = (self.statements.get("dps") or {}).get(p)
            return (None, "S2") if v is None else (float(v), "S2")
        return float(self.dps_year.get(str(year), 0.0)), "S1"

    def bvps_forward(self):
        return None

    def dividend_note(self):
        return " Cổ tức năm dự phóng theo tỷ lệ chi trả của mô hình dự phóng [S2]."

    def source_lines(self, v, ticker, day):
        tp = self.tp_doc
        return [f"- [S1] snapshot dữ liệu {ticker} ngày {day}, hash {self.snap['hash']} (giá đóng cửa: {self.close_src}; cổ tức: dividends.csv).",
                f"- [S2] lượt dự phóng ZT-95 {self.run_id} (mô hình {(self.fr.get('run') or {}).get('model_version')}, output_hash "
                f"{self.output_hash}), forecast_run.json và bản ghi lượt trong kho dự phóng.",
                f"- [S3] giá trị FA3 đã khoá (fa_lock {v.get('lock_id') or '—'}, trạng thái {self.lock.get('lock_status')}), số cổ phiếu "
                f"{show(self.shares, 6)} triệu.",
                f"- [S4] kết quả công cụ target_price (ZT-27) của khoá FA, trường hợp {self.price.get('case') or tp.get('case') or '—'}, lớp "
                f"{self.price.get('active_layer') or tp.get('active_layer') or '—'}."]

    def salt(self, v):
        return [self.run_id, self.output_hash, v.get("lock_id"), self.tp, self.close, self.dps12, DOC["version"]]

    def sources(self, v):
        day = self.snap["data_as_of"]
        return [{"as_of": day, "hash": self.snap["hash"], "id": "S1", "kind": "gbq", "ref": f"snapshot {self.snap['ticker']} {day}"},
                {"as_of": day, "hash": _sha(self.store_file or self.run_file), "id": "S2", "kind": "tool", "ref": f"forecast_run {self.run_id}"},
                {"as_of": day, "hash": self.output_hash, "id": "S3", "kind": "tool", "ref": f"fa_lock {v.get('lock_id') or ''}".strip()},
                {"as_of": day, "hash": _sha(self.tp_file) if self.tp_file else "", "id": "S4", "kind": "tool", "ref": "report2p.target_price"}]

    def tool_calls(self, tp_ok):
        return ['  - {"tool": "forecast_run", "status": "ok"}', '  - {"tool": "fa_lock", "status": "ok"}',
                '  - {"tool": "report2p.target_price", "status": "' + ("ok" if tp_ok else "missing") + '"}']

    def depends_roles(self):
        """Nhánh ztools đọc đủ đầu vào của flow.json z2.inputs (share basis, kết quả kỹ thuật, FA2 của vai định giá)."""
        return {v["from"] for k, v in FLOW["z2"]["inputs"].items() if not k.startswith("_")}


class KdpInputs(ZtoolsInputs):
    """Số bài Z2 của nhánh định giá không dự phóng (engine khong_du_phong, lô 38), cùng giao diện với Inputs để `build` dựng cùng khuôn.

    Đọc: giá trị đã lưu của nhánh (drafts/<sid>/z2.khong_du_phong.json, else value của trạng thái Z2: phương pháp pb_cong_bo_p50, P/B
    trung vị 5 năm, BVPS theo P/B của FIIN và BVPS sổ sách, cờ), BCTC năm đã công bố của bundle (fundamentals_annual.csv: chỉ năm thực hiện, cột cùng tên dòng
    của họ `khong_du_phong` trong flow.json; equity_parent = equity_total − minority_bs), giá 12 tháng trường hợp 3 của ZT-27 (price_12m
    của trạng thái Z2 và tệp target_price.json), giá đóng cửa và cổ tức của bundle. Năm dự phóng không có số (ô — kèm lý do)."""

    texts = {
        "fa3_label": "Giá trị FA3 định giá không dự phóng",
        "fa3_line": "Giá trị FA3{ref} định giá không dự phóng (P/B trung vị 5 năm × BVPS theo P/B của FIIN)",
        "price_row_fa3": "FA3 định giá không dự phóng",
        "price_intro": "Giá mục tiêu của mọi bản lấy từ Z2: giá một năm tới ghép giá trị FA3 định giá không dự phóng (P/B trung vị 5 năm "
                       "của chính mã × BVPS theo P/B của FIIN ngày dữ liệu) với mục tiêu kỹ thuật theo tỷ trọng của công cụ giá mục tiêu "
                       "(quyết định của Phòng Phân tích); giá theo ruleset tạm không dùng. Mô hình dự phóng L1 chưa hỗ trợ họ doanh nghiệp "
                       "này và nhánh ztools không cho giá trị, nên giá trị dựa trên số đã công bố, không dự phóng lợi nhuận.",
        "eps_note": "Ô — là số chưa có. Nhánh này không có số dự phóng.",
        "limits": "Định giá không dự phóng là luật tạm, chưa phải công thức cuối cùng Phòng Phân tích chốt: bội số là trung vị P/B 5 năm "
                  "của chính mã, không xét triển vọng lợi nhuận; BVPS là số đã công bố, chưa đánh giá lại tài sản như quỹ đất hay danh mục "
                  "đầu tư [S3]. Mục tiêu kỹ thuật là thành phần của giá 12 tháng, không phải dự phóng [S4].",
        "missing_line": "định giá không dự phóng: không có {ident} năm {year}",
        "base_word": "BVPS theo P/B của FIIN",
        "reasons_head": "Lý do (luật định giá không dự phóng do code tính, không phải lựa chọn của AI):",
        "ai_word": "do công cụ tính",
        "mult_missing": "định giá không dự phóng: không có EPS, BVPS năm dự phóng",
        "ngoai_pham_vi": "Mã ngoài phạm vi mô hình dự phóng L1 (chứng khoán, bảo hiểm, bất động sản): bài chỉ có số đã công bố, không có "
                         "năm dự phóng; giá trị tính bằng định giá không dự phóng ở bài Định giá.",
        "eps_note_dp": "Năm dự phóng không có số (mã ngoài phạm vi mô hình dự phóng). EPS, BVPS và bội số ở bài Định giá. Ô — là số chưa có.",
        "limits_dp": "Mã ngoài phạm vi mô hình dự phóng L1: bài chỉ chép số đã công bố của BCTC năm, không đánh giá triển vọng [S2].",
        "khong_nhan_dinh": "Nhánh không dự phóng: giá trị do công cụ tính theo luật, không có lựa chọn hay nhận định của AI.",
    }
    # l1-v273 (PROVISIONAL, khoá z2.khong_du_phong.bds_co_du_phong): bất động sản có dự phóng của mô hình L1 (bài Dự phóng) mà giá trị cơ bản
    # vẫn theo nhánh không dự phóng. Một câu ngắn nói vì sao (chủ dự án 03/12/2026).
    texts_du_phong_l1 = {
        "price_intro": "Giá mục tiêu của mọi bản lấy từ Z2: giá một năm tới ghép giá trị FA3 định giá không dự phóng (P/B trung vị 5 năm "
                       "của chính mã × BVPS theo P/B của FIIN ngày dữ liệu) với mục tiêu kỹ thuật theo tỷ trọng của công cụ giá mục tiêu "
                       "(quyết định của Phòng Phân tích); giá theo ruleset tạm không dùng. Mã có dự phóng của mô hình ở bài Dự phóng, nhưng "
                       f"giá trị cơ bản dùng P/B trung vị 5 năm: {kdp.CAU_BDS[:1].lower()}{kdp.CAU_BDS[1:]}.",
        "eps_note": "EPS theo LNST báo cáo. EPS và BVPS năm dự phóng lấy từ bài Dự phóng. Ô — là số chưa có.",
        "mult_missing": "giá trị cơ bản không dùng EPS, BVPS năm dự phóng (định giá không dự phóng; số dự phóng ở bài Dự phóng)",
    }

    def __init__(self, snap, state, gia=True):  # noqa: D107 - không gọi Inputs.__init__ (nhánh L1)
        z2 = state.get("z2") or {}
        if z2.get("engine") != kdp.ENGINE or (gia and z2.get("status") != "done"):
            raise ValueError(f"bài nhánh định giá không dự phóng chỉ dựng khi nhánh đã {'xong' if gia else 'nhận mã'} "
                             f"(hiện: {z2.get('engine')}, {z2.get('status')})")
        self.snap, self.state, self.z2 = snap, state, z2
        sid = snap["snapshot_id"]
        self.value = (z2.get("gia_tri_f2") or kdp.da_luu(snap) or z2.get("value") or {}) if gia else {"flags": [], "methods": []}
        if gia and (_f(self.value.get("value_per_share")) is None or not self.value.get("methods")):
            raise ValueError("trạng thái Z2 không có giá trị của nhánh định giá không dự phóng")
        if z2.get("route") == "FA_DU_PHONG":
            msg = "Dùng số đã công bố để định giá do thiếu cơ sở dự phóng hoặc lịch sử bội số."
            self.texts = {**self.texts, "ngoai_pham_vi": msg, "limits_dp": msg, "eps_note_dp": msg}
            if gia:
                reason = self.value["methods"][0]["reason"] + " [S3]."
                self.texts.update(fa3_line="Giá trị cơ bản{ref} theo số đã công bố", price_intro=reason,
                                  price_row_fa3="Giá trị cơ bản dự phòng", fa3_label="Giá trị cơ bản dự phòng",
                                  base_word="Cơ sở đã công bố", limits=self.value["ly_do_fa"].capitalize() + " [S3].")
        self.value_file = os.path.join(config.ROOT, "drafts", sid, kdp.DRAFT)
        self.run_id = ""
        self.family = kdp.ENGINE
        if self.family not in DOC["families"]:
            raise ValueError(f"flow.json z2.document không có họ {self.family}")
        self.fam = _ho(self.family)
        self._l1 = None
        if kdp.co_du_phong_l1(z2):  # l1-v273: bất động sản có bài Dự phóng của L1, giá trị cơ bản vẫn không dự phóng
            if z2.get("route") == "FA_DU_PHONG":
                self.texts.update(eps_note=self.texts_du_phong_l1["eps_note"])
            else:
                self.texts = {**self.texts, **self.texts_du_phong_l1}
            if gia:  # EPS, BVPS (và P/E, P/B tại giá ngày chốt) các năm A, F đọc từ lượt L1 của job, như bài Định giá phi tài chính
                table = qm.view(snap, z2["run_id"], "table")
                self._l1 = {"cols": table["cols"], "rows": {r["id"]: dict(zip(table["cols"], (_f(v) for v in r["v"]))) for r in table["rows"]}}
        if bds := (self.value.get("bvps_dung") or {}).get("bvps_bds"):
            name = "BVPS đã công bố" if bds["ly_do"] else "BVPS 12 tháng tới"
            self.texts = dict(self.texts, base_word=name, fa3_label="Giá trị cơ bản",
                              fa3_line="Giá trị cơ bản{ref} theo P/B trung vị 5 năm × " + name,
                              price_row_fa3="Giá trị cơ bản",
                              price_intro="Giá mục tiêu kết hợp giá trị cơ bản [S3] và mục tiêu kỹ thuật [S4].",
                              limits="Giá trị sổ sách chưa phản ánh việc đánh giá lại quỹ đất [S3].",
                              reasons_head="Căn cứ định giá", khong_nhan_dinh="Công cụ tính giá trị theo P/B.")
        self.annual_file = os.path.join(snap["bundle_dir"], "fundamentals_annual.csv")
        self.store_file = None
        self.statements = self._statements()
        self.cols = sorted({p for line in self.statements.values() for p in line})
        self.ratios = {}
        self.shares = _f(self.value["shares_million"]) if gia else None
        if self._l1 is not None:
            doc = qm.model_doc(snap, z2["run_id"])
            self.dps_l1 = qm.modeled_dps(doc)
            self.dps_model = qm.dividend(snap)[0]
            self.sau_co_tuc = _sau_co_tuc(snap, doc, self._l1["rows"], self.shares, self.dps_model)
        try:
            self.close, self.close_src = qm.close(snap)
        except (OSError, RuntimeError):
            if gia:
                raise
            self.close, self.close_src = None, "không có"
        self.dps12, self.dps12_dates = qm.dps_12m(snap)
        self.dps_year = qm.dividends_by_year(snap)
        self.price = (z2.get("price_12m") or {}) if gia else {}
        self.tp = _f(self.price.get("tp"))
        tp_doc = self._target_price_doc() if gia else {}
        self.ta = _f(self.price.get("ta")) if self.price.get("ta") is not None else _f(((tp_doc.get("ta") or {}).get("scale") or {}).get("value_on_adjusted_scale"))
        self.weights = self.price.get("weights") or tp_doc.get("weights") or {}
        self.tp_file = tp_doc.get("_file")
        y = DOC["years"]
        self.years = list(range(int(y["first"]), int(y["last"]) + 1))
        self.ratio_years = list(range(int(y["ratio_first"]), int(y["last"]) + 1))
        self.sid = sid

    def _statements(self):
        """{cột: {YYYYA: số tỷ đồng}} của BCTC năm đã công bố trong bundle; equity_parent = equity_total − minority_bs."""
        out = {}
        if not os.path.exists(self.annual_file):
            return out
        with open(self.annual_file, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                year = str(r.get("period") or "")
                if len(year) != 4 or not year.isdigit():
                    continue
                for name, v in r.items():
                    if name not in ("period", "audit", "defect") and v not in (None, ""):
                        try:
                            out.setdefault(name, {})[f"{year}A"] = float(v)
                        except ValueError:
                            continue
                eq = (out.get("equity_total") or {}).get(f"{year}A")
                if eq is not None:
                    out.setdefault("equity_parent", {})[f"{year}A"] = eq - ((out.get("minority_bs") or {}).get(f"{year}A") or 0.0)
        return out

    def period(self, year):
        """l1-v273: bất động sản có lượt L1 thì kỳ theo lượt L1 (YYYYA, YYYYF); không thì như nhánh không dự phóng (chỉ năm thực hiện)."""
        if self._l1 is None:
            return super().period(year)
        for p in (f"{year}A", f"{year}F"):
            if p in self._l1["cols"]:
                return p
        return None

    def _l1_per_share(self, line, year):
        """LNST báo cáo hoặc vốn chủ sau cổ tức của lượt L1, chia số cổ phiếu hiện tại."""
        p = self.period(year)
        v = (self._l1["rows"].get(line) or {}).get(p) if p else None
        if v is not None and line == "equity_parent" and p.endswith("F"):
            v -= self.sau_co_tuc.get(year, 0)
            if (self.value.get("bvps_dung") or {}).get("bvps_bds"):
                v += sum(f.get("amount_bn", 0) for f in self.value.get("flags") or [] if f.get("code") == "VON_GOP_MOI")
        return None if v is None else v * 1000 / self.shares

    def eps(self, year):
        return super().eps(year) if self._l1 is None else self._l1_per_share("npat_parent", year)

    def bvps(self, year):
        return super().bvps(year) if self._l1 is None else self._l1_per_share("equity_parent", year)

    def dps(self, year):
        """Năm thực hiện theo S1. Chỉ lấy DPS dự phóng khi có lượt L1."""
        p = self.period(year)
        if self._l1 is not None and p and p.endswith("F") and not label.PHAT_LAI_G87:
            return Inputs.dps(self, year)
        if p is None or p.endswith("F"):
            return None, "S2"
        return float(self.dps_year.get(str(year), 0.0)), "S1"

    def dividend_note(self):
        if self._l1 is not None and not label.PHAT_LAI_G87:
            return " Cổ tức dự phóng lấy từ bài Dự phóng."
        return " Không có cổ tức năm dự phóng (định giá không dự phóng)."

    def source_lines(self, v, ticker, day):
        if v.get("can_cu_fa"):
            return [f"- [S1] Dữ liệu {ticker} ngày {day}, giá đóng cửa và cổ tức.",
                    "- [S2] BCTC đã công bố tại ngày chốt.",
                    "- [S3] Bội số và số liệu đã công bố của FIIN tại ngày định giá.", "- [S4] Mục tiêu kỹ thuật theo giá ngày."]
        if bds := (v.get("bvps_dung") or {}).get("bvps_bds"):
            return [f"- [S1] Dữ liệu {ticker} ngày {day}, giá đóng cửa và cổ tức.",
                    "- [S2] Báo cáo tài chính và bài Dự phóng.",
                    "- [S3] P/B trung vị 5 năm theo phiên và " + self.texts["base_word"] + ".",
                    "- [S4] Mục tiêu kỹ thuật theo giá ngày."]
        bv, hist, dung = v.get("bvps_cong_bo") or {}, v.get("boi_so_5_nam") or {}, v.get("bvps_dung") or {}
        return [f"- [S1] snapshot dữ liệu {ticker} ngày {day}, hash {self.snap['hash']} (giá đóng cửa: {self.close_src}; cổ tức: dividends.csv; "
                f"lịch sử P/B: {hist.get('tep') or '—'}).",
                "- [S2] BCTC năm đã công bố trong snapshot (fundamentals_annual.csv), chỉ năm thực hiện; "
                + (f"số dự phóng ở bài Dự phóng (lượt L1 {self.z2.get('run_id')}), giá trị cơ bản không dùng." if kdp.co_du_phong_l1(self.z2)
                   else "không có lượt dự phóng."),
                f"- [S3] định giá không dự phóng của Z2 ({kdp.CFG.get('trang_thai') or 'PROVISIONAL'}): P/B trung vị {hist.get('nam')} năm của "
                f"chính mã ({hist.get('dau')} đến {hist.get('cuoi')}, {hist.get('n')} phiên) × BVPS "
                + (f"theo P/B của FIIN ngày {dung.get('ngay_pb')} ({dung.get('tep_pb')})" if dung.get("pb_fiin") is not None
                   else f"của BCTC {kdp.ky_vi(str(bv.get('ky')))} ({bv.get('tep')})")
                + f"; BVPS sổ sách để đối chiếu: BCTC {kdp.ky_vi(str(bv.get('ky')))}, số cổ phiếu {show(self.shares, 6)} triệu "
                f"({v.get('shares_source', '')}).",
                f"- [S4] kết quả công cụ target_price (ZT-27), trường hợp {self.price.get('case') or '—'}, lớp {self.price.get('active_layer') or '—'}."]

    def salt(self, v):
        return [kdp.ENGINE, v.get("value_per_share"), (v.get("boi_so_5_nam") or {}).get("p50"), (v.get("bvps_dung") or {}).get("bvps"),
                (v.get("bvps_cong_bo") or {}).get("bvps"),
                (v.get("bvps_cong_bo") or {}).get("ky"), self.tp, self.close, self.dps12, DOC["version"]]

    def sources(self, v):
        day = self.snap["data_as_of"]
        return [{"as_of": day, "hash": self.snap["hash"], "id": "S1", "kind": "gbq", "ref": f"snapshot {self.snap['ticker']} {day}"},
                {"as_of": day, "hash": _sha(self.annual_file) if os.path.exists(self.annual_file) else "", "id": "S2", "kind": "gbq",
                 "ref": "fundamentals_annual.csv"},
                {"as_of": day, "hash": _sha(self.value_file) if os.path.exists(self.value_file) else "", "id": "S3", "kind": "tool",
                 "ref": "fa_cong_bo.json" if v.get("can_cu_fa") else f"khong_du_phong.{kdp.PP}"},
                {"as_of": day, "hash": _sha(self.tp_file) if self.tp_file else "", "id": "S4", "kind": "tool", "ref": "report2p.target_price"}]

    def tool_calls(self, tp_ok):
        return ['  - {"tool": "khong_du_phong", "status": "ok"}',
                '  - {"tool": "report2p.target_price", "status": "' + ("ok" if tp_ok else "missing") + '"}']

    def depends_roles(self):
        return _depends_roles()


def lock_target_file(snap, price):
    """(nội dung, đường dẫn) tệp target_price.json của khoá FA nhánh ztools: price_12m.file, else lần chạy mới nhất dưới
    runs/<sid>/fa_lock/ có cùng giá 12 tháng; không có thì ({}, None)."""
    paths = [os.path.join(config.ROOT, price["file"])] if price.get("file") else []
    base = os.path.join(config.ROOT, "runs", snap["snapshot_id"], "fa_lock")
    if os.path.isdir(base):
        for run in sorted((d for d in os.listdir(base) if d[:2].isdigit()), reverse=True):
            found = job.find_file(os.path.join(base, run, "target_price"), "target_price.json")
            if found:
                paths.append(found)
    for path in paths:
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
            if _f(doc.get("tp")) is not None and abs(float(doc["tp"]) - float(price["tp"])) < 1e-6:
                return doc, path
    return {}, None


def lock_price(price, tp_doc, tp_file):
    """Giá 12 tháng của khoá FA nhánh ztools theo dạng price_12m của nhánh L1: {case, tp, active_layer, fa3, fa2, ta, weights, file,
    note_vi}; mục tiêu kỹ thuật và tỷ trọng lấy từ tệp target_price.json của khoá khi price_12m của khoá chưa ghi."""
    ta_doc = tp_doc.get("ta") or {}
    ta = price.get("ta")
    if ta is None:
        ta = (ta_doc.get("scale") or {}).get("value_on_adjusted_scale")
        ta = ta_doc.get("value") if ta is None else ta
    out = {**price, "ta": _f(ta), "weights": price.get("weights") or tp_doc.get("weights") or {}}
    if tp_file and not price.get("file"):
        out["file"] = os.path.relpath(tp_file, config.ROOT)
    return out


def reference_rows(value):
    """Phương pháp không chọn (tham khảo, không dùng để tính giá) từ kết quả công cụ định giá: [{id, low, high, today, kind}].

    `tham_khao` của công cụ (bản 90d30c0): bội số có `value_at` {p10, p50, p90, today} (đồng/cp), phương pháp nội tại có
    `trial_low`, `trial_high` (đồng/cp theo các cặp beta, g thử). Bản công cụ cũ không trả khoá này: danh sách rỗng."""
    raw = (value or {}).get("tham_khao") or []
    if isinstance(raw, dict):
        raw = [{"id": k, **(v or {})} for k, v in raw.items()]
    rows = []
    for r in raw:
        if not isinstance(r, dict) or not r.get("id"):
            continue
        at = r.get("value_at") or {}
        if at:
            low, high, today, kind = _f(at.get("p10")), _f(at.get("p90")), _f(at.get("today")), "multiple"
        else:
            low, high, today, kind = _f(r.get("trial_low")), _f(r.get("trial_high")), None, "intrinsic"
        if low is not None and high is not None and low > high:
            low, high = high, low
        if low is None and high is None and today is None:
            continue
        rows.append({"id": r["id"], "low": low, "high": high, "today": today, "kind": kind})
    return rows


def phan_bien(value):
    """Câu phản biện của AI (phương pháp khác cho giá bao nhiêu, vì sao không chọn), một dòng; None khi không có."""
    t = (value or {}).get("phan_bien")
    if t in (None, ""):
        return None
    return chu_noi_bo.sach(" ".join(str(t).split()))[0] or None  # lô 40: chữ nội bộ của lượt cũ đổi sang lời thường


def co_loi(flags, src):
    """Lô 41: dòng cờ của bài Dự phóng, bài Định giá bằng lời thường (nghĩa của cờ, không mã cờ; mã chỉ ở ti-data `model.flags`):
    '- <câu của cờ đã đổi sang lời thường> [Sx]'; cờ không có câu thì nghĩa theo lib/chu_noi_bo.NGHIA_CO."""
    out = []
    for f in flags or []:
        code = f.get("code")
        cau = chu_noi_bo.sach(" ".join(str(f.get("text") or "").split()))[0] or chu_noi_bo.NGHIA_CO.get(code) or "lưu ý của mô hình"
        cau = cau[:1].upper() + cau[1:]
        out.append(f"- {cau.rstrip('.')} [{src}].")
    return out


def ngay_vn(iso):
    """Ngày DD/MM/YYYY cho câu chữ (lô 41)."""
    y, m, d = (str(iso or "").split("-") + ["", "", ""])[:3]
    return f"{d}/{m}/{y}" if y and m and d else str(iso or "")


def co_du_phong(z2):
    """Cờ của lượt dự phóng: trạng thái `du_phong_co`; job trước lô 41 ghi rỗng vì tóm tắt của mô hình ghi cờ dạng chuỗi
    ('FUNDING_GAP: …') thì đọc lại từ `du_phong_tom_tat.flags` (HPG 27/11: bài Dự phóng ghi 'không gắn cờ nào' dù có FUNDING_GAP)."""
    if z2.get("du_phong_co"):
        return z2["du_phong_co"]
    out = []
    for f in (z2.get("du_phong_tom_tat") or {}).get("flags") or []:
        if isinstance(f, dict) and f.get("code"):
            out.append({"code": f["code"], "text": f.get("text") or f.get("detail") or ""})
        elif isinstance(f, str) and ":" in f and f.split(":", 1)[0].strip().replace("_", "").isalnum():
            code, text = f.split(":", 1)
            out.append({"code": code.strip(), "text": text.strip()})
    return out


def _metric(ident, period, unit, value, source, lab, reason=None):
    e = {"id": ident, "label": lab, "period": period, "unit": unit, "value": value,
         "state": "ok" if value is not None else "missing", "source": source if value is not None else None}
    if value is None:
        e["reason"] = reason or "không có số của kỳ này"
    return e


def _ratio_value(x, spec_, year):
    """(giá trị %, lý do thiếu) của một tỷ số theo luật flow.json."""
    op = spec_["op"]
    prev = year - 1
    if op == "ratio":
        p = x.period(year)
        v = x.ratios.get(spec_["name"], {}).get(p) if p else None
        return v, None if v is not None else f"L1 không có tỷ số {spec_['name']} kỳ {year}"
    if op == "growth":
        a, b = x.line(spec_["line"], year), x.line(spec_["line"], prev)
        return (None, f"thiếu {spec_['line']} năm {prev} hoặc {year}") if a is None or not b or b <= 0 else ((a / b - 1) * 100, None)
    if op in ("share", "rest_share"):
        n, d = x.line(spec_["num"], year), x.line(spec_["den"], year)
        if n is None or not d:
            return None, f"thiếu {spec_['num']} hoặc {spec_['den']} năm {year}"
        return ((n / d) * 100 if op == "share" else (1 - n / d) * 100), None
    if op == "avg_return":
        n, d1, d0 = x.line(spec_["num"], year), x.line(spec_["den"], year), x.line(spec_["den"], prev)
        if n is None or d1 is None or d0 is None or d1 + d0 <= 0:
            return None, f"thiếu {spec_['num']} hoặc {spec_['den']} hai năm {prev}, {year}"
        return n * 2 / (d1 + d0) * 100, None
    if op == "missing":
        return None, spec_["reason"]
    raise ValueError(f"luật tỷ số lạ: {op}")


def inputs_of(snap, state, phan="dinh_gia"):
    """Số của bài theo nhánh Z2 của job: mô hình L1 (Inputs), ZT-95 với khoá FA hiệu lực (ZtoolsInputs, chỉ bài Định giá của job cũ)
    hoặc định giá không dự phóng (KdpInputs). phan du_phong: chỉ phần dự phóng (chưa cần lựa chọn định giá). l1-v273: bất động sản có
    lượt L1 mà định giá không dự phóng (kdp.co_du_phong_l1): bài Dự phóng từ lượt L1, bài Định giá của nhánh không dự phóng."""
    z2 = state.get("z2") or {}
    engine = z2.get("engine")
    gia = phan != "du_phong"
    if engine == "ztools":
        if not gia:
            raise ValueError("nhánh ztools không có bài Dự phóng riêng (lô 39 không chạy ZT-95)")
        return ZtoolsInputs(snap, state)
    if engine == kdp.ENGINE and not (not gia and kdp.co_du_phong_l1(z2)):
        return KdpInputs(snap, state, gia=gia)
    return Inputs(snap, state, gia=gia)


PHAN = ("du_phong", "dinh_gia")


def role_of(phan):
    """Vai của bài: bài Dự phóng (vai du-phong, doc_id cũ của bài Z2) hay bài Định giá (vai dinh-gia, lô 39)."""
    return ROLE if phan == "du_phong" else ROLE_DG


def _table(title, src, head, rows):
    out = [f"| {title} [{src}] | " + " | ".join(head) + " |", "|---|" + "---:|" * len(head)]
    return out + [f"| {lab} [{src}] | " + " | ".join(cells) + " |" for lab, cells in rows]


def _bang_nam(x):
    """(metrics, {is, bs, cf: hàng}) của bảng năm (S2)."""
    metrics, tables = [], {}
    for part in ("is", "bs", "cf"):
        rows = []
        lines = list(x.fam.get(part) or [])
        if part == "bs" and any(y in getattr(x, "vay_bu", {}) for y in x.years):
            if not any(ident == "cash" for ident, _ in lines):
                lines.insert(0, ("cash", "Tiền và tương đương tiền"))
            lines.append(("cash_funding_st", "Vay ngắn hạn giả định để bù thiếu tiền"))
        for ident, lab in lines:
            cells = []
            for y in x.years:
                p = x.period(y)
                v = x.line(ident, y)
                metrics.append(_metric(f"{part}.{ident}", p or f"{y}F", "bn_vnd", v, "S2", lab,
                                       None if v is not None else x.texts["missing_line"].format(ident=ident, year=y)))
                cells.append(cell(v, "bn_vnd"))
            rows.append((lab, cells))
        tables[part] = rows
    return metrics, tables


def _ty_so(x, giu):
    """(hàng bảng, metrics) của các tỷ số theo luật flow.json mà giu(op) đúng: bài Dự phóng giữ tỷ số của mô hình dự phóng, bài Định giá
    giữ EPS, BVPS (công cụ định giá, S3)."""
    rows, metrics = [], []
    for ident, lab, rule in x.fam["ratio"]:
        if not giu(rule["op"]):
            continue
        values, unit = [], "%"
        for y in x.ratio_years:
            p = x.period(y) or f"{y}F"
            if rule["op"] in ("eps", "bvps"):
                v, unit = (x.eps(y) if rule["op"] == "eps" else x.bvps(y)), "vnd"
                if v is not None and p.endswith("F") and hasattr(x, "sau_co_tuc"):
                    value = Decimal(str(v))
                    if rule["op"] == "bvps":
                        value = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    v = float(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
                src = "S3" if p.endswith("F") and str(y) in (x.value.get(rule["op"]) or {}) else "S2"
                metrics.append(_metric(f"ratio.{ident}", p, unit, v, src, lab))
            elif rule["op"] == "dps":
                (v, src), unit = x.dps(y), "vnd"
                metrics.append(_metric(f"ratio.{ident}", p, unit, v, src, lab))
            else:
                adjusted = getattr(x, "sau_co_tuc", {})
                if ident == "roe" and rule["op"] == "ratio" and (adjusted.get(y) or adjusted.get(y - 1)):
                    v, why = _ratio_value(x, {"op": "avg_return", "num": "npat_parent", "den": "equity_parent"}, y)
                else:
                    v, why = _ratio_value(x, rule, y)
                src = "S2"
                if ident == "nim" and p.endswith("A") and (root := getattr(x, "snap", {}).get("bundle_dir")):
                    # Cùng số thực hiện và cùng nguồn với Bảng 2. Giữ NIM dự phóng của mô hình.
                    from lib import dinh_gia_v2
                    rec = dict(code="f2.fin.ratio.nim", value={p: None})
                    dinh_gia_v2.nim_nam([rec], root)
                    if rec["value"][p] is not None:
                        v, why, src = rec["value"][p], None, "S1"
                metrics.append(_metric(f"ratio.{ident}", p, unit, v, src, lab, why))
            values.append(v)
        rows.append((lab, row_cells(values, unit)))
        if rule["op"] == "eps":
            core = [x.eps_cot_loi(y) for y in x.ratio_years]
            if any(v is not None for v in core):
                lab = "EPS cốt lõi (đồng)"
                rows.append((lab, row_cells(core, "vnd")))
                metrics += [_metric("ratio.eps_core", x.period(y) or f"{y}F", "vnd", v, "S3", lab)
                            for y, v in zip(x.ratio_years, core) if v is not None]
    return rows, metrics


def _front(snap, role, doc_id, sources, tool_calls, refusals, depends, status, body):
    ticker, day = snap["ticker"], snap["data_as_of"]
    agent = spec(role)["agent"]
    return ["---", "schema: ti.research_md@1", f"doc_id: {doc_id}", f"agent: {agent}", f"agent_version: {DOC['version']}",
            f"ticker: {ticker}", f"sector_key: {snap.get('sector_key') or 'unknown_sector_key'}", f"data_as_of: {day}",
            f"trigger: {snap['trigger']}", f"status: {status}", "sources:",
            *["  - " + json.dumps(s, ensure_ascii=False, sort_keys=True) for s in sources],
            *(["tool_calls:", *tool_calls] if tool_calls else ["tool_calls: []"]),
            *(["refusals:", *["  - " + json.dumps(r, ensure_ascii=False, sort_keys=True) for r in refusals]] if refusals else ["refusals: []"]),
            *(["depends_on:", *[f'  - "{d}"' for d in depends]] if depends else ["depends_on: []"]),
            'review: {"reviewer": null, "state": "ai_draft"}', f"content_sha256: {body_sha256(body)}", "---"]


def _doc_id(snap, role, salt):
    agent = spec(role)["agent"]
    return f"{snap['ticker']}.{agent}.{snap['data_as_of'].replace('-', '')}.{hashlib.sha256(json.dumps(salt, sort_keys=True).encode()).hexdigest()[:8]}"


def build(snap, state, phan="dinh_gia"):
    """(markdown, doc_id, ti-data) của bài Dự phóng (phan du_phong) hoặc bài Định giá (phan dinh_gia)."""
    if phan not in PHAN:
        raise ValueError(f"phan phải là {' | '.join(PHAN)}")
    return _build_du_phong(snap, state) if phan == "du_phong" else _build_dinh_gia(snap, state)


def _build_du_phong(snap, state):
    """Bài Dự phóng (lô 39): chỉ phần dự phóng (bảng năm KQKD, cân đối, dòng tiền, tỷ số của mô hình dự phóng, cổ tức 12 tháng, cờ của
    mô hình). Không giá trị, không giá mục tiêu, không nhãn: các số đó ở bài Định giá của vai dinh-gia."""
    x = inputs_of(snap, state, "du_phong")
    day, ticker = snap["data_as_of"], snap["ticker"]
    metrics, tables = _bang_nam(x)
    ratio_rows, rm = _ty_so(x, lambda op: op not in ("eps", "bvps"))
    metrics += rm
    metrics.append(_metric("dps.cash_12m", day, "vnd", x.dps12, "S1", "Cổ tức tiền mặt 12 tháng gần nhất (PROVISIONAL D4)"))
    labels = [{"id": "dps.rule", "value": f"{DOC['dps_12m']['rule']} ({DOC['dps_12m']['status']})"}]
    if getattr(x, "vay_bu", {}):
        labels.append({"id": "bs.cash_funding_rule", "value": "PROVISIONAL", "source": "S2"})
    dividend_basis, dividend_flags = qm.dividend_basis(snap)
    flags = [f for f in (*(x.value.get("flags") or []), *dividend_flags) if f.get("code")]
    if flags:
        labels.append({"id": "model.flags", "value": ", ".join(f["code"] for f in flags), "source": "S2"})
    td = {"schema": "ti.research_data@1", "metrics": metrics, "labels": labels, "claims": [], "proposals": [], "refusals": []}
    head_years = [x.period(y) or f"{y}F" for y in x.years]
    ratio_head = [x.period(y) or f"{y}F" for y in x.ratio_years]
    y1, y2 = x.ratio_years[-2], x.ratio_years[-1]
    npat1, npat2 = x.line("npat_parent", y1), x.line("npat_parent", y2)
    conclusion = [f"- {x.texts['ngoai_pham_vi']}"] if x.texts.get("ngoai_pham_vi") else []
    if npat1 is not None and npat2 is not None:
        conclusion.append(f"- LNST công ty mẹ {'dự phóng ' if str(x.period(y2) or '').endswith('F') else ''}{x.period(y1)} là "
                          f"{full(npat1, 'bn_vnd')} [S2] và {x.period(y2)} là {full(npat2, 'bn_vnd')} [S2].")
    conclusion.append(f"- {TEXT_DP['ve_dinh_gia']}")
    cf_lines = (_table("Chỉ tiêu (tỷ đồng)", "S2", head_years, tables["cf"]) if tables["cf"]
                else [f"Không áp dụng: {x.fam.get('cf_missing') or 'mô hình L1 không có dòng tiền'}; không có số."])
    flag_lines = co_loi(flags, "S2") or ["Mô hình không gắn lưu ý nào [S2]."]
    v = x.value
    body = "\n".join([
        f"Data as of: {day}", "", "AI soạn · chưa duyệt", "",
        "## Kết luận", "", *conclusion, "",
        "## Kết quả kinh doanh", "", *_table("Chỉ tiêu (tỷ đồng)", "S2", head_years, tables["is"]), "",
        "## Bảng cân đối", "", *_table("Chỉ tiêu (tỷ đồng)", "S2", head_years, tables["bs"]), "",
        "## Lưu chuyển tiền tệ", "", *cf_lines, "",
        "## Chỉ số tài chính", "", *_table("Chỉ số", "S2", ratio_head, ratio_rows), "",
        x.texts.get("eps_note_dp") or TEXT_DP["eps_note"], "",
        "## Cổ tức", "",
        f"Cổ tức tiền mặt 12 tháng đến ngày dữ liệu: {full(x.dps12, 'vnd')} [S1]"
        + (f" (ngày giao dịch không hưởng quyền {', '.join(x.dps12_dates)})" if x.dps12_dates else "")
        + f". {dividend_basis}" + x.dividend_note(), "",
        "## Cờ của mô hình", "", *flag_lines, "",
        "## Phản chứng và giới hạn", "",
        x.texts.get("limits_dp") or TEXT_DP["limits"], "",
        "## Nguồn", "",
        f"- [S1] snapshot dữ liệu {ticker} ngày {day}, hash {snap['hash']} (cổ tức: dividends.csv).",
        (f"- [S2] lượt mô hình L1 {x.run_id} ({FLOW['z2']['quick_model']['source']}), view table và ratios." if x.run_id else
         "- [S2] BCTC năm đã công bố trong snapshot (fundamentals_annual.csv), chỉ năm thực hiện; không có lượt dự phóng."), "",
        "```json ti-data", *tidata_text(td), "```", ""])
    doc_id = _doc_id(snap, ROLE, ["du_phong", x.run_id, x.family, x.dps12, snap.get("hash"), DOC["version"],
                                 getattr(x, "sau_co_tuc", {}), getattr(x, "vay_bu", {}), flags])
    sources = [s for s in x.sources(v) if s["id"] in ("S1", "S2")]
    tool_calls = ['  - {"tool": "quick_model_forecast", "status": "ok"}'] if x.run_id else []
    front = _front(snap, ROLE, doc_id, sources, tool_calls, [], [], "complete", body)
    return "\n".join(front) + "\n" + body, doc_id, td


def bang_lich_su(rows, z2):
    """In một mẫu theo phiên. Dữ kiện cuối tháng vẫn được chuyển riêng cho F2."""
    if not rows:
        return []
    out = _table("Bội số của chính mã, 5 năm theo phiên", "S3",
                 ["Hiện tại", "Mức thấp của 5 năm qua", "Trung vị 5 năm theo phiên", "Mức cao của 5 năm qua"], rows)
    pe_note = ((z2.get("boi_so_5_nam") or {}).get("pe") or {}).get("basis_note")
    if pe_note:
        out += ["", pe_note + " [S3]"]
    return out + [""]


def _so_sanh(state, v, day):
    """(metrics, hàng bảng, nguồn S6 hoặc None, câu thiếu): bội số so với lịch sử 5 năm (mốc của công cụ định giá: L1 ở trạng thái Z2
    `boi_so_5_nam`, nhánh không dự phóng ở giá trị) và so với nhóm so sánh (dữ kiện pc.* của gói ZT-71 vai dinh-gia, chỉ số so sánh, không
    có FA2)."""
    metrics, rows, missing = [], [], []
    hist = (state.get("z2") or {}).get("boi_so_5_nam") or {}
    kd = v.get("boi_so_5_nam") or {}
    if kd and not hist:
        hist = {"pb": {"p10": kd.get("p10"), "p50": kd.get("p50"), "p90": kd.get("p90"), "today": kd.get("hom_nay")}}
    for m, name in (("pe", "P/E"), ("pb", "P/B")):
        h = hist.get(m) or {}
        cells = []
        for k in ("today", "p10", "p50", "p90"):
            val = _f(h.get(k))
            metrics.append(_metric(f"lich_su.{m}.{k}", day, "x", val, "S3", f"{name} 5 năm của chính mã: "
                                   + {"today": "hiện tại", "p10": "mức thấp của 5 năm qua", "p50": "mức giữa của 5 năm qua",
                                      "p90": "mức cao của 5 năm qua"}[k]))
            cells.append(cell(val, "x"))
        if any(c != "—" for c in cells):
            rows.append((f"{name} (lần)", cells))
    if not rows:
        missing.append("công cụ định giá không có mốc bội số 5 năm của chính mã")
    peer = (state.get("z2") or {}).get("so_sanh_nhom") or {}
    if not peer.get("nguon") and (state.get(ROLE_DG) or {}).get("pack"):  # trạng thái Z2 chưa ghi đủ (job có gói sa-dinh-gia): đọc gói
        from lib import so_sanh_nhom
        got = so_sanh_nhom.tu_goi(state[ROLE_DG]["pack"], day)
        peer = got if got.get("facts") else peer
    prow, srcs, by, moi = [], [], {}, {}
    if peer.get("facts"):
        for f in peer["facts"]:  # mỗi công cụ của gói một nguồn mới S6, S7… (theo thứ tự gặp)
            if f.get("source") not in moi:
                moi[f.get("source")] = f"S{6 + len(moi)}"
                info = (peer.get("nguon") or {}).get(f.get("source")) or {"hash": peer.get("hash"), "ref": peer.get("ref")}
                srcs.append({"as_of": peer.get("as_of"), "hash": info.get("hash") or "", "id": moi[f.get("source")], "kind": "tool",
                             "ref": info.get("ref") or "sa_pack"})
        by = {f["id"]: {**f, "source": moi[f.get("source")]} for f in peer["facts"]}
        for f in by.values():  # mọi dữ kiện so sánh nhóm (cả pc.<cột>.peer.<MÃ>), vị trí bội số 5 năm: F2 đọc như từ bài ZT-71 cũ
            metrics.append(_metric(f["id"], f.get("period"), f.get("unit"), f.get("value"), f["source"], f.get("label") or f["id"]))
        for col, name in (("pe", "P/E (lần)"), ("pb", "P/B (lần)"), ("roe_ttm_pct", "ROE 4 quý (%)")):
            vals = []
            for k in ("subject", "median", "percentile"):
                f = by.get(f"pc.{col}.{k}")
                val = f.get("value") if f else None
                unit = "%" if k == "percentile" or col.endswith("_pct") else "x"
                vals.append(cell(_f(val), "%" if unit == "%" else "x"))
            if any(c != "—" for c in vals):
                prow.append((name, vals))
    if not prow:
        missing.append(peer.get("ly_do") or "chưa có số so sánh nhóm của lần chạy")
    # Vị trí bội số so với 5 năm của chính mã theo công cụ chu kỳ của gói (cùng cửa sổ ZT-71 cũ: trung vị, trung bình, độ lệch chuẩn).
    vi_tri = []
    for name, now, med, mean, sig in (("P/E", ("val.pe_now", "cp.valuation.pe.value"), "val.pe_median_5y", "val.pe_mean_5y",
                                       "val.pe_sigma"),
                                      ("P/B", ("val.pb_now",), "val.pb_median_5y", None, "val.pb_sigma")):
        f_now = next((by[i] for i in now if i in by), None)
        cells = [cell(_f(f_now["value"]), "x") if f_now else "—", cell(_f(by[med]["value"]), "x") if med in by else "—",
                 cell(_f(by[mean]["value"]), "x") if mean and mean in by else "—",
                 show(by[sig]["value"], 1) if sig in by else "—"]
        if any(c != "—" for c in cells):
            src = next((by[i]["source"] for i in (*now, med, mean, sig) if i and i in by), "S6")
            vi_tri.append((src, (f"{name} (lần; độ lệch chuẩn)", cells)))
    return metrics, rows, prow, srcs, missing, peer.get("peer_table"), vi_tri


# Lô 43 (PROVISIONAL): câu của bài Định giá cho bậc ngoài rổ (lib/phu_thi_truong.py); lý do không chứa chữ số (tầng A).
MO_TA_B = ("điểm khuyến nghị = tổng lợi suất kỳ vọng + 0,25 × mức rẻ so với lịch sử P/E năm năm của chính mã (mã ngoài rổ theo dõi chính)")
LY_DO_C_BAI = {"bds": "doanh nghiệp bất động sản cần định giá theo từng dự án, bài này chưa có phần đó",
               "lo": "công ty lỗ trong bốn quý gần nhất nên bội số lợi nhuận chưa dùng được để xếp hạng",
               "thieu_lai": "chưa đủ số lợi nhuận bốn quý gần nhất hoặc P/E hiện tại để xếp hạng",
               "thieu_fa3": "chưa có giá trị cơ bản từ mô hình dự phóng",
               "thieu_kc1": "chưa có mục tiêu kỹ thuật nên chưa ghép được giá mục tiêu",
               "thieu_ta": "chưa có mục tiêu kỹ thuật nên chưa ghép được giá mục tiêu",
               "bo_fa3": "chưa đủ lịch sử định giá của chính mã nên không dùng giá trị cơ bản",
               "khac": "mã chưa đủ điều kiện xếp hạng"}
# Lô 4 (PROVISIONAL, cờ FA3_BO_CHUA_DU_LICH_SU): lý do không có giá mục tiêu (không chữ số, tầng A) và câu mở mục giá của bài Định giá.
LY_DO_BO_FA3 = ("không dùng giá trị cơ bản vì chưa đủ lịch sử định giá của chính mã và phương pháp còn lại cho giá trị quá xa giá; chỉ có giá "
                "tham khảo theo phân tích kỹ thuật")
GIOI_THIEU_BO_FA3 = ("Lượt này không có giá mục tiêu 12 tháng: giá trị cơ bản không dùng (lý do ở phần Kết luận). Giá tham khảo 12 tháng bằng "
                     "mục tiêu kỹ thuật, độ tin cậy thấp, chưa kiểm chứng, không phải giá mục tiêu.")


def phep_cong_b(t, kc_ls):
    """Phép cộng của điểm bậc B trước chặn ngược phía: 'tổng lợi suất + 0,25 × mức rẻ so với lịch sử = điểm'."""
    goc = t + phu_thi_truong.w_re() * kc_ls
    return f"{nhan_diem._pct(t)} + {nhan_diem.vn(phu_thi_truong.w_re(), 2)} × {nhan_diem._pct(kc_ls)} = {nhan_diem._pct(goc)}"


# Lô 43d (PROVISIONAL, flow.json z2.phu_thi_truong.diem_bac_b.cach = hang_4): điểm bậc B theo mức rẻ tổng hợp, không còn là tổng lợi suất.
MO_TA_B_HANG = ("điểm khuyến nghị = 0,5 × (mức rẻ tổng hợp − 50%); mức rẻ tổng hợp là trung bình bốn mức so với các công ty có lãi ngoài "
                "rổ: E/P, tỷ suất cổ tức, giá trị cơ bản so với giá, P/E so với năm năm của chính mã (mã ngoài rổ theo dõi chính)")


def phep_cong_hang(hang_tb, diem_tho, he_so=None):
    """Phép tính của điểm bậc B theo mức rẻ tổng hợp trước chặn ngược phía: '0,5 × (85,4% − 50%) = 17,7%'."""
    he = phu_thi_truong.he_so_hang() if he_so is None else he_so
    return f"{nhan_diem.vn(he, 1)} × ({nhan_diem.vn(hang_tb * 100)}% − 50%) = {nhan_diem._pct(diem_tho)}"


def _co_tuc_dinh_gia(x, snap):
    """Dùng cùng chuỗi DPS quy đổi và cùng ngày cuối kỳ với F2 v2."""
    from pathlib import Path
    from lib.dinh_gia_v2 import actions, dividend_forecast, dividends

    day = snap["data_as_of"]
    if not label.PHAT_LAI_G87:
        rows = {x.period(y): x.dps(y) for y in x.ratio_years if (x.period(y) or "").endswith("F")}
        series = {k: v for k, (v, _) in rows.items()}
        if series and snap.get("bundle_dir"):
            bundle = Path(snap["bundle_dir"])
            series = dividends(bundle, series, actions(bundle, day), day)
        period, cash = dividend_forecast(series, day)
        if cash is not None:
            return cash, rows[period][1], f"Cổ tức tiền mặt 12 tháng tới theo dự phóng {period}"
        if snap.get("bundle_dir"):
            from lib.dinh_gia_v2 import read_json, securities, securities_cash
            bundle = Path(snap["bundle_dir"])
            if securities(read_json(bundle / "profile.json")):
                cash, reason = securities_cash(bundle, day)
                if cash is not None:
                    return cash, "S1", reason
    # Bài không có dự phóng chỉ ghi nhận số lịch sử, ghi rõ cửa sổ.
    return x.dps12, "S1", "Cổ tức tiền mặt 12 tháng gần nhất (PROVISIONAL D4)"


def _build_dinh_gia(snap, state):
    """Bài Định giá (lô 39, vai dinh-gia): khung số do code dựng (giá mục tiêu, phương pháp, FA3, TA, khoảng, nhãn theo điểm, độ rẻ tương
    đối, cờ thị trường, bội số so với lịch sử 5 năm và nhóm, bội số tại giá ngày chốt) cộng các ô agent viết ở op choose (lý do chọn,
    phản biện, nhận định). Không có FA2. ti-data giữ đúng id của bài Z2 (hop-dong/z2-ti-data.md) cho F2, tổng hợp, KB."""
    x = inputs_of(snap, state, "dinh_gia")
    day, ticker = snap["data_as_of"], snap["ticker"]
    metrics, proposals, labels = [_metric("close", day, "vnd", x.close, "S1", "Giá đóng cửa ngày dữ liệu")], [], []
    eps_rows, rm = _ty_so(x, lambda op: op in ("eps", "bvps"))
    metrics += rm
    share_note = GHI_CHU_CO_PHIEU if x.family in ("bank", "nonfinancial", "real_estate", kdp.ENGINE) else ""
    if share_note:
        labels.append({"id": "eps.share_basis_note", "value": share_note, "source": "S3"})
    per_share = {(e["id"], e["period"]): e["value"] for e in rm}
    mult_rows = {"pe": [], "pb": []}
    for y in x.ratio_years:
        p = x.period(y) or f"{y}F"
        for m, metric in (("pe", "ratio.eps"), ("pb", "ratio.bvps")):
            base = per_share.get((metric, p))
            v_ = x.close / base if base and base > 0 else None
            why_m = x.texts.get("mult_missing") if base is None and p.endswith("F") and x.texts.get("mult_missing") else "EPS hoặc BVPS không dương"
            metrics.append(_metric(f"mult.{m}", p, "x", v_, "S3", "P/E tại giá ngày chốt" if m == "pe" else "P/B tại giá ngày chốt",
                                   None if v_ is not None else why_m))
            mult_rows[m].append(cell(v_, "x"))
    x.dps12, dps_source, dps_rule = _co_tuc_dinh_gia(x, snap)
    metrics.append(_metric("dps.cash_12m", day, "vnd", x.dps12, dps_source, dps_rule))
    # ------------------------------------------------------------------------------------------------ giá, phương pháp
    v = x.value
    fa3 = float(v["value_per_share"])
    tp_ok = x.tp is not None
    # Lô 43 (PROVISIONAL, lib/phu_thi_truong.py): bậc của lượt (rổ 100 mã A; ngoài rổ A, B hoặc C); bậc C ngoài rổ không có giá mục tiêu.
    from lib.f2_data import bundle_dir
    snap_b = {**snap, "bundle_dir": bundle_dir(snap)}
    run_id = x.z2.get("run_id") or ""
    mot_lan = x.price.get("khoan_mot_lan") or qm.khoan_mot_lan(snap, run_id)
    bac = phu_thi_truong.cua_job(snap_b, {**state, "z2": {**x.z2, "co_khoan_mot_lan": bool(mot_lan)}})
    bac_c = bool(bac and bac.get("bac") == "C" and not bac.get("trong_ro"))
    # Lô 4 (PROVISIONAL): lượt bỏ FA3 (cờ FA3_BO_CHUA_DU_LICH_SU): không có giá mục tiêu; giá tham khảo 12 tháng = mục tiêu kỹ thuật (mã rổ:
    # bậc B nhánh U, nhãn theo điểm của rổ tính trên giá tham khảo; mã ngoài rổ: Chưa xếp hạng). Không in FA3, phương pháp như số đã dùng.
    bo = phu_thi_truong.bo_fa3(v) or phu_thi_truong.bo_fa3(x.price)
    gia_ref = _f(bac.get("gia_tham_khao")) if bo and bac else None
    # Lý do thiếu giá: note_vi là câu mô tả cách ghép giá (có "trường hợp 3", "D1"), không phải lý do; dùng nó thì tầng A bắt A2 và bài Z2
    # không lưu được ở mọi mã chưa có TA (VPL 27/11/2026). Lý do ở đây không chứa chữ số.
    tp_reason = None if tp_ok else (LY_DO_BO_FA3 if bo else None) or (LY_DO_C_BAI.get(bac.get("ly_do"), LY_DO_C_BAI["khac"]) if bac_c else None) \
        or (x.price.get("refused") or ("thiếu mục tiêu kỹ thuật của vai PTKT nên chưa ghép được giá; giá trị cơ bản vẫn giữ"
                                       if x.price.get("ta") is None else "chưa có giá của Z2"))
    up = (x.tp / x.close - 1) * 100 if tp_ok else None
    total = label.total_return(x.tp, x.close, x.dps12) * 100 if tp_ok else None
    # lô 4, mã rổ bỏ FA3: tiềm năng tăng giá, tổng lợi suất và nhãn tính trên giá tham khảo (như F2), không ghi vào id của giá mục tiêu
    up_ref = (gia_ref / x.close - 1) * 100 if gia_ref is not None and not bac_c else None
    total_ref = label.total_return(gia_ref, x.close, x.dps12) * 100 if up_ref is not None else None

    def prop(ident, unit, value, source, lab, **extra):
        e = {"id": ident, "label": lab, "period": extra.pop("period", None), "unit": unit, "value": value,
             "state": "ok" if value is not None else "missing", "source": source if value is not None else None, **extra}
        if value is None:
            e["reason"] = tp_reason
        proposals.append(e)

    prop("target_price", "vnd", x.tp, "S4", "Giá mục tiêu 12 tháng (Z2, trường hợp 3)", basis="12m", layer="z2_case3")
    prop("upside", "%", up, "S4", "Upside so với giá đóng cửa", layer="z2_case3")
    prop("total_return", "%", total, "S4", "Tổng lợi suất 12 tháng gồm cổ tức tiền", layer="z2_case3")
    prop("fa3", "vnd", None if bo else fa3, "S3", x.texts["fa3_label"], layer="z2_case3")  # lô 4: FA3 không dùng thì không xuất
    rng = v.get("range") or {}
    for k in ("low", "high"):
        if rng.get(k) is not None and not bo:
            prop(f"fa3.range.{k}", "vnd", float(rng[k]), "S3", f"Khoảng FA3 ({'thấp' if k == 'low' else 'cao'})", basis=rng.get("basis") or "")
    for k, lab in (("fa", "fa3"), ("ta", "ta")):
        if x.weights.get(k) is not None and not bo:
            prop(f"method_weight.{lab}", "%", float(x.weights[k]) * 100, "S4", f"Tỷ trọng {lab.upper()} trong giá 12 tháng", layer="z2_case3")
    if x.ta is not None:
        prop("ta_target", "vnd", x.ta, "S4", "Mục tiêu kỹ thuật dùng cho giá 12 tháng", basis="target_3m")
    if cap := x.price.get("thu_hep"):
        prop("ta_goc", "vnd", cap["ta_goc"], "S4", "Mục tiêu kỹ thuật trước điều chỉnh")
    if bo and gia_ref is not None and not bac_c:  # lô 4, mã rổ: giá tham khảo (bậc C ngoài rổ ghi ở dưới như mọi mã chưa xếp hạng)
        prop("gia_tham_khao", "vnd", gia_ref, "S4", "Giá tham khảo 12 tháng (mục tiêu kỹ thuật; chưa kiểm chứng, không phải giá mục tiêu)")
        prop("gia_tham_khao.upside", "%", up_ref, "S4", "Tiềm năng tăng giá theo giá tham khảo")
        prop("gia_tham_khao.total_return", "%", total_ref, "S4", "Tổng lợi suất 12 tháng theo giá tham khảo, gồm cổ tức tiền")
    if bo:
        prop("bo_fa3.ty_le_gia", "x", _f(bo.get("ty_le_gia")), "S3", "Giá trị của phương pháp còn lại so với giá (không dùng)")
        if (bo.get("pb") or {}).get("n") is not None:
            prop("bo_fa3.so_phien_pb", "phiên", float(bo["pb"]["n"]), "S1", "Số phiên P/B của chính mã trong cửa sổ năm năm")
    names = METHOD_NAMES
    if (v.get("bvps_dung") or {}).get("bvps_bds"):
        names = {**names, kdp.PP: "P/B trung vị 5 năm × " + x.texts["base_word"]}
    # P/B theo ROE, thu nhập thặng dư: bội số là P/B tương đương (`pb_implied` của công cụ = giá trị / BVPS 12 tháng tới), cơ sở là BVPS
    # 12 tháng tới; F2 in hai số này ở bảng cách tính giá mục tiêu.
    bvf = x.bvps_forward() if any(m.get("pb_implied") not in (None, "") for m in v.get("methods") or []) else None
    shown = [{**m, "multiple": m["pb_implied"], "base": bvf} if m.get("pb_implied") not in (None, "") else m for m in v.get("methods") or []]
    for m in ([] if bo else shown):  # lô 4: phương pháp đã tính nhưng không dùng không vào dữ kiện (Tổng hợp, F2 không đọc như giá trị)
        implied = m.get("pb_implied") not in (None, "")
        parts = (("weight", "%", 100, "tỷ trọng"), ("multiple", "x", 1, "P/B tương đương" if implied else "bội số"),
                 ("base", "vnd", 1, "BVPS 12 tháng tới" if implied else x.texts.get("base_word", "cơ sở 12 tháng tới (EPS hoặc BVPS)")),
                 ("value", "vnd", 1, "giá trị mỗi cổ phiếu"))
        for k, unit, scale, word in parts:
            if m.get(k) not in (None, ""):
                prop(f"method.{m['id']}.{k}", unit, float(m[k]) * scale, "S3", f"{names.get(m['id'], m['id'])}: {word}", layer="z2_case3")
    refs = reference_rows(v)
    for r in refs:
        for k, word in (("low", "mức thấp"), ("high", "mức cao"), ("today", "tại bội số hiện tại")):
            if r[k] is not None:
                prop(f"ref.{r['id']}.{k}", "vnd", r[k], "S3", f"{names.get(r['id'], r['id'])} (tham khảo, không dùng để tính giá): {word}")
    info, co_tt = (state.get("z2") or {}).get("nhan_theo_diem"), (state.get("z2") or {}).get("co_thi_truong")
    # Nhãn theo điểm (lô 38): tổng lợi suất + beta × độ rẻ tương đối so với rổ; khoá tắt hoặc job chưa đo thì nhãn cũ theo tổng lợi suất.
    t_nhan = total if tp_ok else total_ref  # lô 4: mã rổ bỏ FA3 xếp nhãn theo điểm của rổ trên giá tham khảo (như F2)
    kq = nhan_diem.ket_qua(ticker, t_nhan / 100 if t_nhan is not None else None, info, x.tp if tp_ok else gia_ref, x.close, bac=bac)
    from lib.tong_hop_z2 import quyet_dinh_phat_hanh
    q = quyet_dinh_phat_hanh(snap_b, fa3 if not bo else None, cap["ta_goc"] if cap else x.ta, bool(mot_lan), run_id=run_id)
    watch = q["theo_doi"]
    rec = q["trang_thai_nhan"] or kq["nhan"]
    branch, why = label.title_branch(rec)
    if q["ly_do_chan"]:
        why = " ".join(q["ly_do_chan"])
    for key, val in (("rec.chan_phat_hanh", why if q["chan_phat_hanh"] else None),
                     ("rec.phap_ly", q["phap_ly"].get("co")), ("rec.co_lech", q["co_lech"])):
        if val:
            labels.append({"id": key, "value": val})
    theo_ro = kq["theo_diem"] and kq.get("bac") != "B"  # nhãn theo điểm so với rổ (bậc A); bậc B tính điểm theo lịch sử P/E của chính mã
    hang_b = kq.get("bac") == "B" and kq.get("cach_diem") == "hang_4"  # lô 43d: điểm theo mức rẻ tổng hợp
    if kq.get("bac") == "B":
        labels.append({"id": "rec.nhan_theo_diem", "value": MO_TA_B_HANG if hang_b else MO_TA_B, "source": "S4"})
        labels.append({"id": "rec.do_tin_cay", "value": kq.get("do_tin") or "trung bình", "source": "S4"})
        goc = (bac["diem_tho"] if hang_b else total / 100 + phu_thi_truong.w_re() * (bac.get("kc_ls") or 0.0)) * 100
        if hang_b:
            proposals.append({"id": "nhan.muc_re_tong_hop", "label": "Mức rẻ tổng hợp (trung bình bốn mức so với các công ty có lãi ngoài rổ)",
                              "period": None, "unit": "%", "value": bac["hang_tb"] * 100, "state": "ok", "source": "S4"})
        for ident, unit, val, word, src in (("nhan.diem", "%", kq["diem"] * 100,
                                             "Điểm của nhãn (0,5 × (mức rẻ tổng hợp − 50%))" if hang_b else
                                             "Điểm của nhãn (tổng lợi suất + hệ số × mức rẻ so với lịch sử)", "S4"),
                                            ("nhan.diem_truoc_chan", "%", goc if kq.get("chan") else None,
                                             "Điểm trước khi giữ Trung lập vì giá mục tiêu ngược phía", "S4"),
                                            ("nhan.do_re_lich_su", "%", (bac.get("kc_ls") or 0.0) * 100,
                                             "Mức rẻ so với lịch sử P/E 5 năm của chính mã (0,5 − vị trí P/E hiện tại)", "S1"),
                                            ("nhan.vi_tri_pe", "%", None if bac.get("vi_tri_pe") is None else bac["vi_tri_pe"] * 100,
                                             "Tỷ lệ phiên trong 5 năm có P/E thấp hơn P/E hiện tại", "S1"),
                                            ("nhan.pe_hom_nay", "x", bac.get("pe_hom_nay"), "P/E hiện tại (P/E của FIIN ngày dữ liệu)", "S1")):
            if ident == "nhan.diem_truoc_chan" and val is None:
                continue
            e = {"id": ident, "label": word, "period": None, "unit": unit, "value": val, "state": "ok" if val is not None else "missing",
                 "source": src if val is not None else None}
            if val is None:
                e["reason"] = "chưa đủ lịch sử P/E của chính mã nên mức rẻ so với lịch sử bằng không"
            proposals.append(e)
    if bac_c:
        labels.append({"id": "rec.chua_xep_hang", "value": bac.get("ly_do_ngan") or "", "source": "S4"})
        if bac.get("gia_tham_khao") is not None:
            prop("gia_tham_khao", "vnd", bac["gia_tham_khao"], "S4", "Giá tham khảo 12 tháng (chưa kiểm chứng, không phải giá mục tiêu)")
    if bo:  # lô 4: giá tham khảo theo mục tiêu kỹ thuật, độ tin cậy thấp (mã rổ)
        labels.append({"id": "rec.bo_fa3", "value": LY_DO_BO_FA3, "source": "S3"})
        if gia_ref is not None and not bac_c:
            labels.append({"id": "rec.do_tin_cay", "value": bac.get("do_tin") or "thấp", "source": "S4"})
    if theo_ro:
        labels.append({"id": "rec.nhan_theo_diem", "value": nhan_diem.mo_ta(), "source": "S5"})
        for ident, unit, val, word in (("nhan.diem", "%", kq["diem"] * 100, "Điểm của nhãn (tổng lợi suất + hệ số × độ rẻ tương đối)"),
                                       ("nhan.lech_hop_ly", "%", nhan_diem.lech_hop_ly(kq["kc"]) * 100,
                                        "P/B hiện tại so với P/B hợp lý theo ROE của rổ (dương: cao hơn)"),
                                       ("nhan.do_re", "%", kq["kc"] * 100 if info.get("co_so") else None,
                                        "Mức rẻ tương đối dùng để tính điểm (logarit của P/B hợp lý ÷ P/B hiện tại)"),
                                       ("nhan.pb_hom_nay", "x", info.get("pb_hom_nay"), "P/B hiện tại (P/B của FIIN ngày dữ liệu)"),
                                       ("nhan.pb_hop_ly", "x", info.get("pb_hop_ly"), "P/B hợp lý theo ROE của rổ"),
                                       ("nhan.roe_ttm", "%", None if info.get("roe_ttm") is None else info["roe_ttm"] * 100,
                                        nhan_diem.ROE_TEN),
                                       ("nhan.ty_le_re_hon", "%", None if info.get("ty_le_re_hon") is None else info["ty_le_re_hon"] * 100,
                                        "Tỷ lệ mã trong rổ có mức rẻ tương đối thấp hơn")):
            e = {"id": ident, "label": word, "period": None, "unit": unit, "value": val, "state": "ok" if val is not None else "missing",
                 "source": "S5" if val is not None else None}
            if val is None:
                e["reason"] = info.get("ghi_chu_bai") or "chưa lấy được số của rổ nên mức rẻ tương đối bằng 0"
            proposals.append(e)
        for c in kq["co"]:
            labels.append({"id": "rec.co_nhan", "value": c["code"], "source": "S5"})
    if co_tt:
        labels.append({"id": "rec.co_thi_truong", "value": co_tt.get("co"), "source": "S1"})
    if q["chan_khuyen_nghi"]:
        labels.append({"id": "rec.trang_thai_phat_hanh", "value": rec, "source": "S4"})
    if kq["theo_diem"] and kq["nhan"]:
        labels.append({"id": "rec.label_tinh_toan", "value": kq["nhan"], "source": "S4"})
    if rec:
        labels.append({"id": "rec.label", "value": rec, "source": "S4"})
    if watch:
        labels.append({"id": "rec.theo_doi", "value": watch["ly_do"]})
    labels.append({"id": "rec.title_branch", "value": branch, "source": "S4"})
    if why:
        labels.append({"id": "rec.title_reason", "value": why})
    if x.texts.get("eps_basis"):
        labels.append({"id": "eps.basis", "value": x.texts["eps_basis"], "source": "S3"})
    labels.append({"id": "dps.rule", "value": dps_rule})
    dividend_basis, dividend_flags = qm.dividend_basis(snap)
    value_flags = [*(v.get("flags") or []), *dividend_flags, *qm.multiple_display_flags(snap, state, v)]
    if config.LO9F_Q["q2"]["bat"]:
        value_flags = [f for f in value_flags if f.get("code") != "NPAT_GROWTH_ONE_YEAR"]
    if run_id.startswith("qmt:") and not any(f.get("code") == "NPAT_GROWTH_ONE_YEAR" for f in value_flags):
        value_flags += qm.co_nam_ngoai_lai(snap, run_id)
    if not bo:
        value_flags += qm.value_gap_flags(fa3, x.ta)
    chi_tiet_mot_lan = []
    if mot_lan:
        src = "S2" if x.family == kdp.ENGINE else "S3"
        labels.append({"id": "rec.khoan_mot_lan", "value": qm.CO_KHOAN_MOT_LAN, "source": src})
        value_flags.append({"code": qm.CO_KHOAN_MOT_LAN, "text": qm.CAU_KHOAN_MOT_LAN})
        if bac and bac.get("do_tin") and not any(e["id"] == "rec.do_tin_cay" for e in labels):
            labels.append({"id": "rec.do_tin_cay", "value": bac["do_tin"], "source": "S4"})
        for e in mot_lan:
            for loai, ky, ten in (("thuc_te", e["quy"], "thực tế"), ("du_phong", e["quy_du_phong"], "dự phóng")):
                metrics.append(_metric(f"khoan_mot_lan.{e['dong']}.{loai}", ky, "bn_vnd", e[loai], src, f"{e['ten']} {ten}"))
            chi_tiet_mot_lan.append(f"- {e['ten']} {e['quy']} đạt {show(e['thuc_te'], 2)} tỷ đồng [{src}]. "
                                    f"Dự phóng {e['quy_du_phong']} là {show(e['du_phong'], 2)} tỷ đồng [{src}].")
    if q.get("a3"):
        from lib import a3

        for e in q["a3"]:
            for key, period in (("thuc_te", e["ky"]), ("du_phong", e["nam_du_phong"])):
                metrics.append(_metric(f"a3.{e['dong']}.{e['ky']}.{key}", period, "bn_vnd", e[key], "S3", e["ten"]))
            chi_tiet_mot_lan.append("- " + a3.cau_khoan(e, " [S3]"))
    value_flags = list({f["code"]: f for f in value_flags if f.get("code")}.values())
    flags = [f.get("code") for f in value_flags if f.get("code")]
    if flags:
        labels.append({"id": "model.flags", "value": ", ".join(flags), "source": "S3"})
    refusals = [] if tp_ok else [{"field": "giá mục tiêu 12 tháng", "reason": tp_reason, "scope": "section", "section": "Giá mục tiêu 12 tháng"}]
    so_metrics, hist_rows, peer_rows, s_goi, so_missing, peer_table, _ = _so_sanh(state, v, day)
    metrics += so_metrics
    td = {"schema": "ti.research_data@1", "metrics": metrics, "labels": labels, "claims": [], "proposals": proposals, "refusals": refusals,
          **({"peer_table": peer_table} if peer_table else {})}
    if len(shown) == 1 and not bo:
        from lib.co_neo import danh_gia
        method = shown[0]
        if notes := danh_gia(snap_b["bundle_dir"], day, method.get("id"), method.get("base"), x.ta, x.tp):
            td["co_neo"] = notes
    s6 = next((s for s in s_goi if s["id"] == (next((m["source"] for m in so_metrics if m["id"].startswith("pc.")), None))), None)
    # ------------------------------------------------------------------------------------------------ thân bài
    ratio_head = [x.period(y) or f"{y}F" for y in x.ratio_years]
    conclusion = []
    ref = " (tham khảo)" if q["chan_khuyen_nghi"] else ""
    cho = tp_ok and rec == label.WATCH_LABEL
    if cho:
        # Giữ khóa kỹ thuật để F2 đối chiếu giá gốc của mô hình.
        for proposal in proposals:
            if proposal["id"] == "target_price":
                proposal.update(label="Giá tham khảo 12 tháng", layer="cho_ra_soat")
    ai = x.texts.get("ai_word") or "đề xuất của AI"  # nhánh không dự phóng: số do công cụ tính, không phải lựa chọn của AI
    if watch:
        conclusion.append(f"- Tạm theo dõi, không kết luận. {watch['ly_do'].rstrip('.')}.")
    for cau in q["ly_do_chan"]:
        if not watch or cau != watch["ly_do"]:
            conclusion.append(f"- {cau}")
    if mot_lan and bac and bac.get("do_tin") and bac.get("bac") != "B":
        conclusion.append(f"- Độ tin cậy của định giá ở mức {bac['do_tin']}.")
    if bo:  # lô 4: câu lý do bỏ FA3 (số kèm dấu nguồn)
        conclusion.append(f"- Không có giá mục tiêu 12 tháng. {phu_thi_truong.cau_bo_fa3(bo, nguon=True)}")
    if bac_c:
        conclusion.append(f"- {label.CHUA_XEP_HANG}: {tp_reason}."
                          + (f" Giá tham khảo 12 tháng {full(bac['gia_tham_khao'], 'vnd')} [S4], chưa kiểm chứng, {ai}."
                             if bac.get("gia_tham_khao") is not None else ""))
    if tp_ok or up_ref is not None:
        if tp_ok and ref:
            conclusion.append(f"- Giá tham khảo 12 tháng là {full(x.tp, 'vnd')} [S4], cần rà soát trước khi sử dụng, {ai}.")
        elif tp_ok:
            conclusion.append(f"- Giá mục tiêu 12 tháng là {full(x.tp, 'vnd')} [S4], tiềm năng tăng giá {sac_thai.chi(up)}{full(up, '%')} [S4] so với giá "
                              f"đóng cửa {full(x.close, 'vnd')} [S1] ngày {ngay_vn(day)}, {ai}.")
            muc = "chỉ đạt" if sac_thai.chi(total) else "là"
            conclusion.append(f"- Tổng lợi suất kỳ vọng 12 tháng gồm cổ tức tiền {full(x.dps12, 'vnd')} [{dps_source}] {muc} {full(total, '%')} [S4], {ai}.")
        else:  # lô 4, mã rổ bỏ FA3: giá tham khảo = mục tiêu kỹ thuật; nhãn theo điểm của rổ tính trên giá này
            total = total_ref  # các câu nhãn dưới đây đọc tổng lợi suất của giá tham khảo (id của giá mục tiêu vẫn trống)
            conclusion.append(f"- Giá tham khảo 12 tháng là {full(gia_ref, 'vnd')} [S4], bằng mục tiêu kỹ thuật, độ tin cậy "
                              f"{bac.get('do_tin') or 'thấp'}, chưa kiểm chứng; tiềm năng tăng giá {sac_thai.chi(up_ref)}{full(up_ref, '%')} [S4] so với giá đóng "
                              f"cửa {full(x.close, 'vnd')} [S1] ngày {ngay_vn(day)}.")
            muc = "chỉ đạt" if sac_thai.chi(total_ref) else "là"
            conclusion.append(f"- Tổng lợi suất kỳ vọng 12 tháng theo giá tham khảo, gồm cổ tức tiền {full(x.dps12, 'vnd')} [{dps_source}], {muc} "
                              f"{full(total_ref, '%')} [S4].")
        if q["chan_khuyen_nghi"] and not kq["nhan"] == label.WATCH_LABEL:
            if kq.get("diem") is not None and kq.get("theo_diem"):
                conclusion.append(f"- Điểm tham khảo là {full(kq['diem'] * 100, '%')} [S4].")
        elif kq.get("bac") == "B":
            vt = bac.get("vi_tri_pe")
            nums = [f"tổng lợi suất kỳ vọng {sac_thai.chi(total)}{full(total, '%')} [S4]",
                    f"mức rẻ so với lịch sử {full((bac.get('kc_ls') or 0.0) * 100, '%')} [S1]"
                    + (f" (P/E hiện tại cao hơn {full(vt * 100, '%')} [S1] số phiên trong năm năm qua)" if vt is not None else
                       " (chưa đủ lịch sử P/E nên bằng không)" if not (bac.get("pe_hom_nay") is not None and bac["pe_hom_nay"] <= 0) else
                       " (P/E hiện tại không dương)"),
                    f"điểm = {phep_cong_b(total / 100, bac.get('kc_ls') or 0.0)} [S4]"]
            if kq.get("cach_diem") == "hang_4":  # lô 43d: điểm theo mức rẻ tổng hợp, tổng lợi suất chỉ để hiện (câu trên đã ghi)
                nums = [f"mức rẻ tổng hợp {full(bac['hang_tb'] * 100, '%')} [S4] so với các công ty có lãi ngoài rổ (E/P, tỷ suất cổ tức, "
                        "giá trị cơ bản so với giá, P/E so với năm năm của chính mã)", nums[1],
                        f"điểm = {phep_cong_hang(bac['hang_tb'], bac['diem_tho'], bac.get('he_so_diem'))} [S4]"]
            conclusion.append(f"- Xếp hạng {rec} theo điểm khuyến nghị, độ tin cậy {kq.get('do_tin') or 'trung bình'} (mã ngoài rổ theo dõi "
                              "chính): " + "; ".join(nums) + f", {ai}.")
            if kq.get("chan"):
                conclusion.append(f"- Điểm vượt ngưỡng nhưng giá mục tiêu ngược phía so với giá hiện tại, nên điểm giữ ở {full(kq['diem'] * 100, '%')} "
                                  "[S4] (Trung lập).")
        elif kq["theo_diem"]:
            nums = [f"Tổng lợi suất kỳ vọng {sac_thai.chi(total)}{full(total, '%')} [S4]"]
            if info.get("pb_hom_nay") is not None and info.get("pb_hop_ly") is not None:
                comparison = nhan_diem.so_voi_hop_ly(kq["kc"])
                nums.append(f"{comparison} [S5] (lần lượt {full(info['pb_hom_nay'], 'x')} [S5] và {full(info['pb_hop_ly'], 'x')} [S5])")
                if info.get("roe_ttm") is not None:
                    nums.append(f"P/B hợp lý tính theo {nhan_diem.ROE_TEN} {full(info['roe_ttm'] * 100, '%')} [S5]")
                    if any(m.get("id") in ("pb", "pb_cong_bo_p50") for m in v.get("methods") or []):
                        nums.append("P/B mục tiêu theo lịch sử của chính mã [S3]. P/B hợp lý ước từ ROE so với rổ [S5]")
            else:
                note = info.get("ghi_chu_bai") or "chưa lấy được số của rổ nên mức rẻ tương đối bằng 0"
                nums.append(note[:1].upper() + note[1:].rstrip("."))
            nums.append(f"Điểm = {nhan_diem.phep_cong(total / 100, kq['kc'], kq['diem'])} [S5]")
            if info.get("ty_le_re_hon") is not None:
                nums.append(f"Cổ phiếu rẻ hơn {full(info['ty_le_re_hon'] * 100, '%')} [S5] số mã trong rổ")
            # "Khuyến nghị Mua" bị tầng A chặn (gate.BANNED "khuyến nghị mua"): bài Định giá ghi "Xếp hạng <nhãn> theo điểm khuyến nghị".
            conclusion.append(f"- Xếp hạng {rec} theo điểm khuyến nghị. " + ". ".join(nums) + ".")
            conclusion += [f"- Lưu ý giới hạn mô hình: {c['text'].replace('giá mục tiêu', 'giá tham khảo') if bo else c['text']} [S5]."
                           for c in kq["co"]]
    elif not bo:
        conclusion.append(f"- THIẾU ĐẦU VÀO: giá mục tiêu 12 tháng — {tp_reason}.")
    if bo:  # lô 4: giá trị đã tính của phương pháp còn lại chỉ để đối chiếu, không phải giá trị cơ bản
        conclusion.append(f"- Giá trị theo {names.get(bo.get('phuong_phap'), bo.get('phuong_phap') or 'phương pháp còn lại')} là "
                          f"{full(fa3, 'vnd')} [S3], không dùng để tính giá.")
    else:
        conclusion.append(f"- {x.texts['fa3_line'].format(ref=ref)} là {full(fa3, 'vnd')} [S3], {ai}"
                          + (f", khoảng {full(float(rng['low']), 'vnd')} [S3] đến {full(float(rng['high']), 'vnd')} [S3]." if rng.get("low") else "."))
    if co_tt:
        conclusion.append(f"- Trạng thái thị trường (chỉ để tham khảo, không đổi giá {'tham khảo' if bo or cho else 'mục tiêu'} và khuyến nghị): "
                          f"{co_thi_truong.cau(co_tt)} [S1].")
    if cap:
        conclusion.append(f"- Do chênh lệch lớn với giá trị cơ bản, mục tiêu kỹ thuật dùng để tính giá được điều chỉnh "
                          f"từ {full(cap['ta_goc'], 'vnd')} [S4] về {full(x.ta, 'vnd')} [S4].")
    price_rows = []
    if bo:  # lô 4: giá tham khảo = mục tiêu kỹ thuật (100%), không ghép giá trị cơ bản
        price_rows.append(("Mục tiêu kỹ thuật", [cell(x.ta, "vnd"), "100,0" if x.ta is not None else "—"]))
        price_rows.append(("Giá tham khảo 12 tháng (không phải giá mục tiêu)", [cell(_f(bac.get("gia_tham_khao")) if bac else None, "vnd"),
                                                                                 "100,0" if bac and bac.get("gia_tham_khao") is not None else "—"]))
    elif x.weights:
        price_rows.append((x.texts["price_row_fa3"], [cell(fa3, "vnd"), cell(float(x.weights.get("fa", 0)) * 100, "%")]))
        price_rows.append(("Mục tiêu kỹ thuật", [cell(x.ta, "vnd"), cell(float(x.weights.get("ta", 0)) * 100, "%")]))
    if not bo:
        price_rows.append((f"Giá 12 tháng{ref}" if ref else "Giá 12 tháng (trường hợp 3)", [cell(x.tp, "vnd"), "100,0" if tp_ok and x.weights else "—"]))
    method_rows = [(names.get(m["id"], m["id"]), [cell(float(m["weight"]) * 100, "%"), cell(_f(m.get("multiple")), "x"), cell(_f(m.get("base")), "vnd"),
                                      cell(_f(m.get("value")), "vnd")]) for m in shown]
    ref_lines_pe = []
    if len(shown) == 1 and shown[0]["id"] in ("pe", "pb") and not bo:
        from lib.dinh_gia_v2 import cau_he_so, cong_thuc_pe, hai_lop, quy_doi_pe, tang_truong_cu, vn
        m = shown[0]
        basis = dict(method=m["id"], target_multiple=_f(m.get("multiple")), base_value=_f(m.get("base")),
                     multiple_basis=dict(params=dict(can_cu_fa=v.get("can_cu_fa"))))
        growth = None
        if m["id"] == "pe" and not (x.z2.get("ma_tran") or {}).get("c1f2") and x.z2.get("boi_so_5_nam"):
            growth = tang_truong_cu(x.rows.get("npat_parent") or {})
        layers = hai_lop(basis, x.z2, bank=x.family == "bank", growth=growth)
        if layers["pe_muc_tieu"]:
            pe, eps = layers["pe_muc_tieu"], layers["eps_4_quy"]
            method_rows[0][1][1:3] = [cell(pe, "x"), cell(eps, "vnd")]
            if ((x.z2.get("ma_tran") or {}).get("moc") or {}).get("pe") != "nhom_cung_pham_vi":
                ref_lines_pe = [cong_thuc_pe(layers) + " [S3]"]
            conclusion.append(f"- P/E mục tiêu {vn(pe)} lần × EPS bốn quý {vn(eps, 0)} đồng. "
                              + quy_doi_pe(basis) + " [S3]")
        if factor := cau_he_so(layers, x.family == "bank"):
            conclusion.append("- " + factor + " [S3]")
    reasons = [f"- {names.get(m['id'], m['id'])}: {ly_do_co_ky_eps(chu_noi_bo.sach(m.get('reason', '').strip())[0])} [S3]" for m in v.get("methods") or []
               if m.get("reason") and chu_noi_bo.sach(m["reason"].strip())[0]]
    if (v.get("bvps_dung") or {}).get("bvps_bds"):
        reasons = [f"- {v['methods'][0]['reason']} [S3]"]
    if ref_lines_pe:
        # Đã quy đổi một lần ở kết luận. Giữ số gốc theo phiên trong phần giải thích.
        reasons = [re.sub(r"Bội số áp dụng là [\d,]+ lần, quy đổi từ trung vị 5 năm theo phiên ([\d,]+) lần "
                          r"chia cho một cộng tốc độ tăng trưởng kép LNST công ty mẹ ([−-]?[\d,]+)%",
                          r"P/E trung vị 5 năm theo phiên là \1 lần. LNST công ty mẹ tăng trưởng kép \2% mỗi năm",
                          line) for line in reasons]
    if any(qm.anchored_to_current(m) and qm.CURRENT_MULTIPLE_NOTE not in (m.get("reason") or "") for m in shown):
        reasons.append(f"- {qm.CURRENT_MULTIPLE_NOTE} [S3]")
    ref_lines = []
    for r in refs:
        ends = [full(x_, "vnd") for x_ in (r["low"], r["high"]) if x_ is not None]
        how = ("bội số từ mức thấp đến mức cao của 5 năm qua" if r["kind"] == "multiple"
               else "các cặp hệ số beta và tăng trưởng dài hạn giả định của công cụ")
        bits = [f"{' đến '.join(ends)} theo {how}"] if ends else []
        if r["today"] is not None:
            bits.append(f"{full(r['today'], 'vnd')} tại bội số hiện tại")
        ref_lines.append(f"- {names.get(r['id'], r['id'])}: " + "; ".join(bits) + " [S3]")
    pb_text = phan_bien(v)
    if pb_text:
        ref_lines.append(f"- Lý do chỉ dùng tham khảo: {pb_text} [S3]")
    if ref_lines:
        ref_lines = ["", "Phương pháp khác (tham khảo, không dùng để tính giá; đề xuất của AI):", *ref_lines]
    nd = chu_noi_bo.sach(" ".join(str(v.get("nhan_dinh") or "").split()))[0] or ""
    nhan_dinh_lines = ([f"- {nd} [S3]"] if nd else [f"- {x.texts.get('khong_nhan_dinh') or TEXT_DG['khong_nhan_dinh']}"])
    so_lines = bang_lich_su(hist_rows, x.z2)
    if peer_rows:
        so_lines += [*_table("So với nhóm so sánh", s6["id"] if s6 else "S6", ["Mã", "Trung vị ngành", "Cao hơn bao nhiêu % số mã cùng ngành"],
                             peer_rows), ""]
    so_lines += [f"THIẾU ĐẦU VÀO: {m}." for m in so_missing]
    # Cơ sở BVPS đã có ở phần phương pháp. Giữ cờ trong dữ liệu và in mọi cảnh báo dự phòng.
    flag_lines = co_loi([f for f in value_flags if f.get("code") != "BVPS_12_THANG"], "S3") or ["Định giá không gắn lưu ý nào [S3]."]
    body = "\n".join([
        f"Data as of: {day}", "", "AI soạn · chưa duyệt", "",
        "## Kết luận", "", *conclusion, "",
        "## Giá tham khảo 12 tháng" if cho else "## Giá mục tiêu 12 tháng", "",
        GIOI_THIEU_BO_FA3 if bo else "Giá và lợi suất dưới đây dùng để tham khảo." if ref else x.texts["price_intro"], "",
        *_table("Thành phần", "S4", ["Giá trị (đồng/cp)", "Tỷ trọng (%)"], price_rows), "",
        *([f"Tiềm năng tăng giá {full(up, '%')} [S4] so với giá đóng cửa {full(x.close, 'vnd')} [S1]. Tổng lợi suất kỳ vọng gồm cổ tức tiền "
           f"12 tháng {full(total, '%')} [S4], {ai}."] if tp_ok else
          [f"Không có giá mục tiêu 12 tháng: {tp_reason}."
           + (f" Tiềm năng tăng giá theo giá tham khảo {full(up_ref, '%')} [S4] so với giá đóng cửa {full(x.close, 'vnd')} [S1]; tổng "
              f"lợi suất kỳ vọng gồm cổ tức tiền 12 tháng {full(total_ref, '%')} [S4]." if up_ref is not None else "")] if bo else
          [f"THIẾU ĐẦU VÀO: giá mục tiêu 12 tháng — {tp_reason}."]), *([dividend_basis + " [S1]"] if dividend_basis else []), "",
        "## Phương pháp định giá", "",
        *(["Phương pháp đã tính nhưng không dùng để tính giá (lý do ở phần Kết luận):", ""] if bo else []),
        *_table("Phương pháp", "S3", ["Tỷ trọng (%)", "Bội số (lần)", "Cơ sở (đồng/cp)", "Giá trị (đồng/cp)"], method_rows), "", *ref_lines_pe,
        x.texts.get("reasons_head", "Lý do chọn của AI (đề xuất của AI):"), *reasons, *ref_lines, "",
        "## Bội số so với lịch sử và nhóm so sánh", "", *so_lines, "",
        "## Bội số tại giá ngày chốt", "",
        *_table("Chỉ tiêu", "S3", ratio_head, [*eps_rows, ("P/E (lần)", mult_rows["pe"]), ("P/B (lần)", mult_rows["pb"])]), "",
        f"Bội số tính tại giá đóng cửa {full(x.close, 'vnd')} [S1] ngày {ngay_vn(day)}. "
        + " ".join(filter(None, (share_note, x.texts["eps_note"]))), "",
        "## Nhận định", "", *nhan_dinh_lines, "",
        "## Cờ của định giá", "", *flag_lines, *chi_tiet_mot_lan, "",
        "## Phản chứng và giới hạn", "",
        x.texts["limits"], "",
        "## Nguồn", "",
        *x.source_lines(v, ticker, day),
        *([f"- [S5] số của rổ {info.get('ro')} ngày {day} (FIIN BALANCE_SHEET, INCOME_STATEMENT, RATIO_TTM_DAILY; {info.get('tep') or '—'}): "
           f"hồi quy ln(P/B) theo ROE 4 quý trên {(info.get('hoi_quy') or {}).get('n') or 0} mã."] if theo_ro else []),
        *[f"- [{s['id']}] {s['ref']} của gói so sánh của lần chạy (so sánh nhóm, vị trí bội số 5 năm), không có giá ruleset hay FA2."
           for s in s_goi], "",
        "```json ti-data", *tidata_text(td), "```", ""])
    extra = [info.get("kc"), info.get("rows_sha256"), kq.get("nhan"), kq.get("diem")] if theo_ro else []
    if bac and not bac.get("trong_ro"):  # lô 43: bậc ngoài rổ đổi nội dung bài
        extra += [bac.get("bac"), kq.get("nhan"), kq.get("diem"), bac.get("gia_tham_khao")]
    if bo:  # lô 4: bỏ FA3 đổi nội dung bài (giá tham khảo, câu lý do)
        extra += ["bo_fa3", gia_ref, bo.get("cau")]
    if mot_lan:
        extra += [mot_lan, q["chan_phat_hanh"], (bac or {}).get("do_tin")]
    if q.get("a3"):
        extra.append(q["a3"])
    if td.get("co_neo"):
        extra.append(td["co_neo"])
    doc_id = _doc_id(snap, ROLE_DG, ["dinh_gia"] + x.salt(v) + extra + ([co_tt.get("co")] if co_tt else []) + [nd, eps_rows, flags]
                     + [s["hash"] for s in s_goi])
    sources = x.sources(v)
    if theo_ro:
        ro_file = os.path.join(config.ROOT, info["tep"]) if info.get("tep") else None
        sources.append({"as_of": day, "hash": _sha(ro_file) if ro_file and os.path.exists(ro_file) else "", "id": "S5", "kind": "gbq",
                        "ref": f"rổ {info.get('ro')} ngày {day}"})
    sources += s_goi
    want = x.depends_roles() | {ROLE}
    depends = [state[r]["doc_id"] for r in sorted(state) if r in ROLES and r != ROLE_DG and (state[r] or {}).get("passed")
               and (state[r] or {}).get("doc_id") and r in want]
    front = _front(snap, ROLE_DG, doc_id, sources, x.tool_calls(tp_ok), refusals, depends, "complete" if tp_ok else "partial", body)
    return "\n".join(front) + "\n" + body, doc_id, td


def _depends_roles():
    """Vai mà bài Z2 họ L1 đọc tệp của gói: share basis và kết quả kỹ thuật (flow.json z2.inputs; FA2 không dùng cho FA3)."""
    return {FLOW["z2"]["inputs"][k]["from"] for k in ("share_basis", "ta_score")}


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def publish_doc(snap, phan="dinh_gia"):
    """Dựng bài Dự phóng (phan du_phong, vai du-phong) hoặc bài Định giá (phan dinh_gia, vai dinh-gia), kiểm tầng A, lưu kho research và
    portal/ như bài của các vai; trả {doc_id, published, defects, summary}."""
    sid = snap["snapshot_id"]
    role = role_of(phan)
    state = job.run_state(sid)
    markdown, doc_id, td = build(snap, state, phan)
    if phan == "dinh_gia":
        job.update_state(sid, "z2", co_khoan_mot_lan=any(e["id"] == "rec.khoan_mot_lan" for e in td.get("labels") or []))
    defects, _ = check(snap, role, markdown)
    if defects:
        job.update_state(sid, role, doc_id=doc_id, passed=False, failed=True, built_by_code=True, defects=defects[:8])
        return {"doc_id": doc_id, "published": None, "defects": defects[:8]}
    published, error = publish(snap, role, markdown, replace=True)
    if error:
        job.update_state(sid, role, doc_id=doc_id, passed=False, failed=True, built_by_code=True, defects=[error])
        return {"doc_id": doc_id, "published": None, "defects": [error]}
    tom_tat = summary(td)
    job.update_state(sid, role, built_by_code=True, renders=0, refused=False, defects=None, skipped=None,
                     **({"summary": tom_tat} if phan == "dinh_gia" else {}))
    if phan == "dinh_gia":  # lô lln10: demo trọng số FA-TA ghi song song vào dữ liệu Z2 (state), KHÔNG vào bài, F2 hay ô chữ
        pv = {e["id"]: e.get("value") for part in ("metrics", "proposals") for e in td.get(part) or []}
        job.update_state(sid, "z2", demo_trong_so=demo_trong_so.khoi(snap.get("bundle_dir") or "", snap["data_as_of"], pv.get("fa3"),
                                                                    pv.get("ta_target"), pv.get("close")))
    return {"doc_id": published["doc_id"], "published": published, "defects": None, "summary": tom_tat}


def summary(td):
    """Các số chính của bài Z2 để node du-phong báo lại đúng nguyên văn (giá, upside, tổng lợi suất, cổ tức, nhãn)."""
    val = {e["id"]: e.get("value") for part in ("metrics", "proposals") for e in td.get(part) or [] if e.get("period") in (None,) or
           e["id"] in ("close", "dps.cash_12m")}
    lab = {e["id"]: e.get("value") for e in td.get("labels") or []}
    out = {"target_price": val.get("target_price"), "close": val.get("close"), "upside_pct": val.get("upside"),
           "total_return_pct": val.get("total_return"), "dps_12m": val.get("dps.cash_12m"), "fa3": val.get("fa3"),
           "label": lab.get("rec.trang_thai_phat_hanh") or lab.get("rec.label"), "title_branch": lab.get("rec.title_branch"), "theo_doi": lab.get("rec.theo_doi")}
    # Lô 38: nhãn theo điểm (khi có) và cờ thị trường (chỉ hiển thị).
    if out["label"] == label.WATCH_LABEL and out["target_price"] is not None:
        out.update(gia_tham_khao=out["target_price"], target_price=None, upside_pct=None, total_return_pct=None)
    if val.get("method_weight.ta") is not None and val.get("method_weight.fa3") is not None:
        out["weights"] = {"fa": val["method_weight.fa3"] / 100, "ta": val["method_weight.ta"] / 100}
    if lab.get("rec.nhan_theo_diem"):
        out.update(nhan_theo_diem=lab["rec.nhan_theo_diem"], diem_pct=val.get("nhan.diem"), lech_hop_ly_pct=val.get("nhan.lech_hop_ly"),
                   pb_hom_nay=val.get("nhan.pb_hom_nay"), pb_hop_ly=val.get("nhan.pb_hop_ly"), roe_ttm_pct=val.get("nhan.roe_ttm"),
                   ty_le_re_hon_pct=val.get("nhan.ty_le_re_hon"), co_nhan=lab.get("rec.co_nhan"))
    if lab.get("rec.co_thi_truong"):
        out["co_thi_truong"] = lab["rec.co_thi_truong"]
    # Lô 43: độ tin cậy (bậc B), chưa xếp hạng và giá tham khảo (bậc C ngoài rổ).
    if lab.get("rec.do_tin_cay"):
        out["do_tin_cay"] = lab["rec.do_tin_cay"]
    if lab.get("rec.khoan_mot_lan"):
        out["co_khoan_mot_lan"] = lab["rec.khoan_mot_lan"]
    if lab.get("rec.chan_phat_hanh"):
        out.update(chan_phat_hanh=True, reason=lab["rec.chan_phat_hanh"])
    if "rec.chua_xep_hang" in lab:
        out.update(chua_xep_hang=lab["rec.chua_xep_hang"], gia_tham_khao=val.get("gia_tham_khao"))
    if "rec.bo_fa3" in lab:  # lô 4: không dùng FA3, giá tham khảo = mục tiêu kỹ thuật (không phải giá mục tiêu)
        out.update(bo_fa3=lab["rec.bo_fa3"], gia_tham_khao=val.get("gia_tham_khao"), gia_tham_khao_upside_pct=val.get("gia_tham_khao.upside"))
    return out


def after_lock(snap):
    """Nhánh ztools sau khoá FA (forecast_flow khi ZT-95 xong, fa_lock_run, op doc): khoá hiệu lực và có giá 12 tháng thì ghi giá đó
    và giá trị FA3 vào trạng thái Z2 (price_12m, value: cùng chỗ nhánh L1 ghi, để F2 và run report đọc như mọi mã), rồi dựng bài Z2
    (Dự phóng) cùng khuôn bài L1; không thì vai du-phong ghi lý do bỏ qua. Trả {doc_id, published, defects, summary} hoặc
    {doc_id: None, skipped}. Lỗi dựng bài báo cạnh kết quả, không làm hỏng Z2 hay khoá FA."""
    sid = snap["snapshot_id"]
    state = job.run_state(sid)
    z2, lock = state.get("z2") or {}, state.get("fa_lock") or {}
    price = lock.get("price_12m") or {}
    if z2.get("engine") != "ztools" or z2.get("status") != "done":
        return {"doc_id": None, "published": None, "skipped": "Z2 nhánh ztools chưa xong"}
    if lock.get("lock_status") != "active" or _f(price.get("tp")) is None:
        why = (f"Z2 nhánh ztools xong, khoá FA {lock.get('lock_status') or 'chưa chạy'}"
               + (f", giá 12 tháng: {price.get('refused')}" if price.get("refused") else "") + ": chưa có bài Z2")
        skip(snap, why)
        return {"doc_id": None, "published": None, "skipped": why}
    tp_doc, tp_file = lock_target_file(snap, price)
    job.update_state(sid, "z2", price_12m=lock_price(price, tp_doc, tp_file))
    try:
        x = ZtoolsInputs(snap, job.run_state(sid))
        job.update_state(sid, "z2", value={k: x.value.get(k) for k in ("value_per_share", "range", "methods", "flags", "decided_by",
                                                                      "lock_id")})
        return publish_doc(snap)
    except Exception as error:  # noqa: BLE001
        why = f"{type(error).__name__}: {error}"
        job.update_state(sid, ROLE, passed=False, failed=True, built_by_code=True, defects=[why[:300]])
        return {"doc_id": None, "published": None, "defects": [why[:300]]}


def skip(snap, why, phan="du_phong"):
    """Không ra bài (không áp dụng, bị từ chối): state của vai (du-phong hay dinh-gia theo phan) ghi lý do để run report và F2 nêu phần
    thiếu."""
    job.update_state(snap["snapshot_id"], role_of(phan), passed=False, failed=False, built_by_code=True, skipped=why)
