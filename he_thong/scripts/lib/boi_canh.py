"""boi_canh — thẻ bối cảnh 3 cấp (Vĩ mô → Ngành → Doanh nghiệp) và bộ kiểm thẻ. Demo P0 ở máy, 03/12/2026, PROVISIONAL.

Thẻ là bản tóm tắt có cấu trúc của một cấp tại một ngày dữ liệu, dựng sẵn theo lịch và lưu theo ngày (kế hoạch lớp bối cảnh 03/12/2026).
Danh mục biến: references/boi-canh/bien-so.json (lớp ngữ nghĩa). Một thẻ:
  {cap: vi_mo|nganh|doanh_nghiep, khoa, ngay_du_lieu, han_dung, phien_ban_danh_muc,
   bien: [{id, gia_tri | "chưa có dữ liệu", don_vi, ky, xu_huong: [{ky, gia_tri}], nhan_xu_huong, nguon, loai_nguon, ngay, ly_do?}],
   su_kien: [{id, ngay, mo_ta, nguon, loai: ban_quyen|noi_bo, sap_toi?}],
   thi_truong: {...} (thẻ ngành, thẻ doanh nghiệp), nhan_dinh: {chu, nhan}}
Quy định kiểm (kiem_the):
- biến phải có trong danh mục, đúng cấp (thẻ doanh nghiệp được dùng cả biến ngành của ngành mình);
- số nào không có nguồn thì phải ghi đúng chuỗi CHUA_CO kèm lý do; có số thì phải có nguồn, ngày, kỳ;
- mọi ngày (số, sự kiện đã xảy ra) không sau ngày dữ liệu; sự kiện sắp tới (sap_toi) phải là ngày công bố không sau ngày dữ liệu;
- loại nguồn chỉ là ban_quyen (tin, số FIIN/FiinX) hoặc noi_bo (websearch: chỉ lập luận nội bộ, không trích cho khách);
- nhận định có nhãn "AI soạn".
Hàm thuần: cùng thẻ, cùng danh mục cho cùng kết quả.
"""
import datetime as dt
import json
import os
import re

from lib import config

CHUA_CO = "chưa có dữ liệu"
LOAI_NGUON = ("ban_quyen", "noi_bo")
CAP = ("vi_mo", "nganh", "doanh_nghiep")
DANH_MUC = os.path.join(config.SKILL, "references", "boi-canh", "bien-so.json")


def danh_muc(path=DANH_MUC):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def chi_muc_bien(dm):
    """{id biến: (cấp, ngành hoặc None, mục)} của danh mục."""
    out = {b["id"]: ("vi_mo", None, b) for b in dm.get("vi_mo") or []}
    for nganh, khoi in (dm.get("nganh") or {}).items():
        for b in khoi.get("bien") or []:
            out[b["id"]] = ("nganh", nganh, b)
    for b in dm.get("doanh_nghiep") or []:
        out[b["id"]] = ("doanh_nghiep", None, b)
    return out


def _ngay(s):
    """Ngày ISO, DD/MM/YYYY hoặc MM/YYYY (sự kiện chỉ biết tháng: ngày 1 của tháng) → date; không đọc được thì None."""
    s = str(s or "").strip()
    for f in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return dt.datetime.strptime(s[:10], f).date()
        except ValueError:
            pass
    m = re.fullmatch(r"(\d{1,2})/(\d{4})", s)
    return dt.date(int(m.group(2)), int(m.group(1)), 1) if m else None


def kiem_the(the, dm=None):
    """Danh sách lỗi của một thẻ (rỗng = đạt)."""
    dm = dm or danh_muc()
    idx = chi_muc_bien(dm)
    loi = []
    cap, khoa = the.get("cap"), the.get("khoa")
    if cap not in CAP:
        return [f"cấp {cap!r} không hợp lệ"]
    day0 = _ngay(the.get("ngay_du_lieu"))
    if day0 is None:
        return ["thiếu ngày dữ liệu"]
    nganh_the = the.get("nganh") if cap == "doanh_nghiep" else (khoa if cap == "nganh" else None)
    for b in the.get("bien") or []:
        bid = b.get("id")
        if bid not in idx:
            loi.append(f"{bid}: không có trong danh mục biến")
            continue
        cap_b, nganh_b, _ = idx[bid]
        hop_le = (cap_b == cap and (cap_b != "nganh" or nganh_b == nganh_the)) \
            or (cap == "doanh_nghiep" and cap_b == "nganh" and nganh_b == nganh_the) or (cap == "nganh" and cap_b == "vi_mo")
        if not hop_le:
            loi.append(f"{bid}: biến cấp {cap_b}{'/' + nganh_b if nganh_b else ''} không dùng ở thẻ {cap}/{khoa}")
        if b.get("gia_tri") == CHUA_CO:
            if not str(b.get("ly_do") or "").strip():
                loi.append(f"{bid}: ghi '{CHUA_CO}' nhưng thiếu lý do")
            continue
        for k in ("nguon", "ngay", "ky"):
            if not str(b.get(k) or "").strip():
                loi.append(f"{bid}: có số nhưng thiếu {k}")
        if b.get("loai_nguon") not in LOAI_NGUON:
            loi.append(f"{bid}: loại nguồn {b.get('loai_nguon')!r} không hợp lệ")
        d = _ngay(b.get("ngay"))
        if b.get("ngay") and d is None:
            loi.append(f"{bid}: ngày {b.get('ngay')!r} không đọc được")
        elif d and d > day0:
            loi.append(f"{bid}: ngày {b['ngay']} sau ngày dữ liệu {the['ngay_du_lieu']}")
        for x in b.get("xu_huong") or []:
            if x.get("gia_tri") is None:
                loi.append(f"{bid}: điểm xu hướng {x.get('ky')} thiếu số")
    for s in the.get("su_kien") or []:
        sid = s.get("id")
        if s.get("loai") not in LOAI_NGUON:
            loi.append(f"sự kiện {sid}: loại {s.get('loai')!r} không hợp lệ")
        if not str(s.get("nguon") or "").strip():
            loi.append(f"sự kiện {sid}: thiếu nguồn")
        d, cb = _ngay(s.get("ngay")), _ngay(s.get("ngay_cong_bo") or s.get("ngay"))
        if d is None:
            loi.append(f"sự kiện {sid}: thiếu ngày")
        if s.get("sap_toi"):
            if cb is None or cb > day0:
                loi.append(f"sự kiện {sid}: sự kiện sắp tới phải có ngày công bố không sau ngày dữ liệu")
        elif d and d > day0:
            loi.append(f"sự kiện {sid}: ngày {s['ngay']} sau ngày dữ liệu mà không đánh dấu sắp tới")
    nd = the.get("nhan_dinh") or {}
    if not str(nd.get("chu") or "").strip():
        loi.append("thiếu nhận định")
    elif "AI soạn" not in str(nd.get("nhan") or ""):
        loi.append("nhận định thiếu nhãn 'AI soạn'")
    return loi


def muc_cua_the(the):
    """{khoá dẫn chứng: mục} để bộ kiểm lập luận tra: 'the:<khoá thẻ>#<id biến>' và 'the:<khoá thẻ>#<id sự kiện>'."""
    k = the["khoa"]
    out = {f"the:{k}#{b['id']}": b for b in the.get("bien") or [] if b.get("gia_tri") != CHUA_CO}
    out.update({f"the:{k}#{s['id']}": s for s in the.get("su_kien") or []})
    out.update({f"the:{k}#thi_truong.{m}": v for m, v in (the.get("thi_truong") or {}).items()})
    return out


def doi_pct(a, b):
    """% thay đổi từ a tới b; thiếu số thì None."""
    if a in (None, 0) or b is None:
        return None
    return (b / a - 1) * 100


def nhan_xu_huong(diem, nguong=2.0):
    """'tăng', 'giảm', 'đi ngang' theo % thay đổi từ điểm đầu tới điểm cuối của chuỗi (ngưỡng ±`nguong` %)."""
    vals = [x["gia_tri"] for x in diem if isinstance(x.get("gia_tri"), (int, float))]
    if len(vals) < 2:
        return CHUA_CO
    d = doi_pct(vals[0], vals[-1])
    if d is None:
        return CHUA_CO
    return "tăng" if d > nguong else ("giảm" if d < -nguong else "đi ngang")


def thi_truong_nganh(ma_list, bo_qua=()):
    """Trung vị và bình quân theo vốn hoá của biến động giá các mã cùng ngành (bỏ mã trong `bo_qua`). `ma_list`: dòng gia_nganh."""
    rows = [r for r in ma_list if r["ma"] not in bo_qua]
    out = {}
    for k in ("r3", "r6", "r12"):
        vals = sorted(r[k] for r in rows if r.get(k) is not None)
        if not vals:
            out[k] = None
            continue
        n = len(vals)
        med = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2
        w = [(r[k], r["von_hoa"]) for r in rows if r.get(k) is not None and r.get("von_hoa")]
        cw = sum(a * b for a, b in w) / sum(b for _, b in w) if w else None
        out[k] = {"trung_vi": med, "theo_von_hoa": cw, "so_ma": n}
    return out


def luu(the, thu_muc):
    """Ghi thẻ vào <thu_muc>/<ngày dữ liệu>/<cấp>-<khoá>.json (lưu theo ngày)."""
    d = os.path.join(thu_muc, the["ngay_du_lieu"])
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, f"{the['cap']}-{re.sub(r'[^A-Za-z0-9_.-]', '_', the['khoa'])}.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(the, f, ensure_ascii=False, indent=1)
    return p
