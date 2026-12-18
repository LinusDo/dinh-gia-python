"""the_gbq — thẻ bối cảnh 3 cấp dựng chỉ từ bundle GBQ FIIN của lần chạy (nền tảng, 03/12/2026, PROVISIONAL).

Chủ dự án 03/12/2026 duyệt đưa demo P0 lên nền tảng; nền tảng chỉ có GBQ FIIN (MCP fiin), không có FiinX, không có websearch. Thẻ đọc các
tệp của bundle (prepare): fundamentals_quarterly.csv, prices_daily.csv, index_daily.csv, market_snapshot.json (tỷ giá Vietcombank công
khai), su_kien.csv, news.csv và ba tệp bundle_version 8 (boi_canh_nganh.csv, boi_canh_tin.csv, boi_canh_hang_hoa.csv; lib/bundle.py).

- Mọi số do code tính, kể cả số suy ra (lãi suất thực trả quy năm, giá so với VN-Index và ngành, thay đổi so với cùng kỳ). Mỗi số là
  một dữ kiện {id, label, value, unit, period, nguon, cap, ben_ngoai}: gói tổng hợp đăng ký thành nguồn [Sx] để tầng A kiểm số trong chữ
  (lib/lap_luan_pack.py), bộ kiểm lập luận tra giá trị (lib/lap_luan.py).
- Biến của danh mục (references/boi-canh/bien-so.json) không có nguồn trên nền tảng thì ghi "chưa có dữ liệu" kèm lý do.
- Sự kiện: tin bản quyền (GET_NEWS) của vĩ mô, ngành và chính mã; lịch sự kiện FIIN (CORPORATEACTION_EVENT). Sự kiện sắp tới: ngày FIIN
  công bố sau ngày dữ liệu, và kỳ BCTC kế tiếp suy từ ngày công bố BCTC quý gần nhất trong lịch FIIN (ghi "dự kiến").
Hàm thuần trên tệp bundle: cùng bundle cho cùng thẻ.
Bảng, tệp bundle, cột, đơn vị, nguồn in ra, làn của các chuỗi số (VN-Index, dầu Brent, WTI, vàng, tỷ giá) và nguồn của các khối BCTC, giá,
ngành, tin, lịch đọc từ bảng ánh xạ references/boi-canh/anh-xa-gbq.json (lib/anh_xa_gbq.py, 09/12/2026); biến gắn chuỗi theo id ở tệp đó.
"""
import csv
import datetime as dt
import math
import json
import os
import re
import statistics

from lib import anh_xa_gbq as A
from lib import boi_canh as B
from lib import su_kien

CHUA_CO = B.CHUA_CO
LY_DO_NEN_TANG = "nền tảng chỉ có GBQ FIIN; nguồn số của biến này (FiinX, websearch) chưa nối"
# Chuỗi số thẻ dựng từ tệp bundle: {tên chuỗi: [dòng ánh xạ kiểu bundle]}, dòng đầu là mục của thẻ vĩ mô, các dòng sau là biến cùng chuỗi.
# Tệp ánh xạ hỏng không chặn import (lap_luan_pack import module này): dung() ném lỗi, lap_luan_pack.apply bắt, gói không có bước lập luận.
try:
    CHUOI, _NT, _LOI_ANH_XA = A.chuoi_bundle(), A.nguon_the(), None
except (OSError, ValueError, KeyError) as _e:
    CHUOI, _NT, _LOI_ANH_XA = {}, {}, _e
_HANG_HOA = [c for c, rs in CHUOI.items() if rs[0]["tep"] == "boi_canh_hang_hoa.csv"]
NGUON = {} if _LOI_ANH_XA else dict({k: v["nguon_in"] for k, v in _NT.items()}, chi_so=CHUOI["vnindex"][0]["nguon_in"],
                                    ty_gia=CHUOI["ty_gia"][0]["nguon_in"], **({"hang_hoa": CHUOI[_HANG_HOA[0]][0]["nguon_in"]} if _HANG_HOA else {}))
LAN_THE = {k: v["lan"] for k, v in _NT.items()}
SO_TIN = {"vi_mo": 15, "nganh": 15, "doanh_nghiep": 10}
KHONG_CO_BIEN = "chưa có dữ liệu biến bên ngoài cho ngành này"
# Cạnh đã kiểm định và bác bỏ (closed) của mô hình mạng kinh tế ACBS v6.2.0 (PO duyệt DR-165 ngày 02/12/2026; knowledge-store/_nguon-ngoai):
# biến của danh mục khớp mẫu chữ thì không làm biến ngưỡng sai cho các ngành đó (None = mọi ngành). Không đưa số của mô hình vào thẻ.
BAC_BO_MANG = [(r"liên ngân hàng|qua đêm", ("ngan_hang",), "lãi suất liên ngân hàng không truyền sang chi phí vốn ngân hàng (ib_on → Banks)"),
               (r"bộ đệm", None, "độ mỏng bộ đệm tổng hợp không có kỹ năng dự báo lợi suất ngành (G → mọi ngành)"),
               (r"chuỗi cung ứng", None, "sản lượng chuỗi cung ứng không truyền sang lợi nhuận báo cáo (wio → ngành)")]
LOAI_LICH = ("AGME", "EGME", "BALLOT", "KQQY", "KQCT", "DIV", "ISS", "TS", "MOVE")


def meeting_type(title):
    if re.search(r"đại hội đồng cổ đông|đhđcđ|đhcđ|shareholders.? meeting", title, re.I):
        return "EGME" if re.search(r"bất thường|extra[- ]?ordinary", title, re.I) else "AGME"
    return None


def unique_meetings(rows):
    """Gộp các dòng cùng loại và ngày họp, ưu tiên lịch công bố có ngày đăng ký."""
    meetings, out = {}, []
    for row in rows:
        code = row.get("type")
        kind = meeting_type(row.get("event") or "") if code == "BOICANH" else code
        if kind not in ("AGME", "EGME"):
            out.append(row)
            continue
        when = row.get("issue_date") or row.get("record_date") or row.get("public_date")
        key = (kind, when)
        if key not in meetings:
            meetings[key] = len(out)
            out.append(row)
        else:
            i = meetings[key]
            rank = lambda r: (r.get("type") == kind, bool(r.get("record_date")), r.get("public_date") or "")
            if rank(row) > rank(out[i]):
                out[i] = row
    return [{**r, "event": su_kien.mo_ta({**r, "type": meeting_type(r.get("event") or "")})}
            if r.get("type") == "BOICANH" and re.search(r"shareholders.? meeting", r.get("event") or "", re.I)
            else r for r in out]


def _rows(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x


def _pct(a, b):
    return None if a in (None, 0) or b is None else (b / a - 1) * 100


def _ky(q):
    """2026Q3 → Q3/2026."""
    return f"Q{q[-1]}/{q[:4]}" if len(q) == 6 and q[4] == "Q" else q


def _gia_tai(rows, day, col="close"):
    """Giá đóng cửa của phiên cuối không sau `day` (rows sắp theo ngày)."""
    out = None
    for r in rows:
        if r["date"] <= day and _f(r.get(col)) is not None:
            out = _f(r[col])
    return out


class The:
    def __init__(self, ticker, as_of):
        self.ticker, self.as_of = ticker, as_of
        self.facts = []
        self.the = {}

    def fact(self, cap, fid, label, value, unit, period, nguon, ben_ngoai):
        if value is None:
            return None
        fid = f"bc.{fid}"
        self.facts.append({"id": fid, "label": label, "value": round(float(value), 6), "unit": unit, "period": period,
                           "nguon": nguon, "cap": cap, "ben_ngoai": bool(ben_ngoai)})
        return fid


def _lui(day, months):
    d = dt.date.fromisoformat(day)
    y, m = divmod(d.month - 1 - months, 12)
    y, m = d.year + y, m + 1
    for dd in (d.day, 28):
        try:
            return dt.date(y, m, min(dd, 28 if dd == 28 else dd)).isoformat()
        except ValueError:
            continue
    return dt.date(y, m, 28).isoformat()


def _bien_dong(rows, day, col="close"):
    now = _gia_tai(rows, day, col)
    return {k: _pct(_gia_tai(rows, _lui(day, m), col), now) for k, m in (("r3", 3), ("r6", 6), ("r12", 12))}, now


def _thanh_khoan_3t(rows, day):
    """Bình quân mỗi phiên của cửa sổ ba tháng, lấy mẫu ở phiên cuối từng tháng."""
    ds = {r["date"]: v for r in rows if r["date"] <= day and (v := _f(r.get("vnindex_value_bn"))) is not None
          and math.isfinite(v) and v >= 0}
    dates = sorted(ds)
    ends = {d[:7]: d for d in dates}
    out = []
    for month, d in ends.items():
        begin = _lui(d, 3)
        if begin < dates[0]:
            continue
        vv = [ds[k] for k in dates if begin < k <= d]
        out.append({"ky": month, "gia_tri": sum(vv) / len(vv)})
    return out


def _du_no_ky_quy(rows, day):
    """Tổng dư nợ theo cùng tập công ty có đủ số trong mỗi quý được dùng."""
    by_quarter = {}
    for r in sorted(rows, key=lambda r: r.get("as_of") or ""):
        if r.get("field") != "margin_loans" or r.get("unit") != "bn_vnd" or not r.get("as_of") or r["as_of"] > day:
            continue
        if (v := _f(r.get("value"))) is not None and math.isfinite(v) and v >= 0:
            ky = r.get("period") or ""
            if re.fullmatch(r"20\d{2}Q[1-4]", ky) and ky <= f"{day[:4]}Q{(int(day[5:7]) - 1) // 3 + 1}":
                by_quarter.setdefault(ky, {})[r["ticker"]] = v
    if not by_quarter:
        return [], 0
    cohort = set(by_quarter[max(by_quarter)])
    return [{"ky": ky, "gia_tri": sum(c[k] for k in sorted(cohort))}
            for ky, c in sorted(by_quarter.items()) if cohort <= c.keys()], len(cohort)


def _chung_khoan(t, folder, day, bien_ng, lk):
    tk = _thanh_khoan_3t(_rows(os.path.join(folder, "vnindex_daily.csv")) or [], day)
    margin, n = _du_no_ky_quy(_rows(os.path.join(folder, "sector_panel", "panel.csv")) or [], day)
    for bid, cap, ten, u, nguon, chuoi, scope in (
        ("ck.thanh_khoan", "thi_truong", "Giá trị giao dịch bình quân mỗi phiên của VN-Index trong 3 tháng",
         "ty_dong_phien", "Giá trị giao dịch VN-Index trong vnindex_daily.csv", tk, "thi_truong"),
        ("ck.du_no_margin", "nganh", "Dư nợ ký quỹ của các công ty chứng khoán trong mẫu",
         "bn_vnd", "Dư nợ ký quỹ theo quý trong bảng dữ liệu ngành", margin, "tong_nganh"),
    ):
        if bid not in lk or not chuoi:
            continue
        v = chuoi[-1]["gia_tri"]
        ky = f"3 tháng đến {day}" if cap == "thi_truong" else chuoi[-1]["ky"]
        fid = t.fact(cap, bid, ten, v, u, ky, nguon, True)
        t.facts[-1]["pham_vi"] = scope
        if cap == "nganh":
            t.facts[-1]["so_ma"] = n
            t.facts[-1]["ten_cach_tinh"] = "tổng cùng mẫu"
        bien_ng.append({"id": bid, "gia_tri": v, "ky": ky, "nguon": nguon, "xu_huong": chuoi, "du_kien": [fid],
                        "loai_nguon": "ban_quyen"})


def bo_sung_chung_khoan(res, folder, ticker, day):
    """Đưa các chuỗi của bộ kiểm lập luận vào thẻ Tổng hợp."""
    if res.get("nganh_danh_muc") != "chung_khoan":
        return
    t, bien = The(ticker, day), []
    _chung_khoan(t, folder, day, bien, set(res["lien_ket"]))
    co = {b["id"] for b in bien}
    th = res["the"]["nganh"]
    th["bien"] = [b for b in th["bien"] if b["id"] not in co] + bien
    res["facts"].extend(t.facts)
    res["ben_ngoai"].extend(f["id"] for f in t.facts)
    for bid in co:
        res["dm_ngoai"].pop(f"dm:{bid}", None)
    res["thieu"] = [k for k in res["thieu"] if k.removeprefix("nganh:") not in co]


def _tin(rows, nhom, n):
    out = []
    for r in sorted([r for r in rows or [] if nhom is None or r.get("nhom") == nhom], key=lambda r: (r["public_date"], r["id"]), reverse=True)[:n]:
        out.append({"id": f"tin:{r['id']}", "ngay": r["public_date"], "mo_ta": r["title"], "tom_tat": r.get("tom_tat") or "",
                    "nguon": f"GET_NEWS {r['id']} ({r.get('source')})", "loai": LAN_THE["tin"]})
    return out


def rui_ro_nganh(path=None):
    """{khoá thẻ ngành: {bien, cam}} của references/boi-canh/rui-ro-nganh.json (rút từ thực đơn chỉ số ngành); không có tệp thì rỗng."""
    path = path or os.path.join(os.path.dirname(B.DANH_MUC), "rui-ro-nganh.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f).get("nganh") or {}


def dong_nganh(ticker, path=None):
    """Dòng của mã trong bảng ngành của chủ dự án (references/sector_keys.csv); không có thì {}."""
    path = path or os.path.join(os.path.dirname(os.path.dirname(B.DANH_MUC)), "sector_keys.csv")
    if not ticker or not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r.get("ma") == ticker:
                return r
    return {}


def icb4_cua(ticker, path=None):
    """ICB4 của mã theo bảng ngành của chủ dự án; không có thì None."""
    return (dong_nganh(ticker, path).get("icb4") or "").strip() or None


def _theo_icb4(dm, icb, rr):
    for k, v in rr.items():
        if icb and icb in [str(x) for x in v.get("icb4") or []]:
            return k, (dm.get("nganh") or {}).get(k) or {}
    return None


def khung_chung(ticker):
    """Mã có dòng trong bảng ngành của chủ dự án (sector_keys.csv) mà không có sector_key ("khung chung"): khoá của snapshot nếu có là
    giá trị tham-so-ma.csv ghi đè cho công cụ định giá (FPT, CMG, ELC, VJC = retail), không phải ngành của bối cảnh (việc 14, 09/12/2026)."""
    dong = dong_nganh(ticker)
    return bool(dong) and not (dong.get("sector_key") or "").strip() and not gom_nganh(ticker)


def gom_nganh(ticker, path=None):
    """Cột gom_nganh của mã trong tham-so-ma.csv (cạnh sector_keys.csv): chủ dự án gom hẳn mã về ngành đó, kể cả bối cảnh (VPL = realestate,
    09/12/2026); khi có, khoá của snapshot là ngành của bối cảnh. None khi không có."""
    path = path or os.path.join(os.path.dirname(os.path.dirname(B.DANH_MUC)), "tham-so-ma.csv")
    if not ticker or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if r.get("ma") == ticker:
                return (r.get("gom_nganh") or "").strip() or None
    return None


def khoa_nganh(dm, ticker, sector_key, rr=None):
    """(khoá thẻ ngành, mục ngành của danh mục) cho lớp bối cảnh (04/12/2026). Thứ tự:
    1. mã mà bảng ngành của chủ dự án (sector_keys.csv) không gán sector_key ("khung chung"): nhóm phụ của rui-ro-nganh.json có
       ICB4 của mã, không có thì không có thẻ ngành (việc 14, 09/12/2026). Nhóm phụ thắng `sector_key` truyền vào, vì `sector_key` của snapshot có thể là giá trị ghi đè của
       tham-so-ma.csv cho công cụ định giá (FPT = retail, quyết định 17/11/2026), không phải ngành của rủi ro (FPT dùng biến bán lẻ là sai);
    2. ngành của danh mục có đúng sector_key; 3. mục của rui-ro-nganh.json có đúng sector_key; 4. mục có ICB4 của mã.
    bảng sector_keys.csv, tham-so-ma.csv còn dùng cho định giá nên lớp bối cảnh tra riêng, không sửa bảng. Không có thì (None, {})."""
    rr = rui_ro_nganh() if rr is None else rr
    dong = dong_nganh(ticker)
    icb = (dong.get("icb4") or "").strip() or None
    if khung_chung(ticker):
        # Việc 14 (09/12/2026): mã "khung chung" của bảng ngành mà snapshot mang khoá do tham-so-ma.csv ghi đè cho công cụ định giá
        # (FPT, CMG, ELC, VJC = retail) chỉ lấy thẻ ngành theo ICB4; không có nhóm phụ thì không có thẻ ngành, như trước khi ghi đè
        # (VJC hàng không không nhận biến của bán lẻ).
        return _theo_icb4(dm, icb, rr) or (None, {})
    for k, v in (dm.get("nganh") or {}).items():
        if sector_key and v.get("sector_key") == sector_key:
            return k, v
    if sector_key:
        for k, v in rr.items():
            if v.get("sector_key") == sector_key:
                return k, (dm.get("nganh") or {}).get(k) or {}
    return _theo_icb4(dm, icb, rr) or (None, {})


def lien_ket(dm, nganh_key, rr=None):
    """[(id, mục)] biến của danh mục gắn với ngành `nganh_key` (khoá ngành của danh mục) làm biến ngưỡng sai (04/12/2026, chủ dự án duyệt):
    biến vĩ mô nêu ĐÍCH DANH ngành ở `nganh` (khoá '*' không tính: gắn mọi ngành là bối cảnh chung, không phải rủi ro của ngành; Brent '*'
    "chi phí vận chuyển, năng lượng" là lỗi MWG 03/12/2026) và biến riêng của ngành không phải số của doanh nghiệp (ben_ngoai khác false).
    Ngành không có trong danh mục thì rỗng."""
    if not nganh_key:
        return []
    rr = rui_ro_nganh() if rr is None else rr
    chung = [(b["id"], b) for b in dm.get("nganh_chung") or [] if b.get("ben_ngoai") is not False]   # doanh thu, LNST, P/E, P/B cùng ngành
    if nganh_key in rr:   # thực đơn chỉ số ngành (04/12/2026): đúng danh sách biến rủi ro của ngành, trừ biến cấm
        muc = {i: m for i, (_, _, m) in B.chi_muc_bien(dm).items()}
        cam = {c.get("bien") for c in rr[nganh_key].get("cam") or []}
        out = [(i, muc[i]) for i in rr[nganh_key].get("bien") or [] if i in muc and i not in cam]
        out += [(i, b) for i, b in chung if i not in {x for x, _ in out}]
    else:
        out = [(b["id"], b) for b in dm.get("vi_mo") or [] if nganh_key in (b.get("nganh") or {})]
        out += [(b["id"], b) for b in ((dm.get("nganh") or {}).get(nganh_key) or {}).get("bien") or [] if b.get("ben_ngoai") is not False]
        out += chung
    return [(i, b) for i, b in out if not bac_bo(b, nganh_key)]


CHIEU_XAU = {"tren": "xấu khi tăng", "duoi": "xấu khi giảm"}


def ly_do_bien(dm, nganh_key, rr=None):
    """{id biến: lời ngắn vì sao biến tác động tới ngành; chiều xấu} của các biến ngưỡng sai của ngành (lien_ket, trừ biến chung cùng ngành)
    (lô lln8, 04/12/2026). Lý do: `y` của danh mục cho ngành đó (biến vĩ mô: nganh.<khoá>.y; biến riêng ngành: y), không có thì ghi chú động
    lực của thực đơn (rui-ro-nganh.json chi_tiet.<biến>.dong_luc); chiều: chieu_xau của thực đơn. Chỉ để agent biết lý do khi chọn biến;
    không ép biến."""
    if not nganh_key:
        return {}
    rr = rui_ro_nganh() if rr is None else rr
    ct = (rr.get(nganh_key) or {}).get("chi_tiet") or {}
    chung = {b.get("id") for b in dm.get("nganh_chung") or []}
    out = {}
    for i, b in lien_ket(dm, nganh_key, rr):
        if i in chung:
            continue
        theo_nganh = (b.get("nganh") or {}).get(nganh_key) if isinstance(b.get("nganh"), dict) else None
        y = (theo_nganh or {}).get("y") if isinstance(theo_nganh, dict) else None
        y = y or (b.get("y") if not isinstance(b.get("nganh"), dict) else None)
        c = ct.get(i) or {}
        txt = "; ".join(x for x in (str(y or c.get("dong_luc") or "").strip(), CHIEU_XAU.get(c.get("chieu_xau"), "")) if x)
        if txt:
            out[i] = txt[:160]
    return out


def bac_bo(muc, nganh_key):
    """Lý do bác bỏ (cạnh closed của mô hình mạng kinh tế) khi biến `muc` vào ngành `nganh_key`; None khi không bị bác bỏ."""
    import re
    chu = f"{muc.get('id', '')} {muc.get('ten', '')}".lower()
    for mau, nganh, ly_do in BAC_BO_MANG:
        if (nganh is None or nganh_key in nganh) and re.search(mau, chu):
            return ly_do
    return None


def chuoi_gan(lk, chuoi):
    """Id các biến gắn ngành (của lien_ket) đo bằng chuỗi `chuoi` của CHUOI (dòng ánh xạ cùng chuỗi; bundle chỉ có tỷ giá USD/VND nên
    cntt.ty_gia_jpy không có dòng)."""
    ids = {r["id"] for r in CHUOI.get(chuoi) or []}
    return [i for i, b in lk if i in ids]


def the_ngoai(as_of, ticker, nganh_key, goc=None):
    """Thẻ dựng ở máy (knowledge-store; cầu nối thẻ 04/12/2026, PROVISIONAL) đúng ngày dữ liệu: {cấp: thẻ} từ
    references/boi-canh/the/<as_of>/ (vi_mo-vn.json, nganh-<khoá ngành>.json, doanh_nghiep-<MÃ>.json). Không có thì rỗng (thẻ chỉ từ GBQ)."""
    goc = goc or os.path.join(os.path.dirname(B.DANH_MUC), "the", str(as_of))
    out = {}
    for cap, ten in (("vi_mo", "vi_mo-vn.json"), ("nganh", f"nganh-{nganh_key}.json" if nganh_key else None),
                     ("doanh_nghiep", f"doanh_nghiep-{ticker}.json")):
        p = os.path.join(goc, ten) if ten else None
        if p and os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            if str(d.get("ngay_du_lieu")) == str(as_of):
                if "bien" in d:
                    d["bien"] = [b for b in (d["bien"] or []) if b.get("id") != "bds.tin_dung_bds"]
                out[cap] = d
    return out


def _don_vi_ngan(chu):
    s = str(chu or "").split("(")[0].strip()
    return s


def no_vay(row):
    a, b = _f(row.get("st_debt")), _f(row.get("lt_debt"))
    return None if a is None and b is None else (a or 0) + (b or 0)


def no_vay_binh_quan(rows, i):
    if i < 1:
        return None
    old, new = rows[i-1], rows[i]
    def index(row):
        year, quarter = row["period"].split("Q")
        return 4 * int(year) + int(quarter)
    if index(new) != index(old) + 1:
        return None
    values = [_f(r.get(k)) for r in (old, new) for k in ("st_debt", "lt_debt")]
    return sum(values) / 2 if None not in values else None


def lai_suat_thuc(rows, i):
    """Lãi vay quý quy năm trên nợ vay bình quân, theo cùng cơ sở của thẻ."""
    lv = _f(rows[i].get("interest_expense"))
    d0, d1 = no_vay(rows[i - 1]) if i >= 1 else None, no_vay(rows[i])
    if lv is None or not d1:
        return None
    return abs(lv) * 4 / ((d0 + d1) / 2 if d0 else d1) * 100


def dung(folder, ticker, as_of, sector_key=None, dm=None, the_goc=None, company_type=None):
    """{the: {vi_mo, nganh, doanh_nghiep}, facts: [...], ben_ngoai: [fact id], su_kien_sap_toi: [...]} từ bundle `folder`."""
    if _LOI_ANH_XA:
        raise ValueError(f"bảng ánh xạ GBQ hỏng: {_LOI_ANH_XA}")
    dm = dm or B.danh_muc()
    t = The(ticker, as_of)
    vd = dt.date.fromisoformat(as_of).strftime("%d/%m/%Y")
    nganh_dm = khoa_nganh(dm, ticker, sector_key)
    lk = lien_ket(dm, nganh_dm[0])
    gan = {c: chuoi_gan(lk, c) for c in CHUOI}   # chuỗi số gắn ngành: chỉ những chuỗi này là biến ngưỡng sai; dầu, tỷ giá chỉ vào thẻ khi gắn
    tin = _rows(os.path.join(folder, "boi_canh_tin.csv"))
    # ---------------------------------------------------------------------------------------------------- vĩ mô
    # Chuỗi số của bundle: bảng ánh xạ (A) cho tệp, cột, nhãn, đơn vị, nguồn, làn; dòng đầu của chuỗi là mục của thẻ.
    cs = CHUOI["vnindex"][0]
    idx = _rows(os.path.join(folder, cs["tep"])) or []
    bd, vni = _bien_dong(idx, as_of, cs["cot_tep"])
    bien_vm = []
    if vni is not None:
        # VN-Index luôn vào thẻ (thị trường đang phản ánh gì, giá so với VN-Index); biến ngưỡng sai chỉ khi ngành gắn nó (chứng khoán).
        ids = [t.fact("vi_mo", cs["id"], cs["ten"], vni, cs["don_vi"], vd, cs["nguon_in"], bool(gan["vnindex"]))]
        ids += [t.fact("vi_mo", f"{cs['id']}.{k}", f"{cs['ten']} thay đổi {m} tháng", v, "%", f"{m} tháng tới {vd}", cs["nguon_in"],
                       bool(gan["vnindex"])) for k, m, v in (("r3", 3, bd["r3"]), ("r6", 6, bd["r6"]), ("r12", 12, bd["r12"]))]
        bien_vm.append({"id": cs["id"], "gia_tri": vni, "don_vi": cs["don_vi_chu"], "ky": as_of, "nguon": cs["nguon_in"], "loai_nguon": cs["lan"],
                        "ngay": as_of, "bien_dong": bd, "du_kien": [i for i in ids if i]})
    tep_hh = {}
    for chuoi in _HANG_HOA:
        r0 = CHUOI[chuoi][0]
        bid, ten, unit, dv, cot = r0["id"], r0["ten"], r0["don_vi"], r0["don_vi_chu"], r0["cot_tep"]
        if not gan[chuoi]:   # ngành không có biến này trong danh mục: không đưa khối hàng hoá vào thẻ (WTI, vàng chưa gắn ngành nào)
            continue
        if r0["tep"] not in tep_hh:
            tep_hh[r0["tep"]] = _rows(os.path.join(folder, r0["tep"]))
        s = sorted([r for r in tep_hh[r0["tep"]] or [] if r["ma"] == r0["ma"]], key=lambda r: r["thang"])
        if not s:
            bien_vm.append({"id": bid, "gia_tri": CHUA_CO, "ly_do": f"bundle chưa có {r0['tep']}"})
            continue
        last = _f(s[-1][cot])
        prev3 = _f(s[-4][cot]) if len(s) >= 4 else None
        prev12 = _f(s[-13][cot]) if len(s) >= 13 else None
        ngay_vn = dt.date.fromisoformat(s[-1]["ngay"]).strftime("%d/%m/%Y")
        ids = [t.fact("vi_mo", bid, ten, last, unit, ngay_vn, r0["nguon_in"], True),
               t.fact("vi_mo", f"{bid}.r3", f"{ten} thay đổi 3 tháng", _pct(prev3, last), "%", f"3 tháng tới {ngay_vn}", r0["nguon_in"], True),
               t.fact("vi_mo", f"{bid}.r12", f"{ten} thay đổi 12 tháng", _pct(prev12, last), "%", f"12 tháng tới {ngay_vn}", r0["nguon_in"], True)]
        bien_vm.append({"id": bid, "gia_tri": last, "don_vi": dv, "ky": s[-1]["thang"], "nguon": r0["nguon_in"], "loai_nguon": r0["lan"],
                        "ngay": s[-1]["ngay"], "xu_huong": [{"ky": r["thang"], "gia_tri": _f(r[cot])} for r in s[-13:][::3]],
                        "du_kien": [i for i in ids if i]})
    tg = CHUOI["ty_gia"][0]
    snap = {}
    if os.path.exists(os.path.join(folder, tg["tep"])):
        with open(os.path.join(folder, tg["tep"]), encoding="utf-8") as f:
            snap = json.load(f)
    if _f(snap.get(tg["cot_tep"])) and gan["ty_gia"]:
        ngay_tg = snap.get(tg.get("cot_ngay")) or as_of
        fid = t.fact("vi_mo", tg["id"], tg["ten"], _f(snap[tg["cot_tep"]]), tg["don_vi"], ngay_tg, tg["nguon_in"], True)
        bien_vm.append({"id": tg["id"], "gia_tri": _f(snap[tg["cot_tep"]]), "don_vi": tg["don_vi_chu"], "ky": ngay_tg,
                        "nguon": tg["nguon_in"], "loai_nguon": tg["lan"], "ngay": ngay_tg, "du_kien": [fid]})
    co_so = {f["id"] for f in t.facts}
    co_chuoi = {i for c, rs in CHUOI.items() if f"bc.{rs[0]['id']}" in co_so
                for i in gan[c]}   # biến gắn ngành đã có chuỗi số trong thẻ
    co = {b["id"] for b in bien_vm}
    lk_ids = {i for i, _ in lk}
    for b in dm.get("vi_mo") or []:   # biến vĩ mô của danh mục chỉ vào thẻ khi gắn đích danh ngành
        if b["id"] not in co and b["id"] in lk_ids:
            bien_vm.append({"id": b["id"], "gia_tri": CHUA_CO, "ly_do": LY_DO_NEN_TANG})
    t.the["vi_mo"] = {"cap": "vi_mo", "khoa": "vn", "ngay_du_lieu": as_of, "bien": bien_vm, "su_kien": _tin(tin, "vi_mo", SO_TIN["vi_mo"]),
                      "nhan_dinh": {"chu": "Thẻ dựng bằng code từ GBQ FIIN; chưa có nhận định viết tay.", "nhan": "AI soạn, chưa duyệt (code)"}}
    # ---------------------------------------------------------------------------------------------------- ngành
    ng = _rows(os.path.join(folder, "boi_canh_nganh.csv"))
    tt_nganh, bien_ng = {}, []
    if ng:
        rows = [{k: (_f(v) if k not in ("ma", "ngay_cuoi") else v) for k, v in r.items()} for r in ng]
        tt_nganh = B.thi_truong_nganh([{"ma": r["ma"], "r3": r["r3"], "r6": r["r6"], "r12": r["r12"], "von_hoa": r["von_hoa_bn"]} for r in rows],
                                      bo_qua=(ticker,))
        for k, m in (("r3", 3), ("r6", 6), ("r12", 12)):   # giá cổ phiếu cùng ngành: bối cảnh thị trường, không phải biến của danh mục
            v = (tt_nganh.get(k) or {})
            t.fact("nganh", f"ng.{k}.trung_vi", f"Giá cổ phiếu cùng ngành thay đổi {m} tháng (trung vị, {v.get('so_ma')} mã)", v.get("trung_vi"),
                   "%", f"{m} tháng tới {vd}", NGUON["nganh"], False)
            t.fact("nganh", f"ng.{k}.von_hoa", f"Giá cổ phiếu cùng ngành thay đổi {m} tháng (bình quân theo vốn hoá)", v.get("theo_von_hoa"),
                   "%", f"{m} tháng tới {vd}", NGUON["nganh"], False)
    ten_nganh = nganh_dm[0] or ("khac" if khung_chung(ticker) else (sector_key or "khac"))   # việc 14: VJC không mang tên "retail"
    for b in (nganh_dm[1].get("bien") or []):
        bien_ng.append({"id": b["id"], "gia_tri": CHUA_CO, "ly_do": LY_DO_NEN_TANG})
    t.the["nganh"] = {"cap": "nganh", "khoa": ten_nganh, "sector_key": sector_key, "ngay_du_lieu": as_of, "bien": bien_ng,
                      "su_kien": _tin(tin, "nganh", SO_TIN["nganh"]), "thi_truong": {"nganh": tt_nganh, "nguon": NGUON["nganh"]},
                      "nhan_dinh": {"chu": "Thẻ dựng bằng code từ GBQ FIIN; chưa có nhận định viết tay.", "nhan": "AI soạn, chưa duyệt (code)"}}
    # ---------------------------------------------------------------------------------------------------- doanh nghiệp
    # Bundle dựng lại ở máy (không có fundamentals_quarterly.csv) dùng tệp dự phòng cùng cột; trên nền tảng tệp này không có.
    fq = [r for r in (_rows(os.path.join(folder, "fundamentals_quarterly.csv")) or _rows(os.path.join(folder, "fundamentals_quarterly.boi_canh.csv"))
                      or []) if "Q" in r.get("period", "")]
    fq.sort(key=lambda r: r["period"])
    if company_type is None and os.path.isfile(os.path.join(folder, "profile.json")):
        with open(os.path.join(folder, "profile.json"), encoding="utf-8") as f:
            company_type = json.load(f).get("company_type")
    if company_type == "SECURITIES":
        from lib.bundle import lai_vay
        for r in fq:
            r["interest_expense"] = lai_vay(r.get("interest_expense"), r.get("st_debt"), r.get("lt_debt"), company_type)
    bien_dn = []
    if len(fq) >= 5:
        q, q4 = fq[-1], fq[-5]
        k, k4 = _ky(q["period"]), _ky(q4["period"])

        lv, lv4 = (abs(_f(q.get("interest_expense"))) if _f(q.get("interest_expense")) is not None else None,
                   abs(_f(q4.get("interest_expense"))) if _f(q4.get("interest_expense")) is not None else None)
        pairs = [("dn.lai_vay", "Chi phí lãi vay", lv, lv4, "bn_vnd"),
                 ("dn.no_vay_bq", "Nợ vay bình quân", no_vay_binh_quan(fq, len(fq)-1), no_vay_binh_quan(fq, len(fq)-5), "bn_vnd"),
                 ("dn.lai_suat_thuc", "Lãi suất thực trả quy năm (lãi vay quý × 4 / nợ vay bình quân)", lai_suat_thuc(fq, len(fq) - 1), lai_suat_thuc(fq, len(fq) - 5), "%"),
                 ("dn.no_vay", "Nợ vay cuối quý", no_vay(q), no_vay(q4), "bn_vnd"),
                 ("dn.xdcb", "Xây dựng cơ bản dở dang", _f(q.get("cip")), _f(q4.get("cip")), "bn_vnd"),
                 ("dn.dt_tai_chinh", "Doanh thu tài chính", _f(q.get("fin_income")), _f(q4.get("fin_income")), "bn_vnd"),
                 ("dn.doanh_thu", "Doanh thu thuần", _f(q.get("revenue")), _f(q4.get("revenue")), "bn_vnd"),
                 ("dn.lnst_me", "LNST công ty mẹ", _f(q.get("npat_parent")), _f(q4.get("npat_parent")), "bn_vnd")]
        rev, rev4 = _f(q.get("revenue")), _f(q4.get("revenue"))
        gp, gp4 = _f(q.get("gross_profit")), _f(q4.get("gross_profit"))
        pairs.append(("dn.bien_gop", "Biên lợi nhuận gộp", gp / rev * 100 if rev and gp is not None else None,
                      gp4 / rev4 * 100 if rev4 and gp4 is not None else None, "%"))
        for bid, ten, a, a4, unit in pairs:
            ids = [t.fact("doanh_nghiep", f"{bid}.{q['period']}", f"{ten} {k}", a, unit, k, NGUON["bctc"], False),
                   t.fact("doanh_nghiep", f"{bid}.{q4['period']}", f"{ten} {k4}", a4, unit, k4, NGUON["bctc"], False)]
            if unit == "%":
                ids.append(t.fact("doanh_nghiep", f"{bid}.thay_doi", f"{ten}, thay đổi {k} so với {k4} (điểm %)",
                                  None if a is None or a4 is None else a - a4, "pp", f"{k} so với {k4}", NGUON["bctc"], False))
            else:
                ids.append(t.fact("doanh_nghiep", f"{bid}.yoy", f"{ten}, {k} so với {k4}", _pct(a4, a), "%", f"{k} so với {k4}", NGUON["bctc"], False))
            bien_dn.append({"id": bid, "gia_tri": a if a is not None else CHUA_CO, "ly_do": None if a is not None else "bundle thiếu cột",
                            "ky": k, "nguon": NGUON["bctc"], "loai_nguon": LAN_THE["bctc"], "ngay": as_of,
                            "xu_huong": [{"ky": _ky(r["period"]), "gia_tri": _f(r.get(c))} for r in fq[-5:] for c in
                                         ({"dn.lai_vay": "interest_expense", "dn.xdcb": "cip", "dn.dt_tai_chinh": "fin_income",
                                           "dn.doanh_thu": "revenue", "dn.lnst_me": "npat_parent"}.get(bid, "_"),) if _f(r.get(c)) is not None],
                            "du_kien": [i for i in ids if i]})
    gia = _rows(os.path.join(folder, "prices_daily.csv")) or []
    bdg, close = _bien_dong(gia, as_of)
    nguon_gia = NGUON["gia"]
    minh = next((r for r in ng or [] if r["ma"] == ticker), None)
    if close is None and minh:  # bundle thiếu giá ngày: dùng dòng của chính mã trong boi_canh_nganh.csv (chưa cộng cổ tức tiền)
        bdg = {k: _f(minh.get(k)) for k in ("r3", "r6", "r12")}
        nguon_gia = NGUON["nganh"] + " (giá chưa cộng cổ tức tiền)"
    tt_dn = {"gia": bdg, "vnindex": bd, "nganh": tt_nganh}
    for k, m in (("r3", 3), ("r6", 6), ("r12", 12)):
        t.fact("doanh_nghiep", f"dn.gia.{k}", f"Giá {ticker} thay đổi {m} tháng", bdg.get(k), "%", f"{m} tháng tới {vd}",
               nguon_gia, False)
        if bdg.get(k) is not None and bd.get(k) is not None:
            t.fact("doanh_nghiep", f"dn.gia.{k}.so_vnindex", f"Giá {ticker} so với VN-Index {m} tháng (điểm %)", bdg[k] - bd[k], "pp",
                   f"{m} tháng tới {vd}", nguon_gia, False)
        med = (tt_nganh.get(k) or {}).get("trung_vi")
        if bdg.get(k) is not None and med is not None:
            t.fact("doanh_nghiep", f"dn.gia.{k}.so_nganh", f"Giá {ticker} so với trung vị ngành {m} tháng (điểm %)", bdg[k] - med, "pp",
                   f"{m} tháng tới {vd}", nguon_gia, False)
    for k, m in (("kn3", 3), ("kn6", 6), ("kn12", 12)):
        since = _lui(as_of, m)
        vals = [_f(r.get("foreign_net_bn")) for r in gia if since < r["date"] <= as_of and _f(r.get("foreign_net_bn")) is not None]
        if not vals and minh and _f(minh.get(f"{k}_bn")) is not None:
            vals = [_f(minh[f"{k}_bn"])]
        if vals:
            t.fact("doanh_nghiep", f"dn.khoi_ngoai.{k}", f"Khối ngoại mua ròng {ticker} {m} tháng", sum(vals), "bn_vnd", f"{m} tháng tới {vd}",
                   NGUON["gia"], False)
    su = []
    for r in unique_meetings(_rows(os.path.join(folder, "su_kien.csv")) or []):
        # Chỉ loại sự kiện là chất xúc tác (như khoá chat_xuc_tac.loai của f2-config); bỏ báo cáo riêng của công ty mẹ.
        title = su_kien.mo_ta(r)
        if r.get("type") not in LOAI_LICH or not title:
            continue
        ngay = max([d for d in (r.get("exright_date"), r.get("record_date"), r.get("issue_date")) if d] or [r.get("public_date") or ""])
        su.append({"id": f"lich:{r.get('type')}:{r.get('public_date')}:{ngay}", "ngay": ngay, "ngay_cong_bo": r.get("public_date"),
                   "mo_ta": title, "ma_su_kien": r.get("type"), "nguon": NGUON["lich"], "loai": LAN_THE["lich"],
                   "sap_toi": bool(ngay and ngay > as_of)})
    sap_toi = [s for s in su if s["sap_toi"]]
    kqqy = sorted([s for s in su if s["ma_su_kien"] in ("KQQY", "KQCT") and "holding" not in (s["mo_ta"] or "").lower()],
                  key=lambda s: s["ngay_cong_bo"] or "")
    if kqqy and fq:
        last = kqqy[-1]["ngay_cong_bo"]
        qy, qn = int(fq[-1]["period"][:4]), int(fq[-1]["period"][-1])
        ny, nq = (qy + 1, 1) if qn == 4 else (qy, qn + 1)
        thang = _lui(last, -3)[:7]
        du_kien = {"id": f"lich:du_kien:Q{nq}/{ny}", "ngay": f"{thang[5:7]}/{thang[:4]}", "ngay_cong_bo": as_of,
                   "mo_ta": f"Báo cáo tài chính Q{nq}/{ny} (dự kiến, BCTC Q{qn}/{qy} công bố {dt.date.fromisoformat(last).strftime('%d/%m/%Y')})",
                   "nguon": NGUON["lich"] + ", suy từ ngày công bố BCTC quý gần nhất", "loai": LAN_THE["lich"], "sap_toi": True, "du_kien": True}
        su.append(du_kien)
        sap_toi.append(du_kien)
    tin_dn = []
    for r in sorted(_rows(os.path.join(folder, "news.csv")) or [], key=lambda r: (r["public_date"], r["id"]), reverse=True)[:SO_TIN["doanh_nghiep"]]:
        tin_dn.append({"id": f"tin:{r['id']}", "ngay": r["public_date"], "mo_ta": r["title"], "tom_tat": "",
                       "nguon": f"GET_NEWS {r['id']} ({r.get('source')})", "loai": LAN_THE["tin"]})
    t.the["doanh_nghiep"] = {"cap": "doanh_nghiep", "khoa": ticker, "nganh": ten_nganh, "ngay_du_lieu": as_of, "bien": bien_dn,
                             "su_kien": su + tin_dn, "thi_truong": tt_dn,
                             "nhan_dinh": {"chu": "Thẻ dựng bằng code từ GBQ FIIN; chưa có nhận định viết tay.", "nhan": "AI soạn, chưa duyệt (code)"}}
    # ------------------------------------------------------------------------------- cầu nối thẻ dựng ở máy (04/12/2026)
    # Số bản quyền (GBQ, FiinX) thành dữ kiện in được; số nội bộ (websearch, mô hình) chỉ vào bản ghi lập luận (noi:<id>); biến vĩ mô của
    # thẻ vĩ mô chỉ lấy khi gắn ngành; sự kiện của thẻ bổ sung (sắp tới: ngày sau ngày dữ liệu).
    ngoai, noi_bo, co_the = the_ngoai(as_of, ticker, nganh_dm[0], the_goc), {}, set()
    ten_bien = {i: m.get("ten") for i, (_, _, m) in B.chi_muc_bien(dm).items()}
    ten_bien.update({b["id"]: b.get("ten") for b in dm.get("nganh_chung") or []})
    day0 = dt.date.fromisoformat(as_of)
    for cap, d in ngoai.items():
        for b in d.get("bien") or []:
            v, bid = b.get("gia_tri"), b.get("id")
            if not isinstance(v, (int, float)) or isinstance(v, bool) or not bid or bid in co_chuoi:
                continue
            if cap == "vi_mo" and bid not in lk_ids:   # biến vĩ mô chỉ vào thẻ khi danh mục gắn ngành
                continue
            nhan = ten_bien.get(bid) or bid
            ngoai_nganh = bid in lk_ids and cap != "doanh_nghiep"
            if b.get("loai_nguon") == "ban_quyen":
                fid = t.fact(cap, f"the.{bid}", nhan, v, "the", str(b.get("ky") or as_of), b.get("nguon") or "thẻ bối cảnh", ngoai_nganh)
                if fid:
                    t.facts[-1]["don_vi_chu"] = _don_vi_ngan(b.get("don_vi"))
                    co_the.add(bid)
            else:
                noi_bo[f"noi:{bid}"] = {"label": nhan, "value": round(float(v), 6), "don_vi": _don_vi_ngan(b.get("don_vi")), "ky": b.get("ky"),
                                        "nguon": b.get("nguon"), "loai": "noi_bo", "ben_ngoai": ngoai_nganh}
                co_the.add(bid)
        da_co = {s["id"] for s in t.the[cap].get("su_kien") or []}
        for s in d.get("su_kien") or []:
            sid0 = str(s.get("id") or "")
            key = f"tin:{sid0[4:]}" if sid0.startswith("tin.") else f"lich:the:{sid0}"
            if not sid0 or key in da_co:
                continue
            ngay = B._ngay(s.get("ngay"))
            ev = {"id": key, "ngay": s.get("ngay"), "mo_ta": s.get("mo_ta"), "tom_tat": s.get("tom_tat") or "", "nguon": s.get("nguon"),
                  "loai": s.get("loai") or "noi_bo", "sap_toi": bool(ngay and ngay > day0), "the": True}
            t.the[cap].setdefault("su_kien", []).append(ev)
            if ev["sap_toi"]:
                sap_toi.append(ev)
        t.the[cap]["the_may"] = {"ngay_du_lieu": d.get("ngay_du_lieu"), "han_dung": d.get("han_dung"), "lan_ghi": d.get("lan_ghi")}
    for th in t.the.values():   # mục "chưa có dữ liệu" mà thẻ ở máy đã có số
        for b in th.get("bien") or []:
            if b.get("gia_tri") == CHUA_CO and b.get("id") in co_the:
                b.update(gia_tri="the_may", ly_do="số lấy từ thẻ dựng ở máy (references/boi-canh/the)")
    # Biến gắn ngành chưa có số (dm:<id>): làm ngưỡng sai chỉ khi tin nêu đúng số hiện tại. Biến chung của ngành không có số thì bỏ.
    chung = {b["id"] for b in dm.get("nganh_chung") or []}
    dm_ngoai = {f"dm:{i}": b.get("ten") or i for i, b in lk if i not in co_chuoi and i not in co_the and i not in chung}
    return {"the": t.the, "facts": t.facts, "ben_ngoai": [f["id"] for f in t.facts if f["ben_ngoai"]], "su_kien_sap_toi": sap_toi,
            "dm_ngoai": dm_ngoai, "noi_bo": noi_bo, "nganh_danh_muc": nganh_dm[0], "lien_ket": sorted(lk_ids),
            "ly_do_bien": ly_do_bien(dm, nganh_dm[0]),
            "the_may": sorted(ngoai),
            "thieu": [f"{c}:{b['id']}" for c, th in t.the.items() for b in th["bien"] if b.get("gia_tri") == CHUA_CO]}


def chi_muc(ket_qua):
    """{khoá dẫn chứng: mục}: dữ kiện (id), sự kiện và tin (id) của ba thẻ; dùng cho bộ kiểm lập luận."""
    out = {f["id"]: f for f in ket_qua["facts"]}
    for th in ket_qua["the"].values():
        for s in th.get("su_kien") or []:
            out[s["id"]] = s
    return out
