"""Từ dữ liệu một mã theo ngày, tính độc lập TA, FA và LNST công ty mẹ năm sau."""
from ..cau_hinh import NGOAI_LE
from ..du_phong import route, ThieuDuLieu
from . import co_phieu, mo_hinh, so_lieu as dg, du_phong, so_sach, ky_thuat, dinh_gia


def co_ban(snap, query):
    ma, day, org = snap["ticker"], snap["data_as_of"], snap["org"]
    bds = str(org.get("icb_code") or "").zfill(4).startswith("86")
    if NGOAI_LE.get(ma, {}).get("gom_nganh") == "realestate":
        try:
            so_sach.lich_su_pb(snap["bundle_dir"] / "valuation_history.csv", day)
            bds = True
        except so_sach.KhongDinhGia:
            bds = False
    fam = route(org["com_type_code"], org["icb_code"])
    model, books, lnst = None, None, None
    if fam:
        try:
            model = mo_hinh.forecast(snap, query, fam)
        except ThieuDuLieu:
            pass
        if model:
            year = f"{int(day[:4]) + 1} F"
            lnst = dg.num(co_phieu.series(model["annual"], "npat_parent").get(year))
            if not snap["price"]:
                return None, lnst
            if (snap["bundle_dir"] / "valuation_history.csv").is_file():
                books = co_phieu.book(snap, model)
        if not bds:
            fa = dinh_gia.dinh_gia(snap, books, model) if model else du_phong.thay_the(snap)
            return fa, lnst
    elif not bds and org["com_type_code"] not in ("CK", "BH"):
        return None, None
    if not snap["price"]:
        return None, lnst
    try:
        return so_sach.gia_tri(snap, model, books), lnst
    except so_sach.KhongDinhGia as error:
        step = {"NGOAI_KHOANG": 5, "THIEU_LICH_SU": 2, "THIEU_BCTC": 3}.get(error.code)
        return du_phong.thay_the(snap, step, "pb") if step else None, lnst


def tinh(snap, query, proof):
    root, day, ma = snap["bundle_dir"], snap["data_as_of"], snap["ticker"]
    market = dg.read_json(root / "market_snapshot.json")
    if market.get("ticker", ma) != ma or any((market.get(k) or "") > day for k in ("ratio_date", "price_date")):
        raise ValueError(f"Sai mã hoặc ngày thị trường {ma}")
    price = dg.num(market.get("price"))
    prices = root.parent / "extra/prices_daily.csv"
    records = dg.rows(prices if prices.exists() else root / "prices_daily.csv")
    if market.get("price_date") != day or not price:
        price = next((dg.num(r["close"]) for r in records if r["date"] == day), None)
    if not price or price <= 0:
        price = None
    ta = ky_thuat.tinh(records, day, price)
    n, stamp = dg.num(market.get("shares_outstanding")), market.get("ratio_date")
    if not n or n <= 0 or not stamp:
        return None, ta, None
    snap.update(market=market, price=price,
                sector=str(dg.read_json(root / "profile.json").get("icb_code", "")),
                proof=[ma, *proof] if proof else None,
                basis=dict(million=n / 1e6, source=f"share_basis post ({stamp})"))
    fa, lnst = co_ban(snap, query)
    return fa, ta, lnst
