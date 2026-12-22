"""Cách công ty mẹ của L1 v2.7.8 (holding v1.0, `quick_model/holding.py`), theo G338 và G338B của nền tảng.

Nhận bảng dự phóng trực tiếp của mã công ty mẹ (DataFrame, đồng, cột "2025 A", "2026 F", "2026Q4 F") và thư mục CSV có cả
BCTC công ty con. Trả bảng đã thay kết quả kinh doanh các kỳ dự phóng cùng khối thông tin, hoặc lý do lùi về cách trực tiếp.

Theo từng quý, từng dòng kết quả kinh doanh x, với công ty con i có tỷ lệ sở hữu sᵢ:
- phần của công ty con: x của nó (100%); LNST mẹ: sᵢ × LNST mẹ của nó; LNST cổ đông không kiểm soát: KKS + (1 − sᵢ) × LNST mẹ;
- phần còn lại R = công ty mẹ − Σ phần công ty con, dự phóng bằng bình quân `window_quarters` quý thực tế gần nhất;
- dự phóng = Σ phần công ty con (L1 của gói chạy trên BCTC công ty con, không chính sách cổ tức) + R̂; năm không có quý dự
  phóng = Σ năm của công ty con + 4 × R̂; năm có quý = cộng bốn quý (quý đã công bố lấy số thực tế của công ty mẹ).
Bảng cân đối, dòng tiền và mọi dòng không thuộc kết quả kinh doanh ở các kỳ dự phóng để trống. Cấu hình: `cau_hinh/holdings.json`.
"""

import math
from dataclasses import dataclass

import pandas as pd

from .du_lieu import ThieuDuLieu, config, year_quarters

PARENT, MINORITY = "npat_parent", "npat_minority"
CACH_BVPS = ("cong_lai_giu_lai", "hien_tai")
# Lỗi dữ liệu của một công ty con: mô hình công ty con không chạy được thì lùi về cách trực tiếp, không dừng mã.
LOI_CON = (ValueError, KeyError, IndexError, ArithmeticError, FileNotFoundError)


@dataclass(frozen=True)
class CongTyCon:
    ma: str
    nhom: str
    ty_le: float  # lợi ích kinh tế của công ty mẹ
    ngay: str = ""
    nguon: str = ""


@dataclass(frozen=True)
class CongTyMe:
    ma: str
    nhom: str
    so_quy: int
    con: tuple[CongTyCon, ...]


def cau_hinh():
    c = config("holdings")
    if c.get("bvps_12t") not in CACH_BVPS:
        raise ValueError(f"holdings.json: bvps_12t chỉ nhận {', '.join(CACH_BVPS)}")
    return c


def khai_bao(ma):
    """CongTyMe của mã khi khoá `bat` bật, None với mã khác hoặc khi tắt."""
    c = cau_hinh()["holdings"].get(str(ma).upper())
    if not c or not c.get("bat"):
        return None
    con = tuple(CongTyCon(s["ticker"].upper(), s["family"], float(s["share"]), s.get("as_of", ""), s.get("source", ""))
                for s in c["subsidiaries"])
    sai = [s.ma for s in con if not 0.0 < s.ty_le <= 1.0]
    if sai:
        raise ValueError(f"holdings.json {ma}: tỷ lệ sở hữu ngoài (0; 1] cho {sai}")
    return CongTyMe(str(ma).upper(), c["family"], int(c.get("window_quarters", 8)), con)


def cong_ty_con(ma):
    """{mã công ty con: nhóm BCTC} của mã công ty mẹ đang bật; {} với mã khác. Phía gọi lấy BCTC các mã này cùng thư mục."""
    me = khai_bao(ma)
    return {s.ma: s.nhom for s in me.con} if me else {}


def phan_cua_con(line, values, parent, share):
    """Phần của công ty con trong số hợp nhất: dòng toàn bộ 100%; LNST mẹ = s × LNST mẹ; KKS = KKS + (1 − s) × LNST mẹ."""
    if line == PARENT:
        return share * parent
    if line == MINORITY:
        return values + (1.0 - share) * parent
    return values


def _du_phong(cols):
    return [c for c in cols if str(c).endswith(" F")]


def _chay_con(con, folder, years, tinh_bang, quy_cuoi, goc, cua_so, lines):
    """Trả (bảng công ty con, None) hoặc (None, lý do không trừ được)."""
    try:
        b = tinh_bang(folder, con.ma, con.nhom, years, None)
    except LOI_CON as e:
        return None, f"không có dữ liệu / không chạy được: {type(e).__name__}: {str(e)[:160]}"
    if b.h.periods_by("Q")[-1] != quy_cuoi or b.h.origin != goc:
        return None, (f"quý công bố mới nhất {b.h.periods_by('Q')[-1]} / năm gốc {b.h.origin} "
                      f"khác công ty mẹ {quy_cuoi} / {goc}")
    if b.h.history("Q", cua_so, lines).loc["net_revenue"].isna().any():
        return None, f"thiếu số thực tế trong {len(cua_so)} quý {cua_so[0]}–{cua_so[-1]}"
    return b, None


def _phan_con_lai(h, con, bang, cua_so, lines):
    """R̂: bình quân theo dòng của R = công ty mẹ − Σ phần công ty con trên cửa sổ quý."""
    R = h.history("Q", cua_so, lines).astype(float).copy()
    for s in con:
        sh = bang[s.ma].h.history("Q", cua_so, lines).astype(float).fillna(0.0)
        for line in lines:
            R.loc[line] = R.loc[line] - phan_cua_con(line, sh.loc[line], sh.loc[PARENT], s.ty_le)
    return R.mean(axis=1, skipna=True).where(R.notna().any(axis=1))


def _cong(con, bang, r_hat, lines, col, so_ky):
    """Σ phần công ty con của cột `col` + so_ky × R̂."""
    tong = pd.Series(0.0, index=lines)
    for s in con:
        b = bang[s.ma]
        t = b.quarterly if "Q" in col.split()[0] else b.annual
        v = t[col].reindex(lines).astype(float).fillna(0.0)  # dòng công ty con không báo cáo = 0
        tong = tong + pd.Series({line: phan_cua_con(line, v[line], v[PARENT], s.ty_le) for line in lines})
    return tong + r_hat * so_ky


def _ket_qua_moi(h, con, bang, r_hat, lines, nam):
    """(quý dự phóng {quý: Series}, năm dự phóng {năm: Series}) của kết quả kinh doanh hợp nhất."""
    dau = bang[con[0].ma]
    quy = {c[:-2]: _cong(con, bang, r_hat, lines, c, 1.0) for c in _du_phong(dau.quarterly.columns)}
    thuc = h.history("Q", h.periods_by("Q"), lines).astype(float)
    nam_moi = {}
    for y in nam:
        qs = year_quarters(y)
        if not any(q in quy for q in qs):
            nam_moi[y] = _cong(con, bang, r_hat, lines, f"{y} F", 4.0)
            continue
        vals = [quy[q] if q in quy else thuc[q] if q in thuc.columns else None for q in qs]
        if any(v is None for v in vals):
            raise ThieuDuLieu(f"thiếu quý thực tế của năm {y}")
        nam_moi[y] = sum(vals)
    return quy, nam_moi


def _vo(con, bang, nam, he_so):
    """(năm đầu, mã công ty con) mà |LNST mẹ dự phóng| của công ty con vượt `he_so` lần quy mô năm lớn nhất lịch sử."""
    dau = (None, None)
    for s in con:
        a = bang[s.ma].annual
        thuc = [c for c in a.columns if str(c).endswith(" A") and "T" not in str(c)]
        quy_mo = [abs(float(a.loc[ln, c])) for ln in ("net_revenue", "pbt", PARENT) if ln in a.index
                  for c in thuc if a.loc[ln, c] == a.loc[ln, c]]
        tran = max(quy_mo) if quy_mo else 0.0
        for y in nam:
            c = f"{y} F"
            v = float(a.loc[PARENT, c]) if c in a.columns else math.nan
            if not math.isfinite(v) or abs(v) > he_so * tran:
                if dau[0] is None or y < dau[0]:
                    dau = (y, s.ma)
                break
    return dau


def _thay(bang, moi, lines, cat):
    """Cột dự phóng: dòng kết quả kinh doanh lấy số mới (trừ từ năm `cat`), dòng khác để trống."""
    f = bang.copy()
    for c in _du_phong(f.columns):
        k = c[:-2]
        cut = cat is not None and k[:4] >= cat
        v = moi.get(k)
        f[c] = [v[line] if line in lines and v is not None and not cut else math.nan for line in f.index]
    return f


def _co_lo(qs, ys, nam_khong_quy):
    """Cờ lỗ như `bang.tables`: kỳ dự phóng nào lỗ, quý thực tế cuối lỗ, hoặc ba năm đầu có năm LNST mẹ không dương."""
    ky = [qs[c] for c in _du_phong(qs.columns)] + [ys[f"{y} F"] for y in nam_khong_quy]
    thuc = [c for c in qs.columns if c.endswith(" A")]
    return bool(any((k["npat"] < 0) for k in ky) or qs.loc[PARENT, thuc[-1]] <= 0
                or (ys.loc[PARENT, _du_phong(ys.columns)[:3]] <= 0).any())


def _chon_con(me, b, folder, years, tinh_bang, lines):
    """Chạy từng công ty con. Trả (bảng theo mã, danh sách bị loại)."""
    quy = b.h.periods_by("Q")
    cua_so = quy[-me.so_quy:]
    if len(cua_so) < me.so_quy:
        return {}, [{"ticker": s.ma, "reason": f"công ty mẹ chỉ có {len(cua_so)} quý < {me.so_quy} quý"} for s in me.con]
    bang, loai = {}, []
    for s in me.con:
        r, ly_do = _chay_con(s, folder, years, tinh_bang, quy[-1], b.h.origin, cua_so, lines)
        if ly_do:
            loai.append({"ticker": s.ma, "reason": ly_do})
        else:
            bang[s.ma] = r
    return bang, loai


def ap_dung(b, folder, years, tinh_bang):
    """Thay kết quả kinh doanh dự phóng của `b` (bảng trực tiếp) bằng cách công ty mẹ nếu áp được.

    `tinh_bang(folder, ma, nhom, years, policy)` tính bảng của một mã. Trả khối thông tin `cong_ty_me`; `ap_dung` False kèm
    `ly_do` thì `b` giữ nguyên (lùi về cách trực tiếp).
    """
    me, cfg = khai_bao(b.ma), cau_hinh()
    lines = [k for k, v in b.h.lines.items() if v[0] == "IS"]
    bang, loai = _chon_con(me, b, folder, years, tinh_bang, lines)
    if loai:
        return dict(ap_dung=False, ly_do="thiếu số liệu công ty con " + "; ".join(f"{e['ticker']}: {e['reason']}" for e in loai))
    nam = [c[:4] for c in _du_phong(b.annual.columns)]
    try:
        r_hat = _phan_con_lai(b.h, me.con, bang, b.h.periods_by("Q")[-me.so_quy:], lines)
        quy, nam_moi = _ket_qua_moi(b.h, me.con, bang, r_hat, lines, nam)
    except LOI_CON as e:
        return dict(ap_dung=False, ly_do=f"mô hình công ty mẹ lỗi: {type(e).__name__}: {str(e)[:160]}")
    cat, ma_vo = _vo(me.con, bang, nam, float(cfg["vo"]))
    if cat is not None and nam.index(cat) < int(cfg["nam_toi_thieu"]):
        return dict(ap_dung=False, ly_do=f"mô hình của {ma_vo} cho LNST bất thường năm {cat}")
    b.annual = _thay(b.annual, nam_moi, lines, cat)
    b.quarterly = _thay(b.quarterly, quy, lines, cat)
    b.publishable = False
    b.loss = _co_lo(b.quarterly, b.annual, [y for y in nam if not any(q in quy for q in year_quarters(y))])
    return dict(ap_dung=True, so_quy=me.so_quy, cat_tu=cat, vo=ma_vo,
                cong_ty_con=[dict(ma=s.ma, nhom=s.nhom, ty_le=s.ty_le, ngay=s.ngay, nguon=s.nguon) for s in me.con])
