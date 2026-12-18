"""Cờ thị trường của Z2 (02/12/2026, PROVISIONAL, lô 38; khoá flow.json z2.co_thi_truong): CHỈ HIỂN THỊ, không đổi giá, không đổi nhãn.

Luật (chủ dự án chốt; backtest 32-backtest-5-moc-acbs100-20261201/v2/co_thi_truong.py, BAO-CAO-CO-THI-TRUONG-02-12.md), chỉ dùng phiên
VN-Index có tới ngày dữ liệu trong index_daily.csv của bundle (500 phiên VN-Index, FIIN.MARKET_INDEX CODE = 'VNINDEX', độc lập với phiên
giao dịch của mã: vnindex_daily.csv đi theo lịch phiên của mã nên mã mới niêm yết như VCK ra "Chưa đủ dữ liệu"); giá trị giao dịch lấy
từ vnindex_daily.csv theo ngày khi có (chỉ cho số đo thanh khoản). Không có index_daily.csv thì dùng vnindex_daily.csv như trước:
- "Rủi ro cao": VN-Index 12 tháng trước ≥ +40% (thị trường quá nóng).
- "Thuận lợi": không Rủi ro cao và biến động 60 phiên (độ lệch chuẩn lợi suất log ngày × √250) < 15%/năm.
- Còn lại "Bình thường".
- Dưới `phien_toi_thieu` (250) phiên có điểm: "Chưa đủ dữ liệu", không chặn gì.
Số đo kèm, không vào cờ: so với MA200, lợi suất 3 tháng, mức sụt từ đỉnh 12 tháng, giá trị giao dịch trung bình 20 phiên ÷ 250 phiên.
Python thuần, vài phần nghìn giây. Cùng đầu vào cho cùng kết quả.
"""
import bisect
import csv
import datetime as dt
import math
import os
import statistics

from lib.roles import FLOW

CFG = FLOW["z2"].get("co_thi_truong") or {}
NGUONG = {"ls_12t_qua_nong": 0.40, "bien_dong_60_em": 0.15, **(CFG.get("nguong") or {})}
PHIEN_TOI_THIEU = int(CFG.get("phien_toi_thieu", 250))
SO_PHIEN = 500
TEN = {"rui_ro_cao": "Rủi ro cao", "binh_thuong": "Bình thường", "thuan_loi": "Thuận lợi", "chua_du_du_lieu": "Chưa đủ dữ liệu"}
PHIEN_BAN = "co-thi-truong-v1-02-12-2026"


def _so(x):
    if x is None or x == "":
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else v


def doc_bundle(path):
    """vnindex_daily.csv của bundle (cột date, vnindex_close, vnindex_value_bn) → [(ngày, điểm, giá trị tỷ đồng)]."""
    with open(path, encoding="utf-8") as f:
        return [(r.get("date"), _so(r.get("vnindex_close")), _so(r.get("vnindex_value_bn"))) for r in csv.DictReader(f)]


def doc_index(path, gia_tri_path=None):
    """index_daily.csv của bundle (cột date, close: 500 phiên VN-Index) → [(ngày, điểm, giá trị tỷ đồng)]; giá trị lấy từ
    vnindex_daily.csv cùng ngày khi có, không thì None."""
    gt = {}
    if gia_tri_path and os.path.exists(gia_tri_path):
        gt = {d: v for d, _, v in doc_bundle(gia_tri_path)}
    with open(path, encoding="utf-8") as f:
        return [(r.get("date"), _so(r.get("close")), gt.get(r.get("date"))) for r in csv.DictReader(f)]


def chuan_hoa(chuoi):
    """[(ngày, điểm[, giá trị])] → [{ngay, diem, gia_tri}] tăng dần theo ngày, bỏ phiên thiếu điểm, ngày trùng giữ dòng sau."""
    out = {}
    for r in chuoi:
        ngay, diem = r[0], _so(r[1])
        gt = _so(r[2]) if len(r) > 2 else None
        if ngay and diem and diem > 0:
            out[str(ngay)[:10]] = {"ngay": str(ngay)[:10], "diem": diem, "gia_tri": gt}
    return [out[k] for k in sorted(out)]


def _r(x, n=4):
    return None if x is None else round(float(x), n)


def so_do(a):
    """Số đo tại phiên cuối của `a` (đã cắt tới ngày dữ liệu, tối đa 500 phiên, ít nhất 61 phiên). Tỷ lệ: 0,10 = 10%."""
    d_ = [r["ngay"] for r in a]
    c = [r["diem"] for r in a]
    t0 = dt.date.fromisoformat(d_[-1])
    gia = c[-1]

    def truoc(ngay_lui):
        i = bisect.bisect_right(d_, (t0 - dt.timedelta(days=ngay_lui)).isoformat()) - 1
        return c[i] if i >= 0 else None

    g12, g3 = truoc(365), truoc(91)
    lr = [math.log(c[i] / c[i - 1]) for i in range(len(c) - 60, len(c))]
    tu12 = bisect.bisect_right(d_, (t0 - dt.timedelta(days=365)).isoformat())
    ma200 = sum(c[-200:]) / 200 if len(c) >= 200 else None
    out = {"vnindex": _r(gia, 2), "ma200": _r(ma200, 2), "lech_ma200": _r(gia / ma200 - 1) if ma200 else None,
           "ls_12t_truoc": _r(gia / g12 - 1) if g12 else None, "ls_3t_truoc": _r(gia / g3 - 1) if g3 else None,
           "bien_dong_60": _r(statistics.stdev(lr) * math.sqrt(250)), "sut_tu_dinh_12t": _r(gia / max(c[tu12:]) - 1),
           "thanh_khoan_20_250": None}
    v = [r["gia_tri"] for r in a[-250:]]
    if len(v) == 250 and all(x is not None and x > 0 for x in v):
        out["thanh_khoan_20_250"] = _r(sum(v[-20:]) / 20 / (sum(v) / 250))
    return out


def phan_loai(d):
    """(mã cờ, lý do) từ số đo."""
    if d["ls_12t_truoc"] is not None and d["ls_12t_truoc"] >= NGUONG["ls_12t_qua_nong"]:
        return "rui_ro_cao", f"VN-Index 12 tháng trước {d['ls_12t_truoc'] * 100:+.1f}% ≥ +{NGUONG['ls_12t_qua_nong'] * 100:.0f}% (quá nóng)"
    if d["bien_dong_60"] < NGUONG["bien_dong_60_em"]:
        return "thuan_loi", (f"không quá nóng; biến động 60 phiên {d['bien_dong_60'] * 100:.1f}%/năm < "
                             f"{NGUONG['bien_dong_60_em'] * 100:.0f}%")
    return "binh_thuong", "không quá nóng; biến động 60 phiên không thấp"


def co(chuoi, ngay):
    """Cờ tại `ngay` từ chuỗi VN-Index ([(ngày, điểm, giá trị)]), chỉ phiên có ngày ≤ ngay: {co, ma, ly_do, so_do, nguong, ngay_du_lieu
    (phiên cuối ≤ ngày), ngay_chay, so_phien, phien_ban_luat, chi_hien_thi}. Dưới `phien_toi_thieu` phiên: cờ "Chưa đủ dữ liệu"."""
    a = chuan_hoa(chuoi)
    het = bisect.bisect_right([r["ngay"] for r in a], str(ngay)[:10])
    a = a[max(0, het - SO_PHIEN):het]
    base = {"nguong": dict(NGUONG), "ngay_chay": str(ngay)[:10], "ngay_du_lieu": a[-1]["ngay"] if a else None, "so_phien": len(a),
            "phien_ban_luat": PHIEN_BAN, "chi_hien_thi": True,
            "nguon": "index_daily.csv của bundle (FIIN.MARKET_INDEX CODE = 'VNINDEX'); giá trị giao dịch từ vnindex_daily.csv"}
    if len(a) < PHIEN_TOI_THIEU:
        return {"co": TEN["chua_du_du_lieu"], "ma": "chua_du_du_lieu", **base,
                "ly_do": f"chưa đủ dữ liệu: {len(a)} phiên VN-Index tới ngày dữ liệu, cần từ {PHIEN_TOI_THIEU}",
                "so_do": so_do(a) if len(a) >= 61 else None}
    d = so_do(a)
    ma, why = phan_loai(d)
    return {"co": TEN[ma], "ma": ma, "ly_do": why, "so_do": d, **base}


def tu_bundle(snap):
    """Cờ của job từ vnindex_daily.csv của bundle; không bao giờ báo lỗi: thiếu tệp hay tệp hỏng thì "Chưa đủ dữ liệu" kèm lý do.
    None khi khoá tắt."""
    if not CFG.get("bat", True):
        return None
    folder = snap.get("bundle_dir") or ""
    path = os.path.join(folder, CFG.get("tep") or "index_daily.csv")
    phu = os.path.join(folder, CFG.get("tep_gia_tri") or "vnindex_daily.csv")
    try:
        if os.path.basename(path) == "vnindex_daily.csv" or not os.path.exists(path):  # bundle cũ không có index_daily.csv
            path = phu
            return co(doc_bundle(path), snap["data_as_of"])
        return co(doc_index(path, phu), snap["data_as_of"])
    except (OSError, ValueError, KeyError, ZeroDivisionError, statistics.StatisticsError) as error:
        return {"co": TEN["chua_du_du_lieu"], "ma": "chua_du_du_lieu", "ly_do": f"chưa đủ dữ liệu: không đọc được "
                f"{os.path.basename(path)} ({type(error).__name__})", "so_do": None, "ngay_chay": snap.get("data_as_of"),
                "ngay_du_lieu": None, "so_phien": 0, "nguong": dict(NGUONG), "phien_ban_luat": PHIEN_BAN, "chi_hien_thi": True}


def cau(c, f2=False):
    """Một câu ngắn về cờ (bài Z2, F2): tên cờ, VN-Index 12 tháng qua, biến động 60 phiên; chỉ để tham khảo, không đổi giá. `f2` (văn phong
    F2 04/12/2026, mẫu D MARKET_REGIME): các vế nối bằng dấu phẩy, "cách MA200"; bài Z2 giữ như cũ."""
    if not c:
        return None
    d = c.get("so_do") or {}
    parts = []
    # Lô 41: "nhãn: số" như khuôn 6 của góp ý văn phong; số âm dùng dấu trừ "−".
    if d.get("ls_12t_truoc") is not None:
        parts.append("VN-Index 12 tháng qua: " + f"{d['ls_12t_truoc'] * 100:+.1f}%".replace(".", ",").replace("-", "−"))
    if d.get("bien_dong_60") is not None:
        parts.append(f"biến động 60 phiên: {d['bien_dong_60'] * 100:.1f}%/năm".replace(".", ","))
    if d.get("lech_ma200") is not None:
        parts.append(("cách MA200: " if f2 else "so với MA200: ") + f"{d['lech_ma200'] * 100:+.1f}%".replace(".", ",").replace("-", "−"))
    if c.get("ma") == "chua_du_du_lieu":
        parts = [c.get("ly_do") or "chưa đủ dữ liệu"]
    return f"{c['co']}" + (f" ({(', ' if f2 else '; ').join(parts)})" if parts else "")
