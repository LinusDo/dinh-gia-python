"""Kế hoạch năm từ tin Fiin, bảng đã đối chiếu."""
import datetime as dt
import json
from pathlib import Path
import re

from lib import dai_chung, su_kien
from rut_ke_hoach_nam import ADJUST, APPROVAL, MEETING, PROPOSAL, extract_all

TEN = {"revenue": "Doanh thu", "toi": "Tổng thu nhập hoạt động", "pbt": "LNTT",
       "npat_parent": "LNST công ty mẹ", "npat": "LNST hợp nhất", "npat_unknown": "LNST chưa rõ phạm vi",
       "dividend_payout": "Cổ tức trên LNST", "dividend_cash": "Cổ tức tiền mặt",
       "dividend_stock": "Cổ tức cổ phiếu", "dividend_unknown": "Cổ tức chưa rõ hình thức"}
TEP_F2 = "plan_f2.json"
KINH_DOANH = ("pbt", "npat_parent", "npat", "revenue", "toi")


def noi_dung(r):
    return (r.get("NEWS_FULL_CONTENT") or r.get("NEWS_SHORT_CONTENT") or "").split("Tài liệu đính kèm")[0].strip()


def trich(rows, den):
    # Dùng cùng bộ lọc đề xuất, điều chỉnh, khoảng và phạm vi hợp nhất với bảng kế hoạch.
    news = [dict(r, ngay=r["PUBLIC_DATE"][:10], tieu_de=r["NEWS_TITLE"], nguon=r.get("NEWS_SOURCE"),
                 link=r.get("NEWS_SOURCE_LINK") or f"tin:{r['NEWS_ID']}", noi_dung=noi_dung(r))
            for r in rows if r["PUBLIC_DATE"][:4] == str(den.year)]
    return extract_all(news, den.year, {}, den)


def ghi(folder, ma, den):
    from lib import bundle

    rows = dai_chung.doc(folder, "news_ke_hoach", ma, den.isoformat()) or []
    tin = trich(rows, den)
    goc = bundle.plan_data(ma, den)
    # Cùng bài trong CSV có mã gốc, bản trích SQL có thể chỉ có dấu vân tay.
    for r in tin:
        for muc in ("items", "other_items"):
            for x in (goc or {}).get(muc, []):
                if (r["news_id"].startswith("M-") and x.get("ngay_tin") == r["ngay_tin"] and x["nguon"] == r["nguon"]
                        and x["metric"] == r["chi_tieu"] and x.get("trich_dan") == r["trich_dan"]):
                    r.update(news_id=x["news_id"], link=x["link"])
    plan = bundle.plan_data(ma, den, tin) if tin else None
    bundle.write_json(Path(folder) / TEP_F2, {"data_as_of": den.isoformat(), "ticker": ma, "plan": plan})
    return TEP_F2


def khoang(ct):
    """Hai cận của chỉ tiêu. Kế hoạch một mức có hai cận bằng nhau."""
    from lib.f2_data import number

    a, b = (number(ct.get(k, ct.get("value"))) for k in ("value_low", "value_high"))
    return (a, b) if a is not None and b is not None and a <= b else None


def ti_le(v, muc):
    if v is None or not muc or muc[0] <= 0:
        return None
    a, b = sorted(100 * v / x for x in muc)
    return {"min": a, "max": b} if muc[0] != muc[1] else a


def tinh_trang(res, tin):
    """Giải thích khi bản công bố chỉ dẫn tới nghị quyết mà thiếu số kinh doanh."""
    bao = sorted((r for r in tin if r["PUBLIC_DATE"][:4] == res.as_of[:4] and r.get("NEWS_SOURCE") in {"HOSE", "HNX", "UPCoM"}),
                 key=lambda x: x["PUBLIC_DATE"], reverse=True)
    for r in bao:
        t = r["NEWS_TITLE"]
        if (res.as_of[:4] in t and ADJUST.search(t) and APPROVAL.search(t) and not PROPOSAL.search(t)
                and re.search(r"chỉ tiêu kế hoạch|kế hoạch (?:kinh doanh|sản xuất|hoạt động)", t, re.I)):
            ds = trich([r], dt.date.fromisoformat(res.as_of))
            if not any(x["chi_tieu"] in KINH_DOANH and (x["gia_tri"] or x["gia_tri_tu"]) for x in ds):
                return f"Kế hoạch năm {res.as_of[:4]} đã điều chỉnh, chưa công bố số trong bản tin ({dai_chung.nguon_tin(r)})."
            break
    if not any(khoang(res.ke_hoach.get(k, {})) for k in KINH_DOANH):
        for r in bao:
            t = r["NEWS_TITLE"]
            chu = r.get("NEWS_FULL_CONTENT") or r.get("NEWS_SHORT_CONTENT") or ""
            if (res.as_of[:4] in t and MEETING.search(t) and "thường niên" in t.casefold()
                    and re.search(r"nghị quyết|biên bản", t, re.I)
                    and re.search(r"tài liệu đính kèm", chu, re.I)):
                return (f"Chưa có số kế hoạch năm {res.as_of[:4]}. Bản tin về nghị quyết ĐHĐCĐ chỉ dẫn tới "
                        f"tài liệu đính kèm ({dai_chung.nguon_tin(r)}).")
    return None


def chi_tieu(res):
    from lib import bundle

    path = res._bundle_file(TEP_F2)
    plan = None
    try:
        saved = json.loads(Path(path).read_text(encoding="utf-8")) if path else {}
        if (saved.get("data_as_of"), saved.get("ticker")) == (res.as_of, res.snap["ticker"]):
            plan = saved.get("plan")
    except (OSError, ValueError, AttributeError):
        pass
    nguon = TEP_F2
    if not isinstance(plan, dict):
        nguon = "plan.json"
        try:
            path = res._bundle_file("plan.json")
            plan = json.loads(Path(path).read_text(encoding="utf-8")) if path else None
        except (OSError, ValueError):
            plan = None
    if not isinstance(plan, dict) or str(plan.get("year")) != res.as_of[:4]:
        plan = bundle.plan_data(res.snap["ticker"], dt.date.fromisoformat(res.as_of)) or {}
    ds = {x["metric"]: dict(x, tep=nguon) for key in ("items", "other_items") for x in plan.get(key, [])
          if x.get("metric") in TEN and max(x.get("ngay_tin") or "", x.get("ngay") or "") <= res.as_of}
    if "npat" in ds:
        ds.pop("npat_unknown", None)
    return ds


def luy_ke(res, ct):
    from lib.f2_data import number as so

    nam = res.as_of[:4]
    if ct in ("pbt", "npat_parent"):
        r = res.get(f"f2.q.{ct}_ytd") or {}
        if r.get("state") == "ok" and str(r.get("period")).startswith(nam):
            return so(r["value"])
    if ct not in ("revenue", "npat", "npat_parent", "pbt"):
        return None
    rows = su_kien.read(res.bundle, "fundamentals_quarterly.csv") or []
    quy = {int(x["period"][-1]): so(x.get(ct)) for x in rows if re.fullmatch(nam + "Q[1-4]", x.get("period", ""))
           and int(x["period"][-1]) * 3 <= int(res.as_of[5:7])}
    ky = (res.get("f2.q.pbt_ytd") or {}).get("period") or ""
    moc = re.search(nam + r"Q([1-4])$", ky)
    if (quy and len(quy) == max(quy) and None not in quy.values()
            and (not moc or int(moc[1]) == max(quy))):
        return sum(quy.values())
    return None


def cau_tien_do(res):
    from lib.f2_md import vn

    ky = next((r["period"] for k in ("pbt_q", "toi", "revenue", "npat_parent")
               if (r := res.get(f"f2.q.{k}") or {}) and re.fullmatch(res.as_of[:4] + r"Q[1-4]", str(r.get("period")))), "")
    if not re.fullmatch(res.as_of[:4] + r"Q[23]", ky):
        return None
    thang, nam = int(ky[-1]) * 3, ky[:4]
    so_sanh = []
    for k in ("pbt", "npat_parent", "npat", "revenue", "toi"):
        ct = res.ke_hoach.get(k, {})
        kh = ct.get("value")
        if (ct.get("unit") != "tỷ đồng" or ct.get("moc") or not kh or kh <= 0
                or (ct.get("news_id") and not ct.get("approved"))
                or ct.get("value_low", kh) != ct.get("value_high", kh)):
            continue
        # Khác phạm vi doanh thu thì giữ cách đối chiếu và ghi chú trong bảng.
        if k == "revenue" and "tổng doanh thu" in ct.get("trich_dan", "").lower():
            continue
        if (thuc := luy_ke(res, k)) is not None:
            so_sanh.append((k, kh, thuc, 100 * thuc / kh))
    if not so_sanh:
        return None
    k, kh, thuc, pct = so_sanh[0]
    if so_sanh[-1][0] == "revenue" and k in ("pbt", "npat_parent", "npat"):
        _, kh_dt, _, pct_dt = so_sanh[-1]
        return (f"Sau {thang} tháng, doanh nghiệp hoàn thành {vn(pct_dt, 1)}% kế hoạch doanh thu ({vn(kh_dt)} tỷ đồng) "
                f"và {vn(pct, 1)}% kế hoạch {TEN[k]} ({vn(kh)} tỷ đồng).")
    vat = f"Lũy kế {thang} tháng, {TEN[k]} đạt {vn(thuc)} tỷ đồng"
    if pct > 100:
        return f"{vat}, vượt sớm kế hoạch năm với tỷ lệ hoàn thành {vn(pct, 1)}% (kế hoạch ĐHĐCĐ {vn(kh)} tỷ đồng)."
    if pct < (45 if thang == 6 else 70):
        return (f"Lũy kế {thang} tháng, {TEN[k]} mới hoàn thành {vn(pct, 1)}% kế hoạch ĐHĐCĐ năm {nam} "
                f"({vn(kh)} tỷ đồng).")
    return f"{vat}, hoàn thành {vn(pct, 1)}% kế hoạch ĐHĐCĐ năm {nam} ({vn(kh)} tỷ đồng)."


def bang(res):
    from lib.f2_md import ddmmyyyy, fmt, text

    rows = []
    for k, ct in res.ke_hoach.items():
        bounds = khoang(ct)
        if bounds is None:
            if ct.get("moc") != "không chia":
                continue
            muc = "Không chia"
        else:
            a, b = bounds
            muc = su_kien._so(a) + (f"–{su_kien._so(b)}" if a != b else "")
            muc = (ct.get("moc", "") + " " + muc + ("" if ct["unit"] == "%" else " ") + ct["unit"]).strip()
        thuc = luy_ke(res, k)
        key = "net_revenue" if k == "revenue" else k
        du_phong = (res.value("f2.fin.is." + key) or {}).get(res.as_of[:4] + "F")
        nguon = ct.get("nguon") or "Fiin"
        if ct.get("ngay_tin"):
            nguon += " " + ddmmyyyy(ct["ngay_tin"])
        if ct.get("news_id"):
            if not ct.get("approved"):
                nguon += " · chưa rõ phê duyệt"
        ten = TEN[k]
        if k == "revenue" and "tổng doanh thu" in ct.get("trich_dan", "").lower():
            ten = "Tổng doanh thu (đối chiếu theo doanh thu thuần)"
        if ct.get("unit") != "tỷ đồng" or ct.get("moc"):
            thuc = du_phong = None
        rows.append([ten, muc, fmt(ti_le(thuc, bounds), "pct"), fmt(ti_le(du_phong, bounds), "pct"), text(nguon)])
    return rows
