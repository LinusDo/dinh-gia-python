"""Nhánh định giá không dự phóng của Z2 (02/12/2026, PROVISIONAL, lô 38; khoá flow.json z2.khong_du_phong).

Mã chứng khoán, bảo hiểm (COM_TYPE_CODE CK, BH hay company_type SECURITIES, INSURANCE) và bất động sản (ICB 86xx hay sector_key
realestate) mà mô hình L1 từ chối vì họ không hỗ trợ (FAMILY_UNSUPPORTED) thì Z2 định giá bằng một phương pháp tất định, không dự phóng,
không gọi mô hình (`pb_cong_bo_p50`, phương pháp đầu của thực đơn ba ngành này; chủ dự án chốt thực đơn DX: không RNAV, DCF, SOTP, P/EV).
Lô 39: node du-phong ghi ba họ này ngoài phạm vi mô hình dự phóng, node dinh-gia (valuation_flow op start) định giá không dự phóng ngay;
không còn nhánh ZT-95. Mã khác bị từ chối (ORGANIZATION rỗng, COM_TYPE_CODE lạ) không vào nhánh này.

G206B: bất động sản ICB 8633 dùng P/B trung vị 5 năm × BVPS 12 tháng tới. Giữ lượt L1 để lấy vốn từng năm.
Khi dự phóng không đủ điều kiện, quay về BVPS hiện tại và ghi lý do. Với BVPS hiện tại, công thức là:

    giá trị = trung vị P/B 5 năm của chính mã × BVPS, BVPS = giá ngày dữ liệu ÷ P/B của FIIN ngày dữ liệu (RTD25)
            = giá × P50 ÷ P/B hôm nay (cùng một cơ sở P/B của FIIN).

- Chuỗi P/B: valuation_history.csv của bundle (FIIN ANL_V_METRIC_DAILY PB_TTM theo ngày, từ 01/01 của năm dữ liệu − 6; cùng tệp công cụ
  định giá L1 đọc mốc bội số, nhưng tính ở đây nên không cần lượt L1). Cửa sổ 5 năm kết thúc ngày dữ liệu như công cụ định giá L1 (P50
  nội suy tuyến tính, Decimal, 4 chữ số). Đủ lịch sử khi cửa sổ có từ `phien_toi_thieu` (250) phiên P/B dương, như
  valuation_tool.history (min_days); không đủ thì không định giá.
- BVPS: giá đóng cửa ngày dữ liệu ÷ P/B của FIIN (RTD25, valuation_daily.csv của bundle, phiên cuối tới ngày dữ liệu; không có thì phiên
  đó của valuation_history.csv). Lý do: P50 lấy từ chuỗi P/B của FIIN, số cổ phiếu FIIN dùng có thể khác số trên BCTC (HCM: RTD3 1.371,9
  triệu cổ phiếu, BSA80 ứng 1.080,8 triệu). BVPS sổ sách (vốn chủ của cổ đông công ty mẹ của quý cuối trong fundamentals_quarterly.csv
  ÷ số cổ phiếu của share basis) giữ để đối chiếu: lệch quá `lech_bvps_ghi_chu` (2%) thì ghi chú, không chặn. Không có P/B của FIIN thì
  dùng BVPS sổ sách, ghi chú. BVPS không dương (P/B của FIIN không dương) thì không định giá.
- G214: trước khi định giá, đối chiếu số FIIN cùng phiên để sửa tiền phát hành bị bỏ sót hoặc tính trùng.
- Luật kiểm: giá trị ngoài `khoang_gia_tri` (0,2–3) lần giá ngày dữ liệu thì không định giá (một phương pháp, không có phương pháp kế tiếp).

Giá trị đi tiếp như FA3 của L1: lớp chuẩn của ZT-27 (valuation_layer.result@1, `lop_chuan`), trường hợp 3 ghép theo cấu hình giá trị cơ bản và mục tiêu
kỹ thuật (qm.price_12m); thiếu mục tiêu kỹ thuật thì giá 12 tháng missing, giữ giá trị (B10). Bài Z2 dựng bằng code (z2doc.KdpInputs), cờ
KHONG_DU_PHONG. Không định giá được thì không có giá mục tiêu, lý do ghi ở trạng thái Z2. Backtest: thư mục 32-backtest-5-moc-acbs100-20261201
(BAO-CAO-DINH-GIA-BDS-CK-BH-02-12.md, BAO-CAO-CAP-NHAT-THUC-DON-02-12.md). Cùng đầu vào cho cùng kết quả.
"""
import csv
from pathlib import Path
from statistics import mean, stdev
import datetime as dt
import hashlib
import json
import os
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

from lib import bv_fiin, config, job, qm, ztools
from lib.roles import FLOW

CFG = FLOW["z2"].get("khong_du_phong") or {}
ENGINE = "khong_du_phong"
PP = CFG.get("phuong_phap") or "pb_cong_bo_p50"
PHUONG_PHAP = (PP,)  # cong_cu của thực đơn ngành chỉ tính ở nhánh này, không bao giờ ở lượt L1
CO = CFG.get("co") or "KHONG_DU_PHONG"
TEN = "P/B trung vị 5 năm × BVPS theo P/B của FIIN"
DRAFT = "z2.khong_du_phong.json"
# Khoá của kết quả ghi vào trạng thái Z2 (value), như nhánh L1 cộng số của nhánh này.
VALUE_KEYS = ("fa_du_phong", "ly_do_fa", "value_per_share", "range", "methods", "flags", "decided_by", "needs_review", "phan_bien", "tham_khao", "luat_thuc_don",
              "bvps_cong_bo", "bvps_dung", "boi_so_5_nam", "shares_million", "shares_source", "eps", "bvps")  # eps, bvps: chỉ khi có lượt L1
GHI_CHU_GIA = ("Giá 12 tháng của Z2: giá trị định giá không dự phóng (P/B trung vị 5 năm × BVPS theo P/B của FIIN) × trọng số trường hợp 3, "
               "ghép mục tiêu kỹ thuật. Đây là giá mục tiêu của mọi bản (quyết định D1, 30/11/2026); giá ruleset đã tắt.")
H26 = "nhánh ztools chỉ chạy cho họ COMPANY (H-26)"


class KhongDinhGia(Exception):
    """Nhánh không định giá được: mã lý do (THIEU_LICH_SU, THIEU_BCTC, BVPS_KHONG_DUONG, NGOAI_KHOANG, THIEU_SO_CO_PHIEU, THIEU_GIA)
    và câu lý do."""

    def __init__(self, code, why):
        super().__init__(f"{code}: {why}")
        self.code, self.why = code, why


def bat():
    return bool(CFG.get("bat"))


NHOM = {"com_type": {"CK": "chứng khoán", "BH": "bảo hiểm"}, "company_type": {"SECURITIES": "chứng khoán", "INSURANCE": "bảo hiểm"},
        "icb_dau": {"86": "bất động sản"}, "sector_key": {"realestate": "bất động sản"}, **(CFG.get("ap_dung_cho") or {})}
LY_DO_BDS = "chủ dự án chốt thực đơn DX: bất động sản định giá không dự phóng, không dùng kết quả dcf, sotp, nav của ZT-95"


def nhom(snap):
    """Họ của nhánh ('chứng khoán', 'bảo hiểm', 'bất động sản') theo COM_TYPE_CODE, ICB của ORGANIZATION (đã lưu ở op start), company_type
    và sector_key của snapshot; None khi mã không thuộc ba họ (kể cả ORGANIZATION rỗng)."""
    try:
        org = qm.organization(snap)
    except Exception:  # noqa: BLE001 - không đọc được ORGANIZATION thì chỉ xét snapshot
        org = {}
    ct, icb = str(org.get("com_type_code") or "").strip().upper(), str(org.get("icb_code") or "").strip()
    icb = icb.zfill(4) if icb.isdigit() else icb
    for key, val in (("com_type", ct), ("company_type", str(snap.get("company_type") or "").upper())):
        if val in NHOM[key]:
            return NHOM[key][val]
    for dau, ten in NHOM["icb_dau"].items():
        if icb.startswith(dau):
            return ten
    for field in ("sector_key", "runtime_sector_key", "forecast_sector_key"):
        if snap.get(field) in NHOM["sector_key"]:
            return NHOM["sector_key"][snap[field]]
    return None


BDS = CFG.get("bds_co_du_phong") or {}
# Câu lý do (lời thường, một câu dưới 25 chữ, không dấu chấm cuối): bài Định giá, lý do của phương pháp, cờ KHONG_DU_PHONG.
CAU_BDS = BDS.get("cau") or "Kiểm định mười hai cách dùng dự phóng để định giá bất động sản chưa cách nào tốt hơn bền vững"


L1_LOI = "L1_KHONG_DUNG_DUOC"  # route của bất động sản khi lượt L1 bị từ chối hay lỗi (forecast_flow.du_phong_start về đường cũ)


def gom_nganh(ticker, path=None):
    """Cột gom_nganh của mã trong references/tham-so-ma.csv (quyết định của chủ dự án gom hẳn mã về một ngành: bối cảnh và nhánh giá trị,
    việc 14, 09/12/2026; VPL = realestate); None khi không có."""
    path = path or config.TICKER_PARAMS
    t = str(ticker or "").strip().upper()
    if not t or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if (r.get("ma") or "").strip().upper() == t:
                return (r.get("gom_nganh") or "").strip() or None
    return None


def bds_giu(snap):
    """l1-v273 (khoá bds_co_du_phong): mã bất động sản định giá theo nhánh này dù L1 có dự phóng; False khi khoá hay nhánh tắt. Nhóm ngành
    theo ICB của ORGANIZATION (tiền tố `icb_dau` của bất động sản, 86xx), đúng tập mã trước đây L1 từ chối và đi nhánh này; không xét
    sector_key (mã ICB khác mà sector_key realestate, vd PPH ICB 3763, vẫn định giá bằng L1 như hiện nay)."""
    if not (bat() and BDS.get("bat")):
        return False
    if gom_nganh(snap.get("ticker")) == "realestate":
        # việc 14 (09/12/2026): mã họ Vin ngoài ICB 86xx (VPL) gom về bất động sản như VIC, VHM, VRE (cột gom_nganh của tham-so-ma.csv).
        # Chưa đủ phiên P/B của cửa sổ 5 năm (VPL 27/11/2026: 237/250 phiên) thì giữ đường định giá L1 như trước tới khi đủ, để mã không mất
        # giá mục tiêu.
        try:
            lich_su_pb(os.path.join(snap.get("bundle_dir") or "", CFG.get("lich_su") or "valuation_history.csv"), snap["data_as_of"])
        except (KhongDinhGia, KeyError):
            return False
        return True
    try:
        icb = str(qm.organization(snap).get("icb_code") or "").strip()
    except Exception:  # noqa: BLE001 - không đọc được ORGANIZATION thì không giữ (đường L1 như mã khác)
        return False
    icb = icb.zfill(4) if icb.isdigit() else icb
    return any(icb.startswith(dau) for dau, ten in NHOM["icb_dau"].items() if ten == "bất động sản")


def co_du_phong_l1(z2):
    """Trạng thái Z2 của nhánh này mà mã có lượt dự phóng L1 (bất động sản, l1-v273): engine khong_du_phong, run_id của lượt L1, dự phóng
    xong."""
    z2 = z2 or {}
    return z2.get("engine") == ENGINE and bool(z2.get("run_id")) and (z2.get("du_phong") or {}).get("status") == "xong"


def ap_dung(route, snap=None):
    """Nhánh chạy cho mã mà mô hình L1 từ chối vì họ không hỗ trợ (route của qm.family bắt đầu bằng một mã của `ma_tu_choi`) VÀ thuộc
    chứng khoán, bảo hiểm, bất động sản (nhom), khi khoá bật."""
    if not (bat() and bool(route) and any(str(route).startswith(c) for c in CFG.get("ma_tu_choi") or ["FAMILY_UNSUPPORTED"])):
        return False
    return snap is None or nhom(snap) is not None


def ho_cua(route):
    """Tên họ mà mô hình L1 không hỗ trợ, đọc từ route ('FAMILY_UNSUPPORTED: SSI: chứng khoán — …' → 'chứng khoán'); 'họ này' khi
    không đọc được."""
    parts = str(route or "").split(":")
    name = parts[2].split("—")[0].strip() if len(parts) > 2 else ""
    return name or "họ này"


def _d(v):
    try:
        x = Decimal(str(v).strip())
    except (InvalidOperation, ValueError):
        return None
    return x if x.is_finite() else None


def _q(x, places):
    return float(x.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_EVEN))


def pctile(vals, q):
    """Phân vị nội suy tuyến tính (mặc định của numpy), như công cụ định giá L1 (quick_model_tools.common.pctile)."""
    s = sorted(vals)
    pos = Decimal(str(q)) * (len(s) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def cua_so(day, nam):
    """Ngày đầu cửa sổ `nam` năm kết thúc ngày `day` (cùng phép của công cụ định giá L1: lùi năm, ngày tối đa 28)."""
    d1 = dt.date.fromisoformat(day)
    return d1.replace(year=d1.year - nam, day=min(d1.day, 28)).isoformat()


def _phien_pb(path, d0, day, da_chot=False):
    """[(ngày, P/B)] các phiên P/B dương từ d0 đến trước day của tệp bội số (cột date, pb), xếp theo ngày."""
    xs = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            d, v = r.get("date") or "", _d(r.get("pb") or "")
            if (d0 <= d < day or da_chot and d == day) and v is not None and v > 0:
                xs.append((d, v))
    return sorted(xs)


def so_phien_pb(snap):
    """Lô 4 (09/12/2026, PROVISIONAL): {n, can, nam} = số phiên P/B dương của chính mã trong cửa sổ `nam` năm kết thúc ngày dữ liệu và số
    phiên cần (`phien_toi_thieu`), cùng phép đếm của lich_su_pb; None khi bundle không có tệp lịch sử bội số. Không báo lỗi: luật bỏ FA3
    của forecast_flow (chưa đủ lịch sử định giá của chính mã) đọc số này."""
    path = os.path.join(snap.get("bundle_dir") or "", CFG.get("lich_su") or "valuation_history.csv")
    if not os.path.exists(path):
        return None
    nam = int(CFG.get("nam", 5))
    return {"n": len(_phien_pb(path, cua_so(snap["data_as_of"], nam), snap["data_as_of"])), "can": int(CFG.get("phien_toi_thieu", 250)),
            "nam": nam}


def lich_su_pb(path, day, *, da_chot=False):
    """Mốc P/B của chính mã trong cửa sổ `nam` năm kết thúc ngày dữ liệu, từ tệp bội số (cột date, pb): {p10, p25, p50, p75, p90,
    hom_nay, ngay_hom_nay, n, dau, cuoi, so_thang, cua_so, nam, tep}. KhongDinhGia THIEU_LICH_SU khi thiếu tệp hoặc chưa đủ lịch sử."""
    nam = int(CFG.get("nam", 5))
    d0 = cua_so(day, nam)
    if not os.path.exists(path):
        raise KhongDinhGia("THIEU_LICH_SU", f"bundle không có {os.path.basename(path)} (lịch sử P/B của chính mã)")
    xs = _phien_pb(path, d0, day, da_chot)
    months = len({d[:7] for d, _ in xs})
    need = int(CFG.get("phien_toi_thieu", 250))
    if len(xs) < need:  # như valuation_tool.history: cửa sổ 5 năm, từ min_days phiên P/B dương
        first = xs[0][0] if xs else "không có"
        raise KhongDinhGia("THIEU_LICH_SU", f"chưa đủ lịch sử P/B của chính mã: cửa sổ {nam} năm {d0} đến {day} có {len(xs)} phiên P/B "
                                            f"dương (cần từ {need}), phiên đầu {first}")
    vals = [v for _, v in xs]
    out = {name: _q(pctile(vals, q), 4) for name, q in (("p10", "0.10"), ("p25", "0.25"), ("p50", "0.50"), ("p75", "0.75"),
                                                        ("p90", "0.90"))}
    out.update(hom_nay=_q(xs[-1][1], 4), ngay_hom_nay=xs[-1][0], n=len(xs), dau=xs[0][0], cuoi=xs[-1][0], so_thang=months,
               cua_so=[d0, day], nam=nam, tep=os.path.basename(path),
               mean=str(mean(vals)), stdev=str(stdev(vals)) if len(vals) > 1 else None)
    return out


def _quarter_end(period):
    """'2026Q3' → date(2026, 9, 30); None khi không phải kỳ quý."""
    try:
        y, q = int(period[:4]), int(period[-1])
    except (TypeError, ValueError):
        return None
    if len(period) != 6 or period[4] != "Q" or q not in (1, 2, 3, 4):
        return None
    return dt.date(y, 3 * q, 30 if q in (2, 3) else 31)


def _pb_goc(bundle_dir, day):
    """(ngày, P/B) của FIIN phiên cuối tới ngày dữ liệu: valuation_daily.csv (RTD25), không có thì valuation_history.csv (PB_TTM);
    (None, None) khi không có. P/B không dương vẫn trả (để báo BVPS không dương)."""
    for name in (CFG.get("pb_ngay") or "valuation_daily.csv", CFG.get("lich_su") or "valuation_history.csv"):
        path = os.path.join(bundle_dir, name)
        if not os.path.exists(path):
            continue
        best = None
        with open(path, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                d, v = r.get("date") or "", _d(r.get("pb") or "")
                if d <= day and v is not None and (best is None or d > best[0]):
                    best = (d, v, name)
        if best:
            return best
    return None, None, None


def bvps_cong_bo(path, day, shares_million):
    """BVPS của quý BCTC mới nhất (kỳ đã kết thúc tới ngày dữ liệu, có vốn chủ) trong tệp BCTC quý của bundle (tỷ đồng): {ky, von_chu_ty,
    loi_ich_kkst_ty, von_chu_me_ty, bvps, tep}. KhongDinhGia THIEU_BCTC khi không có quý nào."""
    if not os.path.exists(path):
        raise KhongDinhGia("THIEU_BCTC", f"bundle không có {os.path.basename(path)} (BCTC quý)")
    as_of, best = dt.date.fromisoformat(day), None
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            end = _quarter_end(r.get("period") or "")
            eq = _d(r.get("equity_total") or "")
            if end and end <= as_of and eq is not None and (best is None or end > best[0]):
                best = (end, r["period"], eq, _d(r.get("minority_bs") or "") or Decimal(0))
    if best is None:
        raise KhongDinhGia("THIEU_BCTC", f"{os.path.basename(path)} không có quý nào có vốn chủ sở hữu tới ngày {day}")
    _, period, eq, mi = best
    parent = eq - mi
    bvps = parent * 1000 / Decimal(str(shares_million))
    return {"ky": period, "von_chu_ty": float(eq), "loi_ich_kkst_ty": float(mi), "von_chu_me_ty": float(parent), "bvps": _q(bvps, 2),
            "tep": os.path.basename(path)}


def vn(x, places=0):
    """Số kiểu Việt Nam cho câu chữ: 1.234,56."""
    s = f"{abs(float(x)):,.{places}f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return ("-" if round(float(x), places) < 0 else "") + s


def ky_vi(period):
    """'2026Q3' → 'quý 3/2026'."""
    return f"quý {period[-1]}/{period[:4]}" if _quarter_end(period) else str(period)


def _dong_csv(path):
    if path.is_file():
        with path.open(encoding="utf-8-sig", newline="") as f:
            yield from csv.DictReader(f)


def _so(r, key):
    v = _d(r.get(key))
    return float(v) if v is not None else None


def _ty_so_fiin(root, day):
    path = root / "bv_fiin_ngay.csv"
    if path.is_file():
        return {r["date"]: (_so(r, "RTD3"), None, None, _so(r, "RTD25"), _so(r, "RTD7"))
                for r in _dong_csv(path) if r["date"] <= day}
    # Bộ dữ liệu cũ chỉ lưu từng phần. Ghép đúng ngày, dùng giá chưa điều chỉnh.
    shares = {r["date"]: _so(r, "shares") for r in _dong_csv(root / "shares_history.csv")}
    prices = {r["date"]: _so(r, "close_raw") for r in _dong_csv(root / "prices_daily.csv")}
    ts = {}
    for r in _dong_csv(root / "valuation_daily.csv"):
        d, pb = r["date"], _so(r, "pb")
        if d <= day and prices.get(d) and pb and shares.get(d):
            ts[d] = (shares[d], None, None, pb, prices[d] / pb)
    return {d: ts[d] for d in sorted(ts)[-60:]}


def _bao_cao_fiin(root, ghi_chu):
    path = root / "bv_fiin_bs.csv"
    bs = []
    if path.is_file():
        for r in _dong_csv(path):
            if r["bs_create"] and _so(r, "BSA80") is not None:
                bs.append(dict(y=int(r["y"]), q=int(r["q"]), cre=r["bs_create"], pub=r["bs_public"],
                               eq=_so(r, "BSA78"), mi=_so(r, "BSA210") or 0, von=_so(r, "BSA80")))
        if bs:
            return bs
    market = root / "market_snapshot.json"
    dates = (json.loads(market.read_text(encoding="utf-8")).get("bs_public_dates") or {}) if market.exists() else {}
    cu = False
    for name in ("fundamentals_quarterly.csv", "fundamentals_annual.csv"):
        for r in _dong_csv(root / name):
            ky = r["period"]
            q = int(ky[-1]) if _quarter_end(ky) else 5
            pub, cre = r.get("bs_public") or dates.get(ky), r.get("bs_create")
            eq, von = _so(r, "equity_total"), _so(r, "charter_capital")
            if not cre and q != 5 and pub:
                cre, cu = pub, True
            if cre and eq and von is not None:
                bs.append(dict(y=int(ky[:4]), q=q, cre=cre, pub=pub, eq=eq * 1e9,
                               mi=(_so(r, "minority_bs") or 0) * 1e9, von=von * 1e9))
    if cu:
        ghi_chu.append("Thiếu ngày tạo báo cáo quý trong bộ dữ liệu cũ, dùng ngày công bố để đối chiếu giá trị sổ sách.")
    return bs


def _sua_bvps(root, day, ghi_chu):
    ts = _ty_so_fiin(root, day)
    bs = _bao_cao_fiin(root, ghi_chu)
    if day not in ts:
        return None
    ket = bv_fiin.sua(ts, bs).get(day)
    if not ket or not ket[2]:
        return None
    dung, goc, loi = ket
    ly_do = "bỏ sót tiền thu từ cổ phiếu mới phát hành"
    if loi == "cong_thua":
        r = bv_fiin.bao_cao(bs, day)
        ky = f"năm {r['y']}" if r["q"] == 5 else f"quý {r['q']}/{r['y']}"
        ly_do = f"tính trùng tiền phát hành đã có trong báo cáo {ky}"
    nguon = f"giá trị sổ sách FIIN {vn(goc)} đồng đã sửa thành {vn(dung)} đồng vì FIIN {ly_do}"
    ngay = dt.date.fromisoformat(day).strftime("%d/%m/%Y")
    text = f"Giá trị sổ sách của FiinGroup ngày {ngay} chưa đúng; báo cáo dùng {vn(dung)} đồng."  # câu cho khách: không nêu cách tính
    return _q(Decimal(str(dung)), 2), nguon, dict(code="BVPS_FIIN_DA_SUA", text=text)


def pb_fiin(bundle_dir, day, dieu_chinh=True):
    """P/B cùng cơ sở với BVPS để F2 đối chiếu lại giá ÷ P/B. Giữ RTD25 gốc trong bvps_dung."""
    ngay, pb, tep = _pb_goc(bundle_dir, day)
    if dieu_chinh and ngay == day and pb is not None and pb > 0:
        sua = _sua_bvps(Path(bundle_dir), day, [])
        if sua and sua[0] > 0:
            gia, _ = qm.close(dict(bundle_dir=bundle_dir, data_as_of=day))
            return ngay, Decimal(str(gia)) / Decimal(str(sua[0])), "giá đóng cửa chia giá trị sổ sách đã điều chỉnh"
    return ngay, pb, tep


def gia_tri(snap, state, route, ztools_why, luat=None, du_phong_l1=False):
    """Giá trị của nhánh, cùng dạng kết quả định giá L1 (value_per_share, methods, flags…), hoặc KhongDinhGia. `ztools_why`: vì sao
    nhánh ztools không cho giá trị (câu ngắn, mã lý do); `luat`: vị trí phương pháp trong thực đơn ngành (forecast_flow). `du_phong_l1`
    cho biết có thể lấy BVPS từng năm từ lượt L1 của mã bất động sản."""
    from lib import dinh_gia_v2 as dg

    day = snap["data_as_of"]
    basis, why = qm.share_basis(state, day)
    if basis is None:
        raise KhongDinhGia("THIEU_SO_CO_PHIEU", why)
    hist = lich_su_pb(os.path.join(snap["bundle_dir"], CFG.get("lich_su") or "valuation_history.csv"), day)
    try:
        close, _ = qm.close(snap)
    except (OSError, RuntimeError) as error:
        raise KhongDinhGia("THIEU_GIA", f"không có giá đóng cửa ngày dữ liệu ({error})")
    try:
        bv = bvps_cong_bo(os.path.join(snap["bundle_dir"], CFG.get("bctc") or "fundamentals_quarterly.csv"), day, basis["million"])
    except KhongDinhGia:
        bv = None
    ngay_pb, pb, tep_pb = pb_fiin(snap["bundle_dir"], day, False)  # Giữ P/B gốc để ghi nguồn trước khi sửa BVPS.
    ghi_chu, ghi_chu_fiin = [], []
    cu = co_sua = None
    if pb is not None and ngay_pb != day and bv and bv["bvps"] > 0:  # giá phiên này chia P/B phiên trước cho BVPS sai (G213): dùng sổ sách
        cu, pb, ngay_pb, tep_pb = ngay_pb, None, None, None
    if pb is not None:  # BVPS cùng cơ sở P/B của FIIN với P50
        if pb <= 0:
            raise KhongDinhGia("BVPS_KHONG_DUONG", f"P/B của FIIN ngày {ngay_pb} là {vn(pb, 4)} lần, không dương (vốn chủ của cổ đông công ty "
                                                   "mẹ không dương)")
        bvps, nguon_bvps = _q(Decimal(str(close)) / pb, 2), f"giá {vn(close)} đồng ÷ P/B của FIIN {vn(pb, 4)} lần ngày {ngay_pb}"
        sua = _sua_bvps(Path(snap["bundle_dir"]), day, ghi_chu_fiin) if ngay_pb == day else None
        if sua:
            bvps, nguon_bvps, co_sua = sua
        elif bv and bv["bvps"] > 0 and abs(bvps / bv["bvps"] - 1) > float(CFG.get("lech_bvps_ghi_chu", 0.02)):
            ghi_chu.append(f"BVPS theo P/B của FIIN {vn(bvps)} đồng lệch BVPS sổ sách {vn(bv['bvps'])} đồng của BCTC {ky_vi(bv['ky'])} "
                           f"{vn((bvps / bv['bvps'] - 1) * 100, 1)}% (số cổ phiếu hoặc kỳ BCTC FIIN dùng khác); giá trị dùng BVPS theo P/B của FIIN")
    elif bv is None:
        raise KhongDinhGia("THIEU_BCTC", "không có P/B của FIIN ngày dữ liệu và không có BCTC quý có vốn chủ sở hữu")
    else:
        bvps, nguon_bvps = bv["bvps"], f"BVPS sổ sách của BCTC {ky_vi(bv['ky'])}"
        ghi_chu.append("không có P/B của FIIN ngày dữ liệu" + (f" (mới có tới {cu})" if cu else "") + ": dùng BVPS sổ sách")
    if bvps <= 0:
        raise KhongDinhGia("BVPS_KHONG_DUONG", f"BVPS {vn(bvps)} đồng ({nguon_bvps}) không dương")
    multiple, scope = hist["p50"], None
    entry = state.get("kqkd") or {}
    if entry.get("passed") and entry.get("doc_id") and du_phong_l1:
        from lib import f2_data, label
        # Dùng đúng quy tắc thay đổi phạm vi mà F2 áp dụng, trước khi ghép giá kỹ thuật.
        _, _, docs, _, z2 = f2_data.load_run(snap["snapshot_id"])
        change = f2_data.Resolver(snap, docs, None, z2).pham_vi_hop_nhat
        if change and not label.PHAT_LAI_G87:
            root = Path(snap["bundle_dir"])
            sector = str(dg.read_json(root / "profile.json").get("icb_code", ""))
            market = dg.read_json(root / "market_snapshot.json")
            sample = dg.scope_peers(root, snap["ticker"], day, sector, "PB")
            current = dg.num(market.get("pb"))
            if (sample and current and current > 0 and market.get("ratio_date", day) == day
                    and (dg.num(market.get("price")) or 0) > 0
                    and abs(dg.median(sample.values()) / current - 1) > dg.LIMIT["circular"] + 1e-12):
                scope = dg.scope_valuation(root, snap["ticker"], day, sector, {}, {}, {}, market, {"method": "PB_CONG_BO_P50"})
                multiple, bvps = scope["target_multiple"], scope["base_value"]
    bds, capital = None, {}
    if not scope and dg.dung_bvps_toi(dg.read_json(Path(snap["bundle_dir"]) / "profile.json").get("icb_code")):
        z = state.get("z2") or {}
        series = {}
        if du_phong_l1 and z.get("run_id"):
            capital = qm.von_gop_moi(snap, z["run_id"])
            annual = qm.eps_bvps(snap, basis, z["run_id"], decimals=2)
            series = {y + "F": float(x) for y, x in annual.get("bvps", {}).items() if x is not None}
        book, why = dg.bvps_bds(day, bvps, series, z.get("du_phong_tom_tat") or {})
        bds = dict(hien_tai=bvps, gia_tri=book, ly_do=why, theo_nam=series)
        if not why:
            bvps, nguon_bvps = book, "BVPS 12 tháng tới"
            ghi_chu = []
    if bds and not bds["ly_do"]:
        value = multiple * bvps
    else:
        value = round(multiple*bvps, 2) if scope else _q(Decimal(str(multiple)) * Decimal(str(bvps)), 2)
    lo, hi = CFG.get("khoang_gia_tri") or qm.QM.get("khoang_gia_tri") or [0.2, 3.0]
    ratio = value / close if close else None
    if ratio is None or not lo <= ratio <= hi:
        raise KhongDinhGia("NGOAI_KHOANG", f"giá trị {vn(value)} đồng (P/B trung vị {vn(multiple, 2)} lần × BVPS {vn(bvps)} "
                                           f"đồng) bằng {vn(ratio or 0, 2)} lần giá ngày dữ liệu {vn(close)} đồng, ngoài {vn(lo, 1)}–{vn(hi, 1)} "
                                           "lần")
    ho = ho_cua(route)
    loi_l1 = str(route or "").startswith(L1_LOI)  # bất động sản: lượt L1 bị từ chối hay lỗi (l1-v273)
    text = (f"định giá không dự phóng: {TEN} (P/B trung vị {hist['nam']} năm {vn(hist['p50'], 2)} lần × BVPS {vn(bvps)} đồng, "
            f"{nguon_bvps}); " + (f"mã có dự phóng của mô hình L1 nhưng giá trị cơ bản vẫn dùng {TEN}: {CAU_BDS[:1].lower()}{CAU_BDS[1:]}"
                                  if du_phong_l1 else f"dự phóng L1 của mã {ho} không dùng được ({L1_LOI}), {ztools_why}" if loi_l1 else
                                  f"mô hình L1 không hỗ trợ họ {ho} (FAMILY_UNSUPPORTED), {ztools_why}"))
    flags = [*(basis.get("flags") or []), {"code": CO, "text": text}]
    if co_sua and not scope:
        flags.append(co_sua)
    stale = (dt.date.fromisoformat(day) - dt.date.fromisoformat(hist["cuoi"])).days
    if stale > int(CFG.get("cu_ngay", 10)):
        flags.append({"code": "LICH_SU_PB_CU", "text": f"lịch sử P/B chỉ đến {hist['cuoi']}, ngày dữ liệu {day}"})
    reason = (f"Định giá không dự phóng: P/B trung vị {hist['nam']} năm của chính mã {vn(hist['p50'], 2)} lần nhân BVPS {vn(bvps)} "
              f"đồng ({nguon_bvps}). " + ("Mã có dự phóng của mô hình ở bài Dự phóng. Giá trị cơ bản vẫn dùng P/B trung vị 5 năm × BVPS. "
                                          f"Lý do: {CAU_BDS[:1].lower()}{CAU_BDS[1:]}." if du_phong_l1 else
                                          "Dự phóng của mô hình cho mã này không dùng được, nên giá trị dựa trên số đã công bố, không dự "
                                          "phóng lợi nhuận." if loi_l1 else
                                          f"Mô hình dự phóng chưa hỗ trợ nhóm {ho} và chưa có dự phóng nào cho giá trị, nên giá trị dựa "
                                          "trên số đã công bố, không dự phóng lợi nhuận."))
    if bds:
        reason = (why + " Dùng BVPS đã công bố." if why else
                  dg.NGUYEN_TAC_BDS + f" P/B là {vn(multiple, 4)} lần và BVPS 12 tháng tới là {vn(bvps)} đồng.")
        flags[len(basis.get("flags") or [])] = {
            "code": "BVPS_DU_PHONG" if why else "BVPS_12_THANG", "text": reason}
        if capital:
            flags.append(capital)
        luat = dict(luat or {}, ten_trong_thuc_don="P/B trung vị 5 năm × " + nguon_bvps)
    if scope:
        reason = scope["multiple_basis"]["text"]
        flags[len(basis.get("flags") or [])]["text"] = reason
        luat = dict(luat or {}, ten_trong_thuc_don="P/B nhóm so sánh khi đổi phạm vi hợp nhất × BVPS đã công bố")
    return {"value_per_share": value, "range": None,
            "methods": [{"id": PP, "weight": 1, "multiple": multiple, "base": bvps, "value": value, "reason": reason}],
            "flags": flags, "decided_by": "code", "needs_review": None, "phan_bien": None, "tham_khao": None,
            **({"luat_thuc_don": luat} if luat else {}),
            **({"co_so_boi_so": scope["multiple_basis"]} if scope else {}),
            "bvps_cong_bo": bv, "boi_so_5_nam": hist, "shares_million": basis["million"], "shares_source": basis["source"],
            "bvps_dung": {**({"bvps_bds": bds} if bds else {}), "bvps": bvps, "nguon": nguon_bvps, "pb_fiin": None if pb is None else float(pb), "ngay_pb": ngay_pb,
                          "tep_pb": tep_pb, "ghi_chu": ghi_chu + ghi_chu_fiin or None},
            "kiem_gia_tri": {"gia": close, "ty_le_gia": round(ratio, 4), "khoang": [lo, hi]}}


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def lop_chuan(snap, value):
    """Giá trị của nhánh thành lớp chuẩn của ZT-27 (valuation_layer.result@1, như qm.standard_layer của L1): fa_price = giá trị, mục
    tiêu kỹ thuật và giá 12 tháng để ZT-27 ghép; phương pháp, mốc, hash của tệp đã đọc. Trả đường dẫn tệp."""
    sid = snap["snapshot_id"]
    with open(os.path.join(ztools.package_path(), qm.LAYER_CONFIG)) as f:
        lay = json.load(f)["layer"]
    files = (("valuation_history.csv", os.path.join(snap["bundle_dir"], CFG.get("lich_su") or "valuation_history.csv")),
             ("valuation_daily.csv", os.path.join(snap["bundle_dir"], CFG.get("pb_ngay") or "valuation_daily.csv")),
             ("fundamentals_quarterly.csv", os.path.join(snap["bundle_dir"], CFG.get("bctc") or "fundamentals_quarterly.csv")),
             ("khong_du_phong_value", os.path.join(config.ROOT, "drafts", sid, DRAFT)))
    inputs = [{"name": n, "sha256": _sha(p)} for n, p in files if os.path.exists(p)]
    if (value.get("bvps_dung") or {}).get("ngay_pb") == snap["data_as_of"]:
        root = Path(snap["bundle_dir"])
        for name, cu in (("bv_fiin_ngay.csv", ("prices_daily.csv", "shares_history.csv")),
                         ("bv_fiin_bs.csv", ("fundamentals_annual.csv", "market_snapshot.json"))):
            sources = (name,) if (root / name).is_file() else cu
            inputs.extend({"name": n, "sha256": _sha(root / n)} for n in sources if (root / n).is_file())
    hist, bv = value.get("boi_so_5_nam") or {}, value.get("bvps_cong_bo") or {}
    doc = {"schema": lay["schema"], "layer_id": lay["layer_id"], "layer_version": f"khong_du_phong ({CFG.get('trang_thai') or 'PROVISIONAL'})",
           "ticker": snap["ticker"], "as_of": snap["data_as_of"], "status": "ok", "reason": None,
           "fa_price": float(value["value_per_share"]), "ta_price": None, "tp_12m": None,
           "blanks": [{"field": k, "code": lay["blanks"][k]["code"], "detail": lay["blanks"][k]["detail"]} for k in ("ta_price", "tp_12m")],
           "case": None, "weights": None,
           "methods": [{"id": m["id"], "weight": float(m["weight"]), "value": float(m["value"]), "label": m["id"],
                        "multiple": float(m["multiple"]), "base": float(m["base"])} for m in value["methods"]],
           "anchors": {"unit": lay["unit"], "valuation_date": snap["data_as_of"], "run_id": None, "eps": None,
                       "bvps": {(value.get("bvps_dung") or {}).get("ngay_pb") or bv.get("ky"): (value.get("bvps_dung") or {}).get("bvps")
                                or bv.get("bvps")}, "range": None, "shares_million": value.get("shares_million"),
                       "rule_status": CFG.get("trang_thai") or "PROVISIONAL",
                       "pb_5_nam": {k: hist.get(k) for k in ("p10", "p50", "p90", "hom_nay", "n", "dau", "cuoi")}},
           "provenance": {"inputs": sorted(inputs, key=lambda i: i["name"])}, "visibility": lay["visibility"]}
    target = os.path.join(qm.folder(sid, "layer"), "standard_layer.khong_du_phong.json")
    with open(target, "w") as f:
        json.dump(doc, f, ensure_ascii=False)
    return target


def da_luu(snap):
    """Kết quả đã lưu của nhánh (drafts/<sid>/z2.khong_du_phong.json); None khi chưa có."""
    return job.load("drafts", snap["snapshot_id"], DRAFT)
