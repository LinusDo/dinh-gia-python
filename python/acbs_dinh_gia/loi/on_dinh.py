"""Nối dữ liệu IT với bốn luật G356. Tín hiệu gốc lấy trước khi đổi phương pháp.

Mỗi mã có hai phần trạng thái độc lập: lịch sử theo quý và lần đủ dự phóng (FA bằng đồng/cổ phiếu).
"""
from functools import lru_cache
import logging

from ..cau_hinh import CFG, ROOT
from . import luat_chon_pp as luat, so_lieu as dg

LOG = logging.getLogger("acbs_dinh_gia")
NGAY_GOC = "2026-12-08"


def cau_hinh(ma, family):
    cfg = luat.cau_hinh(CFG.get("update_thuat_toan"))
    if cfg and family == "nonfinancial" and ma not in cfg.get("bo_qua", ()):
        return cfg


@lru_cache
def lich_su():
    return dg.read_json(ROOT / "loi/lich-su-tin-hieu.json")


@lru_cache(maxsize=1)
def _boi_thang():
    """P/E, P/B cuối tháng của mã mà chuỗi ngày thiếu phiên cuối tháng (SBT thiếu 28/04/2023 và 26/04/2024). Ngoài kỳ của bảng thì dùng chuỗi ngày."""
    return dg.read_json(ROOT / "loi/boi-thang.json")


def _dao_dong(snap, q, cfg):
    # Bảng cuối tháng (cùng số với dashboard) chỉ dùng cho điều kiện dao động.
    den = luat.thang_cuoi_quy(q).replace("-", "")
    thang = _boi_thang().get(snap.get("ticker"), {})
    if den in thang and den < snap["data_as_of"][:7].replace("-", ""):
        mau = [v for k, v in sorted(thang.items()) if k <= den]
        return luat.ti_le_dao_dong(mau[-cfg["doi_nhieu"]["so_thang"]:], cfg)
    # Các mã/kỳ ngoài phạm vi bảng chung vẫn đọc chuỗi ngày như trước.
    ngay = {}
    for ten in ("valuation_history", "valuation_daily"):
        for r in dg.rows(snap["bundle_dir"] / (ten + ".csv")):
            if r.get("date") and r["date"] <= snap["data_as_of"]:
                ngay[r["date"]] = (dg.num(r.get("pe")), dg.num(r.get("pb")))
    dong = [(d, pe, pb) for d, (pe, pb) in ngay.items()]
    thang = luat.cuoi_thang(dong, luat.thang_cuoi_quy(q), cfg["doi_nhieu"]["so_thang"])
    return luat.ti_le_dao_dong(thang, cfg)


def _roe(snap, q, cfg):
    # Mẫu IT chỉ có vốn chủ trong tệp quý. Lấy LNST mẹ từ BCTC đã cắt theo ngày, đổi đồng ra tỷ.
    tep = snap["qm"] / "data" / (snap["ticker"].lower() + "_is.csv")
    lai = {}
    for r in dg.rows(tep):
        ky = luat.ma_quy(f"{r['YEAR_REPORT']}Q{r['LENGTH_REPORT']}")
        if ky and (v := dg.num(r.get("ISA22"))) is not None:
            lai[ky] = v / 1e9
    quy = {}
    for r in dg.rows(snap["bundle_dir"] / "fundamentals_quarterly.csv"):
        ky = luat.ma_quy(r.get("period"))
        if ky and ky <= q:
            von = dg.num(r.get("equity_total"))
            me = None if von is None else von - (dg.num(r.get("minority_bs")) or 0)
            lnst = dg.num(r.get("npat_parent"))
            quy[ky] = (lai.get(ky) if lnst is None else lnst), me
    # Không dùng ROE của quý cũ thay cho quý hiện tại khi thiếu đầu vào.
    if any(quy.get(t, (None,))[0] is None for t in range(q - 3, q + 1)):
        return None, None
    if not all(quy.get(t, (None, None))[1] for t in (q - 4, q)):
        return None, None
    try:
        return luat.roe_so_binh_quan(quy, q, cfg)
    except ZeroDivisionError:
        return None, None


def _khoa(snap, q, tin, co_pb, cfg):
    ngay, ma = snap["data_as_of"], snap["ticker"]
    so = snap.setdefault("trang_thai", {})
    ls = so.get("tin_hieu", {})
    if not ls or ls["ngay"] > ngay:
        goc = lich_su() if ngay >= NGAY_GOC else {}
        ls = dict(goc.get("ma", {}).get(ma, {}), nam=goc.get("nam"), ngay=NGAY_GOC)
    if q < (ls.get("quy_cuoi") or 0):
        return False
    doi = luat.doi_hien_tai(ls, q, tin)
    khoa, nam = False, ngay[:4]
    if ls.get("tin_hieu_cuoi") in (1, 2):
        n = luat.so_lan_doi(doi, q, cfg["doi_nhieu"]["so_quy"])
        ti = _dao_dong(snap, q, cfg)
        khoa, nam = luat.xet_khoa(ls.get("khoa", False), ls["nam"], nam, n, ti, co_pb, cfg)
    if ngay >= so.get("tin_hieu", {}).get("ngay", ""):
        # Cùng quý giữ tín hiệu đầu tiên, kể cả lần xét lại khoá đầu năm.
        cuoi = ls["tin_hieu_cuoi"] if ls.get("quy_cuoi") == q and ls.get("tin_hieu_cuoi") else tin
        so["tin_hieu"] = dict(ngay=ngay, nam=nam, doi=doi, quy_cuoi=q, tin_hieu_cuoi=cuoi, khoa=khoa)
    return khoa


def chon(snap, model, pp, co_pb):
    cfg = snap.get("luat")
    q = luat.ma_quy(model.get("last"))
    if not cfg or not q:
        return pp
    tin = 1 if pp == "pe" else 2
    khoa = luat.bat(cfg, "doi_nhieu") and _khoa(snap, q, tin, co_pb, cfg)
    roe, tb = _roe(snap, q, cfg) if luat.bat(cfg, "loi_nhuan_lech") else (None, None)
    kq = luat.chon(tin, khoa=khoa, roe=roe, roe_tb=tb, co_pb=co_pb, cfg=cfg)
    snap["ly_do"] = kq["ly_do"]
    return "pb" if kq["pp"] == 2 else "pe"


def ghi_nhan(snap, pp, fa):
    snap["phuong_phap"] = pp
    cfg = snap.get("luat")
    if not luat.bat(cfg, "giu_gia_tri") or snap.get("lnst_thieu"):
        return
    so = snap.setdefault("trang_thai", {})
    ngay = snap["data_as_of"]
    if ngay >= so.get("du_phong", {}).get("ngay", ""):
        so["du_phong"] = dict(ngay=ngay, gia_tri=fa, pp=pp, so_cp=snap["market"]["shares_outstanding"],
                              luat=[cfg[k]["bat"] for k in luat.DIEM])


def giu(snap):
    cfg = snap.get("luat")
    cu = snap.get("trang_thai", {}).get("du_phong")
    if not luat.giu_gia_tri(cu, snap["data_as_of"], snap["price"], True, cfg):
        return None
    if cu.get("pp") not in ("pe", "pb") or cu.get("luat") != [cfg[k]["bat"] for k in luat.DIEM]:
        return None
    n, n_cu = dg.num(snap["market"].get("shares_outstanding")), dg.num(cu.get("so_cp"))
    if not n or not n_cu or abs(n_cu - n) > 0.01 * n:
        return None
    snap["phuong_phap"] = cu["pp"]
    LOG.info("%s thiếu dự phóng, giữ FA theo %s ngày %s", snap["ticker"], cu["pp"], cu["ngay"])
    return cu["gia_tri"]
