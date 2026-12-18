"""Trường GHI SONG SONG `demo_trong_so` (lô lln10, quy tắc demo-v1): mục tiêu demo = w_FA x FA3 + (1 - w_FA) x TA, w_FA đi từ 0,50
(ngày U, BCTC quý mới dùng được) về 0,30 (ngày N, công bố LẦN ĐẦU của kỳ kế tiếp, ước tính bằng trung vị 2-3 năm trước, bỏ ngày kiểm toán/soát xét; không đủ lịch sử thì hạn công bố lần đầu Q4 30/01, Q1 30/04, Q2 30/07, Q3 30/10). KHÔNG đổi giá mục tiêu chính thức, nhãn, điểm, chữ F2.
Tất định: không đọc giờ hệ thống. Nguồn U: KQQY (events.csv) rồi INCOME_STATEMENT.PUBLIC_DATE (bctc_cong_bo.csv, gắn cờ) rồi hạn luật
(cuối quý + 30 ngày, gắn cờ). Mã nguồn cùng tên với tinh_demo.py trong 00_Danh_muc_va_phuong_phap/Demo_trong_so_FA_TA."""
import csv
import os
import re
from datetime import date, timedelta

VERSION = "demo-v1"
W_MAX, W_MIN, HAN_LUAT = 0.50, 0.30, 30
HAN_LAN_DAU = 30   # hạn công bố lần đầu: Q4 -> 30/01, Q1 -> 30/04, Q2 -> 30/07, Q3 -> 30/10
TRAN_LAN_DAU = 45  # muộn hơn cuối kỳ + 45 ngày coi là bản kiểm toán/soát xét, không phải công bố lần đầu


def next_bd(x):
    x += timedelta(days=1)
    while x.weekday() >= 5:
        x += timedelta(days=1)
    return x


def qend(q, y):
    return {1: date(y, 3, 31), 2: date(y, 6, 30), 3: date(y, 9, 30), 4: date(y, 12, 31)}[q]


def _nxt(q, y):
    return (q + 1, y) if q < 4 else (1, y + 1)


def _plus_years(x, n):
    try:
        return x.replace(year=x.year + n)
    except ValueError:
        return x.replace(year=x.year + n, day=28)


def _rows(path):
    if not path or not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def doc_bundle(bundle_dir, as_of):
    """({quý: [ngày KQQY]}, {quý: ngày INCOME_STATEMENT}, quý FA3 mới nhất) từ bundle; chỉ lấy ngày <= as_of."""
    kq, inc = {}, {}
    for r in _rows(os.path.join(bundle_dir, "events.csv")):
        m = re.search(r"Quarter\s*(\d)\s*/\s*(\d{4})", r.get("event") or "")
        if r.get("type") == "KQQY" and m and r.get("date") and r["date"] <= as_of:
            kq.setdefault((int(m.group(1)), int(m.group(2))), []).append(date.fromisoformat(r["date"]))
    for r in _rows(os.path.join(bundle_dir, "bctc_cong_bo.csv")):
        if r.get("public_date") and r["public_date"] <= as_of:
            inc[(int(r["quarter"]), int(r["year"]))] = date.fromisoformat(r["public_date"])
    ky = None
    for r in _rows(os.path.join(bundle_dir, "fundamentals_quarterly.csv")):
        m = re.match(r"(\d{4})Q(\d)$", r.get("period") or "")
        if m and qend(int(m.group(2)), int(m.group(1))).isoformat() < as_of:
            ky = (int(m.group(2)), int(m.group(1)))
    return kq, inc, ky


def _pub(k, kq, inc):
    if kq.get(k):
        return min(kq[k]), "KQQY"
    if k in inc:
        return inc[k], "INCOME_STATEMENT.PUBLIC_DATE"
    return None, None


def _ngay_som(k, kq, inc):
    """Ngày công bố LẦN ĐẦU của kỳ k: sớm nhất trong các nguồn; bỏ ngày kiểm toán/soát xét (muộn hơn cuối kỳ + 45 ngày)."""
    c = [(x, "KQQY") for x in kq.get(k, ())]
    if k in inc:
        c.append((inc[k], "PUBLIC_DATE"))
    c = [t for t in c if t[0] <= qend(*k) + timedelta(days=TRAN_LAN_DAU)]
    return min(c) if c else (None, None)


def _uoc_n(kn, kq, inc):
    """N = ngày công bố lần đầu ước tính của kỳ kn: trung vị của tối đa 3 năm gần nhất có số liệu (tìm lùi tối đa 5 năm),
    mỗi ngày dời về năm của kn; cần >= 2 năm, không thì hạn công bố lần đầu. Trả (N, nguon_N, cờ)."""
    mau, nguon, nam = [], set(), []
    for n in range(1, 6):
        if len(mau) == 3:
            break
        dd, sc = _ngay_som((kn[0], kn[1] - n), kq, inc)
        if dd:
            mau.append(_plus_years(dd, n).toordinal())
            nguon.add(sc)
            nam.append(kn[1] - n)
    if len(mau) >= 2:
        mau.sort()
        m = len(mau) // 2
        o = mau[m] if len(mau) % 2 else (mau[m - 1] + mau[m] + 1) // 2
        return (date.fromordinal(o), f"TRUNG_VI_{len(mau)}_NAM_TRUOC(Q{kn[0]}/{','.join(map(str, sorted(nam)))};" + "+".join(sorted(nguon)) + ")",
                "N_UOC_TINH")
    return qend(*kn) + timedelta(days=HAN_LAN_DAU), f"HAN_CONG_BO_LAN_DAU_30_NGAY(Q{kn[0]})", "N_UOC_TINH_LUAT"


def tinh(as_of, fa3, ta, close, kq, inc, ky):
    """Khối `demo_trong_so` (dict) hoặc None khi thiếu FA3 / TA / quý BCTC (thiếu thì ghi lý do trong `co`)."""
    if fa3 is None or ta is None or ky is None:
        return {"phien_ban_quy_tac": VERSION, "muc_tieu_demo": None,
                "co": ["THIEU_FA3" if fa3 is None else None, "THIEU_TA" if ta is None else None,
                       "THIEU_KY_BCTC" if ky is None else None]}
    moc, flags, k = date.fromisoformat(as_of), [], ky
    ldate = qend(*k) + timedelta(days=HAN_LUAT)
    dd, src = _pub(k, kq, inc)
    if dd is None:
        dd, src = ldate, "HAN_LUAT_30"
        flags.append("U_UOC_TINH")
    elif src != "KQQY":
        flags.append("U_TU_INCOME_STATEMENT")
    U, nsrc = next_bd(dd), None
    if U > moc:  # công bố đúng ngày chạy hoặc chưa có: BCTC dùng được mới nhất là quý trước
        flags.append("NGHI_NHIN_TRUOC")
        kp = (k[0] - 1, k[1]) if k[0] > 1 else (4, k[1] - 1)
        dp, psrc = _pub(kp, kq, inc)
        if dp is None:
            dp, psrc = qend(*kp) + timedelta(days=HAN_LUAT), "HAN_LUAT_30"
            flags.append("U_UOC_TINH")
        U, src = next_bd(dp), psrc + "(QUY_TRUOC)"
        N, nsrc, cf = _uoc_n(k, kq, inc)
        flags.append(cf)
        if N <= U:
            N, nsrc = qend(*k) + timedelta(days=HAN_LAN_DAU), f"HAN_CONG_BO_LAN_DAU_30_NGAY(Q{k[0]})"
    else:
        k2 = _nxt(*k)
        N, nsrc, cf = _uoc_n(k2, kq, inc)
        flags.append(cf)
        if N <= U:
            N, nsrc = qend(*k2) + timedelta(days=HAN_LAN_DAU), f"HAN_CONG_BO_LAN_DAU_30_NGAY(Q{k2[0]})"
            if "N_UOC_TINH_LUAT" not in flags:
                flags.append("N_UOC_TINH_LUAT")
    if N <= U:
        N = U + timedelta(days=1)
    pos = min(1.0, max(0.0, (moc - U).days / (N - U).days))
    w = min(W_MAX, max(W_MIN, W_MAX - (W_MAX - W_MIN) * pos))
    if moc > N:
        flags.append("QUA_N_CHUA_CO_BCTC_MOI")
    md = w * fa3 + (1 - w) * ta
    return {"phien_ban_quy_tac": VERSION, "ky_bctc": f"Q{k[0]}/{k[1]}", "gia_FA": fa3, "ta": ta, "trong_so_FA": round(w, 6),
            "trong_so_TA": round(1 - w, 6), "U": U.isoformat(), "N": N.isoformat(), "nguon_U": src, "nguon_N": nsrc,
            "vi_tri_chu_ky": round(pos, 6), "muc_tieu_demo": round(md, 2),
            "upside_demo": round(md / close - 1, 6) if close else None, "co": flags}


def khoi(bundle_dir, as_of, fa3, ta, close):
    """Đọc bundle rồi tính; lỗi đọc không làm hỏng lượt chạy (khối ghi `loi`)."""
    try:
        return tinh(as_of, fa3, ta, close, *doc_bundle(bundle_dir, as_of))
    except Exception as e:  # noqa: BLE001 - trường song song không được làm hỏng bài Z2
        return {"phien_ban_quy_tac": VERSION, "muc_tieu_demo": None, "loi": f"{type(e).__name__}: {str(e)[:200]}"}
