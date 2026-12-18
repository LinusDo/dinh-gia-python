"""Đo một lần theo ngày chốt, dùng chung số, tên và mốc cho ba vai. Không chọn phương pháp định giá."""
import calendar
import csv
from datetime import date, timedelta
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
from statistics import fmean, median, pstdev

from lib import config, dong_luc_sql

TEP = "dong_luc.json"
PANEL = {"loans_gross": "vm.tin_dung", "nim": "ng.nh_nim", "cof": "vm.lai_suat_huy_dong",
         "npl_ratio_reported": "ng.nh_no_xau", "margin_loans": "ng.ck_margin",
         "advances_from_customers": "ng.bds_mo_ban_gia_ban"}
TONG = {"vm.tin_dung", "ng.ck_margin", "ng.bds_mo_ban_gia_ban", "ng.bh_doanh_thu_phi"}


@lru_cache(maxsize=1)
def danh_muc():
    with open(Path(config.REFERENCES, "boi-canh", "dong-luc.json"), encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def hoat_dong():
    with open(Path(config.REFERENCES, "boi-canh", "phan-loai-hoat-dong.json"), encoding="utf-8") as f:
        return json.load(f)


def recipes(day, T):
    return dong_luc_sql.recipes(day, T, {b["ma_yeu_cau"] for b in danh_muc()["bien"] if b["ma_yeu_cau"]})


def can_nap(manifest):
    meta = (manifest.get("extras") or {}).get("dong_luc") or {}
    return manifest.get("provider") == "gbq-fiin" and meta.get("kho") != os.getenv("RT_DONG_LUC_DATASET", "").strip()


def _so(x):
    try:
        n = float(x)
        if math.isfinite(n) and not isinstance(x, bool):
            return n
    except (ValueError, TypeError, OverflowError):
        return None


def _ngay(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def _cuoi(n):
    y, m = divmod(n - 1, 12)
    return date(y, m + 1, calendar.monthrange(y, m + 1)[1])


def _thang(d):
    return d.year * 12 + d.month


def ghi(folder, data, day, extras):
    """Không trộn kho chuẩn với chuỗi đại diện, kể cả khi kho chỉ có một kỳ."""
    den = date.fromisoformat(str(day))
    codes = {b["ma_yeu_cau"]: b["id"] for b in danh_muc()["bien"] if b["ma_yeu_cau"]}
    rows, kho, thieu = {}, {}, []
    for name, ds in data.items():
        if not name.startswith("dl_"):
            continue
        if not ds:
            thieu.append(name)
        for r in ds or ():
            ky, pub = _ngay(r.get("ky")), _ngay(r.get("ngay_cong_bo"))
            val = _so(r.get("gia_tri"))
            if not ky or ky > den or val is None or (r.get("ngay_cong_bo") and (not pub or pub > den)):
                continue
            n = _thang(ky)
            if name == "dl_kho":
                key = codes.get(r.get("ma"))
                if not (key and pub and r.get("ten") and r.get("don_vi") and r.get("nguon")):
                    continue
                # Kho ngày lấy quan sát cuối tháng đã khép. Kho quý và tháng phải có ngày cuối kỳ.
                freq = str(r.get("tan_suat", "")).casefold()
                if _cuoi(n) > den or (ky != _cuoi(n) and freq not in ("ngày", "daily", "d")):
                    continue
                rec = dict(r, ky=ky.isoformat(), gia_tri=val, ngay_cong_bo=pub.isoformat())
                rank = (ky, _so(r.get("lan_sua")) or 0, pub, str(r.get("ngay_nap", "")))
                bucket = kho.setdefault(key, {})
                if n not in bucket or rank > bucket[n][0]:
                    bucket[n] = (rank, rec)
            elif ky == _cuoi(n) and r.get("id") and r.get("nguon"):
                rows.setdefault(r["id"], {})[n] = dict(r, ky=ky.isoformat(), gia_tri=val)
    for key, bucket in kho.items():
        last = bucket[max(bucket)][1]
        rows[key] = {n: r for n, (_, r) in bucket.items() if r["don_vi"] == last["don_vi"] and r["ten"] == last["ten"]}
    out = {key: [v[n] for n in sorted(v)] for key, v in sorted(rows.items())}
    (Path(folder) / TEP).write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    extras["dong_luc"] = {"kho": os.getenv("RT_DONG_LUC_DATASET", "").strip(), "so_chuoi": len(out),
                          "thieu": sorted(thieu), "cho_nguon": sorted(set(codes) - {r[-1]["ma"] for r in out.values() if r[-1].get("ma")})}
    return [TEP]


def _csv(folder, file):
    path = folder / file
    if path.is_file():
        with path.open(encoding="utf-8-sig", newline="") as f:
            yield from csv.DictReader(f)


def _quy(period):
    m = re.fullmatch(r"(\d{4})Q([1-4])", period or "")
    return int(m[1]) * 12 + int(m[2]) * 3 if m else None


def _panel(folder, sector, den):
    """Mẫu ngoại tuyến mất danh tính từng thành viên. Dựng lại cặp cùng mã từ bảng ngành nếu có."""
    if sector not in ("bank", "realestate", "securities"):
        return {}
    groups, out = {}, {}
    for r in _csv(folder, "sector_panel/panel.csv"):
        key = PANEL.get(r.get("field"))
        n, v, pub = _quy(r.get("period")), _so(r.get("value")), _ngay(r.get("as_of"))
        if key and n and r.get("ticker") and v is not None and pub and pub <= den and _cuoi(n) <= den:
            groups.setdefault(key, {}).setdefault(n, {})[r["ticker"]] = v
    for key, dates in groups.items():
        fn = sum if key in TONG else median
        for n, a in sorted(dates.items()):
            b = dates.get(n - 12, {})
            ids = sorted(a.keys() & b.keys())
            if len(ids) >= 2:
                out.setdefault(key, {})[n] = dict(gia_tri=fn(a[i] for i in ids), cung_ky=fn(b[i] for i in ids),
                                                  so_ma=len(ids), nguon="FIIN · rổ ngành", panel=True)
    return out


def _cong_ty(folder, den, bank):
    """Tận dụng số đã quy đổi của bundle. Dữ liệu kế toán phải có ngày công bố."""
    out = {}

    def them(id_, n, val, source):
        if val is not None and math.isfinite(val):
            out.setdefault("dn." + id_, {})[n] = dict(gia_tri=val, nguon=source)

    pub = {r.get("year", "") + "Q" + r.get("quarter", ""): d for r in _csv(folder, "bctc_cong_bo.csv")
           if (d := _ngay(r.get("public_date"))) and d <= den}
    for r in _csv(folder, "ratios_bank.csv" if bank else "ratios.csv"):
        p = r.get("period")
        if p in pub and (n := _quy(p)) and _cuoi(n) <= den and r.get("field") == "roe":
            them("roe_tang_truong_eps", n, _so(r.get("value")), "FIIN · ROE bốn quý")
    history = {}
    for r in _csv(folder, "fundamentals_quarterly.csv"):
        p = r.get("period")
        if bank or p not in pub or not (n := _quy(p)) or _cuoi(n) > den:
            continue
        history[n] = {k: _so(v) for k, v in r.items()}
    for n, r in history.items():
        source = "BCTC quý · " + pub[str(_cuoi(n).year) + "Q" + str(_cuoi(n).month // 3)].isoformat()
        them("doanh_thu_asp", n, r.get("revenue"), source)
        for id_, a, b in (("bien_gop", "gross_profit", "revenue"), ("cong_suat_capex", "cip", "total_assets"),
                          ("khoan_bat_thuong_ma", "other_net", "pbt")):
            if r.get(a) is not None and (r.get(b) or 0) > 0:
                them(id_, n, 100 * r[a] / r[b], source)
        if (r.get("equity_total") or 0) > 0 and None not in (r.get("st_debt"), r.get("lt_debt")):
            them("no_vay_chi_phi_lai", n, 100 * (r["st_debt"] + r["lt_debt"]) / r["equity_total"], source)
        prev = history.get(n - 3, {}).get("inventory")
        if prev is not None and r.get("inventory") is not None and r.get("cogs"):
            days = (_cuoi(n) - _cuoi(n - 3)).days
            them("ton_kho_von_luu_dong", n, days * (prev + r["inventory"]) / (2 * abs(r["cogs"])), source)
    for r in sorted(_csv(folder, "valuation_history.csv"), key=lambda r: r.get("date", "")):
        d = _ngay(r.get("date"))
        if d and _cuoi(_thang(d)) <= den and (_so(r.get("pe")) or 0) > 0:
            them("boi_so_lich_su", _thang(d), _so(r["pe"]), "FIIN · P/E")
    div = [(d, v) for r in _csv(folder, "dividends.csv") if (d := _ngay(r.get("payment_date"))) and d <= den
           and (pub_day := _ngay(r.get("public_date"))) and pub_day <= den and (v := _so(r.get("value_per_share"))) is not None]
    for r in sorted(_csv(folder, "prices_daily.csv"), key=lambda r: r.get("date", "")):
        d = _ngay(r.get("date"))
        if div and d and _cuoi(_thang(d)) <= den and (_so(r.get("close_raw")) or 0) > 0:
            cash = [v for t, v in div if d - timedelta(days=365) < t <= d]
            if cash:
                them("co_tuc_tang_von", _thang(d), 100 * sum(cash) / float(r["close_raw"]), "FIIN · cổ tức đã trả và giá đóng cửa")
    return out


def _chuan(key, ds, panel, den):
    paired = key in TONG or key.startswith(("ng.nh_", "ng.bh_", "vm.lai_suat_", "vm.tin_dung."))
    rows = {}
    for r in ds:
        ky = _ngay(r.get("ky"))
        pub = _ngay(r.get("ngay_cong_bo"))
        if not ky or ky > den or ((r.get("ma") or r.get("ngay_cong_bo")) and not pub) or (pub and pub > den):
            continue
        n = _thang(ky)
        if _cuoi(n) > den or (not r.get("ma") and ky != _cuoi(n)):
            continue
        if r.get("ma"):
            if r.get("ten") and r.get("don_vi"):
                rows[n] = dict(r, gia_tri=_so(r["gia_tri"]))
            continue
        ratio = (1e-9 if key in TONG or key == "vm.khoi_ngoai" else -100 if key == "ng.bh_boi_thuong"
                 else 100 if paired else 1e-6 if r.get("don_vi", "").startswith("US$ ") else 1)
        v, cu = _so(r.get("gia_tri")), _so(r.get("cung_ky"))
        if v is None or (key == "ng.bh_boi_thuong" and (v > 0 or (cu or 0) > 0)):
            continue
        rows[n] = dict(r, gia_tri=v * ratio, cung_ky=cu * ratio if cu is not None else None)
    if paired and rows and not rows[max(rows)].get("ma") and (
            rows[max(rows)].get("cung_ky") is None or not rows[max(rows)].get("so_ma")):
        if panel.get(key) and max(panel[key]) == max(rows):
            return panel[key]
        # Số tổng của hai tập khác nhau không phải một cặp so sánh.
        rows[max(rows)]["thieu_mau"] = True
    if key in ("vm.thanh_khoan", "vm.khoi_ngoai") and rows and not rows[max(rows)].get("ma"):
        fn = sum if key == "vm.khoi_ngoai" else fmean
        rows = {n: dict(r, gia_tri=fn(rows[i]["gia_tri"] for i in range(n - 2, n + 1)))
                for n, r in rows.items() if n - 1 in rows and n - 2 in rows}
    return rows


def _phan_vi(values, p):
    x = sorted(values)
    rank = (len(x) - 1) * p
    i = int(rank)
    return x[i] + (rank - i) * (x[math.ceil(rank)] - x[i])


def _nguong(rule, rows, sign, cu, v, key):
    """P20/P80 nội suy tuyến tính. SD là độ lệch chuẩn tổng thể. Khoảng lịch sử tính theo lịch."""
    end = max(rows)
    months = int(rule[2:]) if rule.startswith("SD") else 60
    hist = {n: r["gia_tri"] for n, r in rows.items() if end - months < n <= end}
    delta = sign * -1
    # Tổng nhiều công ty: phân vị tăng trưởng cùng mẫu, quy về mức của kỳ so sánh.
    growth = key in TONG and rule == "P" and cu > 0
    if growth:
        hist = {n: v0 / rows[n]["cung_ky"] for n, v0 in hist.items() if (rows[n].get("cung_ky") or 0) > 0}
    if not hist:
        return {}
    span = end - min(hist) + (3 if rows[end].get("so_ma") or _quy_dn(key) else 1)
    if rule == "P" or rule.startswith("SD"):
        if len(hist) < 2:
            return {}
        if rule == "P":
            p = 20 if sign > 0 else 80
            limit = _phan_vi(hist.values(), p / 100) * (cu if growth else 1)
            why = f"Phân vị {p}" + (" tăng trưởng cùng mẫu" if growth else "")
        else:
            limit = fmean(hist.values()) + delta * pstdev(hist.values())
            why = "Bình quân " + ("cộng" if delta > 0 else "trừ") + " một độ lệch chuẩn"
        y, m = divmod(span, 12)
        time = " ".join(s for s in (f"{y} năm" if y else "", f"{m} tháng" if m else "") if s)
        why += f" trong {time} ({len(hist)} kỳ)"
    elif rule.endswith("đ"):
        limit = cu + delta * float(rule[:-1])
        why = "Chênh lệch điểm phần trăm so với cùng kỳ"
    elif rule.endswith("%"):
        limit = cu + abs(cu) * delta * float(rule[:-1]) / 100
        why = "So với kỳ gốc"
    else:
        limit, why = float(rule), "Mốc cố định"
    return dict(nguong=limit, can_cu=why, so_ky=len(hist), so_thang=span, da_cham=(v - limit) * sign <= 0)


def _quy_dn(k):
    return k.startswith("dn.") and k not in ("dn.boi_so_lich_su", "dn.co_tuc_tang_von")


def _ky(n, q):
    d = _cuoi(n)
    return f"Q{d.month // 3}/{d.year}" if q else f"{d.month:02}/{d.year}"


def _tac_dong(b, key, sector, ticker):
    dau, dp, dg = (b[k] for k in ("chieu_tot", "du_phong", "dinh_gia"))
    if key.endswith(".yoy_median"):
        return "+", "Dư nợ" if sector == "bank" else "Doanh thu", "Tăng trưởng"
    if key.endswith(".noii"):
        return "+", "Thu ngoài lãi", "ROE"
    if key.endswith(".vn_nk_tq") and sector != "logistics":
        return "-", "Giá vốn", "ROE"
    if key == "vm.vnindex" and sector not in ("securities", "insurance"):
        dp = ""
    if key == "vm.tin_dung" and sector != "bank":
        dp = "Doanh thu"
    if key == "vm.ty_gia_usd" and sector in ("seafood", "textile", "rubber"):
        return "+", "Doanh thu", "Tăng trưởng"
    if ((key == "hh.gia_hrc" and (sector != "metals" or ticker in hoat_dong()["dung_hrc"]))
            or (key == "hh.gia_duong" and sector == "fnb")):
        return "-", "Giá vốn", "ROE"
    if key.startswith("hh.dau_brent") and sector == "oilgas" and ticker not in hoat_dong()["dung_dau"]:
        return "+", "Doanh thu", "Tăng trưởng"
    return dau, dp, dg


def _do(b, key, rows, sector, ticker, den, *, cung_mua=True):
    if not rows:
        return {"id": key, "ten_hien_thi": b["ten_hien_thi"], "thieu": "Chờ nguồn"}
    n = max(rows)
    r = rows[n]
    k = b["id"]
    q = (str(r.get("tan_suat", "")).casefold() in ("quý", "quarterly", "q") if r.get("ma")
         else _quy_dn(k) or k in TONG or k.startswith(("ng.nh_", "ng.bh_", "vm.lai_suat_")) or key.endswith(".yoy_median"))
    name = r.get("ten") or danh_muc()["ten_chuoi_con"].get(key, b["ten_hien_thi"])
    if r.get("so_ma"):
        name = name.replace("nhóm ", f"nhóm {r['so_ma']} ", 1).replace("các ngân hàng", f"{r['so_ma']} ngân hàng")
    unit = r["don_vi"] if r.get("ma") else b["don_vi"]
    if key.endswith(".yoy_median"):
        unit = "%"
    if key.endswith(".don_gia"):
        unit = "USD/tấn"
    v = r["gia_tri"]
    item = dict(id=key, bien=k, ky=_ky(n, q), gia_tri=v, ten_hien_thi=name, don_vi=unit, nguon=r["nguon"],
                tuoi=_thang(den) - n, loai="kho" if r.get("ma") else b["loai"])
    for attr in ("so_ma", "ma", "ngay_cong_bo"):
        if r.get(attr):
            item[attr] = r[attr]
    if r.get("thieu_mau"):
        return dict(item, thieu="Thiếu danh sách cùng mẫu hai kỳ")
    base = n - (3 if k == "vm.vnindex" else 12)
    cu = r.get("cung_ky")
    if cu is None:
        if base not in rows and not q:
            base = n - 1
        cu = rows.get(base, {}).get("gia_tri")
    if cu is None:
        return dict(item, thieu="Thiếu kỳ so sánh")
    dau, dp, dg = _tac_dong(b, key, sector, ticker)
    sign = 1 if dau == "+" else -1
    diff = v - cu
    change = diff if unit in ("%", "°C") else 100 * diff / cu if cu > 0 and v >= 0 else None
    chieu = "luan_diem" if sign * diff > 0 else "rui_ro" if sign * diff < 0 else "di_ngang"
    follow = _thang(den)
    follow = follow - follow % 3 + 3 if q else follow + 1
    item.update(ky_goc=_ky(base, q), truoc=cu, chenh_lech=diff, thay_doi=change, chieu=chieu,
                chieu_xau="duoi" if sign > 0 else "tren", du_phong=dp, dinh_gia=dg, ky_sau=_ky(follow, q))
    rule = b["cach_dat_nguong"]
    # So sánh kết quả và đặt ngưỡng dự kiến là hai phép tính có kỳ gốc khác nhau.
    ref = cu
    if cung_mua and q and rule.endswith(("%", "đ")):
        ref = rows.get(follow - 12, {}).get("gia_tri")
        if ref is None:
            return dict(item, thieu="Thiếu cùng quý năm trước của kỳ theo dõi")
        item.update(ky_goc_moc=_ky(follow - 12, True), goc_moc=ref,
                    nguon_moc=rows[follow - 12]["nguon"])
    item.update(_nguong(rule, rows, sign, ref, v, key))
    if "ky_goc_moc" in item:
        item["can_cu"] += f" {item['ky_goc_moc']} để hạn chế ảnh hưởng mùa vụ"
    if "nguong" not in item:
        return dict(item, thieu="Thiếu lịch sử đặt ngưỡng")
    # Không giao mốc đã vượt cho ý 7. Giữ mốc gốc và ghi riêng mốc xấu thêm.
    moc = item["nguong"]
    if item["da_cham"]:
        hist = [a["gia_tri"] for i, a in rows.items() if i > n - 60]
        if key in TONG:
            # Phân vị tăng trưởng có thể cao hơn mức hiện tại. Mốc phụ cũng phải cùng mẫu.
            pct = {"ng.ck_margin": 0, "ng.bh_doanh_thu_phi": 5}.get(key)
            if pct is not None and v > cu * (1 + pct / 100):
                item["moc"] = cu * (1 + pct / 100)
                item["moc_bo_sung"] = f"Tăng trưởng {pct}% so với cùng kỳ"
            return item
        if len(hist) < 2:
            return item
        moc = v - sign * pstdev(hist)
        item["moc_bo_sung"] = "Thêm một độ lệch chuẩn theo chiều xấu"
        if key == "hh.gia_hrc" and all(n - i in rows for i in range(6)):
            alt = fmean(rows[n - i]["gia_tri"] for i in range(6)) * (1 - sign * .10)
            if (v - alt) * sign > 0:
                moc = alt
                item["moc_bo_sung"] = "Lệch 10% so với bình quân 6 tháng"
    if (moc >= 0 or key in ("vm.khoi_ngoai", "ng.dien_thuy_van_enso") or v < 0) and round(moc, 2) != round(v, 2):
        item["moc"] = moc
    return item


def do(snap, *, cung_mua=True):
    folder = Path(snap.get("bundle_dir") or ".")
    try:
        data = json.loads((folder / TEP).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict) or not snap.get("data_as_of"):
        return []
    den = _ngay(snap["data_as_of"])
    if not den:
        return []
    data = {k: [r for r in rows if isinstance(r, dict) and _so(r.get("gia_tri")) is not None and r.get("nguon")]
            for k, rows in data.items() if isinstance(rows, list)}
    sector = snap.get("sector_key") or "chung"
    ticker = snap.get("ticker", "")
    duoc = False
    if sector == "chung":
        try:
            profile = json.loads((folder / "profile.json").read_text(encoding="utf-8"))
            duoc = "dược" in str(profile.get("industry_level_4", "")).casefold() or str(profile.get("icb_code")) == "4577"
        except (OSError, ValueError):
            pass
    panel = _panel(folder, sector, den)
    local = _cong_ty(folder, den, sector == "bank")
    out = []
    for b in danh_muc()["bien"]:
        if not {"*", sector}.intersection(b["nganh_ap_dung"]):
            continue
        k = b["id"]
        if (sector in ("securities", "insurance") and k == "dn.bien_gop"
                or k == "hh.vang" and ticker not in hoat_dong()["vang"]
                or k == "ng.dien_thuy_van_enso" and ticker in hoat_dong()["nhiet_dien"]
                or k in ("hh.gia_quang_sat", "hh.gia_than_coc") and ticker in hoat_dong()["dung_hrc"]
                or k == "ng.duoc_nuoc_etc" and not duoc):
            continue
        keys = sorted(key for key in data if key == k or key.startswith(k + "."))
        if k in keys and any(r.get("ma") for r in data[k]):
            keys = [k]
        for key in keys or [k]:
            rows = _chuan(key, data.get(key, []), panel, den) or local.get(k, {})
            out.append(_do(b, key, rows, sector, ticker, den, cung_mua=cung_mua))
    return out


def nhom(x):
    dp = x["du_phong"]
    if dp in ("Giá vốn", "Tồn kho", "Chi phí hoạt động", "Bồi thường"):
        return "bien_gop"
    if dp in ("Lãi vay", "Dự phòng", "Chi phí lãi"):
        return "chi_phi_von"
    if not dp or x["bien"] == "dn.roe_tang_truong_eps":
        return "dinh_gia"
    return "doanh_thu"


def chon(ds, role):
    """Một biến chỉ chiếm một chỗ dù có nhiều chuỗi. Ưu tiên biến riêng ngành và kỳ mới."""
    counts = {b["id"]: len(b["nganh_ap_dung"]) for b in danh_muc()["bien"]}
    def priority(x):
        key = x["bien"]
        if key.startswith("ng.") or (key.startswith("hh.") and counts[key] <= 2) or key == "vm.tin_dung":
            return 0
        if key.startswith("hh.") or key == "vm.thanh_khoan":
            return 1
        if role == "dinh_gia" and key == "dn.roe_tang_truong_eps":
            return 1
        if key in ("dn.co_tuc_tang_von", "dn.khoan_bat_thuong_ma", "dn.cong_suat_capex"):
            return 4
        if key == "dn.boi_so_lich_su":
            return 4
        if key.startswith("dn."):
            return 2
        return 3

    pool = [x for x in ds if "moc" in x and x["tuoi"] <= 6 and (role == "tong_hop" or x.get(role))]
    out = []
    while pool and len(out) < 3:
        used = {nhom(x) if role == "tong_hop" else x[role] for x in out}
        def rank(x):
            repeated = (nhom(x) if role == "tong_hop" else x[role]) in used
            return (priority(x) + 2 * repeated, x["tuoi"], counts[x["bien"]], x["id"] != x["bien"],
                    x["id"].endswith(".vn_nk_tq"), x["id"])
        best = min(pool, key=rank)
        out.append(best)
        pool = [x for x in pool if x["bien"] != best["bien"]]
    return out


def _vn(v, d=2):
    return f"{v:,.{d}f}".translate(str.maketrans(".,", ",."))


def _unit(u):
    return u if u == "%" else " " + u


def _doi(x):
    v, unit = x["thay_doi"], x["don_vi"]
    if v is None:
        return " (đảo chiều)" if x["truoc"] <= 0 < x["gia_tri"] or x["truoc"] > 0 > x["gia_tri"] else ""
    suffix = " điểm %" if unit == "%" else " °C" if unit == "°C" else "%"
    return " (" + ("+" if v > 0 else "") + _vn(v, 2 if unit == "%" else 1) + suffix + ")"


def cum(x, role):
    """Cụm gọn trong gói. Bản đầy đủ bên dưới dùng lại đúng ba số."""
    u = _unit(x["don_vi"])
    a = _vn(x["truoc"]) + ("%" if u == "%" else "")
    b = _vn(x["gia_tri"]) + u
    so = f"{x['ten_hien_thi']} {x['ky_goc']}–{x['ky']} {a} → {b}{_doi(x)}."
    if x["chieu"] == "di_ngang":
        return so + " Theo dõi " + (x[role] if x[role] == "ROE" else x[role].lower()) + "."
    muc = x[role]
    cost = muc in ("Dự phòng", "Chi phí lãi", "Chi phí vốn", "Chi phí hoạt động", "Giá vốn", "Lãi vay")
    mau = danh_muc()["mau_" + x["chieu"]]["chi_phi" if cost else "khac"]
    return mau.format(so=so, muc=muc if muc == "ROE" else muc.lower())


def muc_so_sanh(x):
    u = _unit(x["don_vi"])
    a = _vn(x["truoc"]) + ("%" if u == "%" else "")
    b = _vn(x["gia_tri"]) + u
    name = x["ten_hien_thi"]
    verb = "tăng" if x["chenh_lech"] > 0 else "giảm" if x["chenh_lech"] < 0 else "không đổi"
    if abs(x["chenh_lech"]) < 0.005 or x["thay_doi"] is None:
        levels = f"{name} ở mức {a} vào {x['ky_goc']} và {b} vào {x['ky']}{_doi(x)}."
    else:
        levels = f"{name} {verb} từ {a} ({x['ky_goc']}) {'lên' if verb == 'tăng' else 'xuống'} {b} ({x['ky']}){_doi(x)}."
    if len(levels.split()) > 25:
        levels = f"{name} ở mức {a}{'' if u == '%' else u} vào {x['ky_goc']}. Đến {x['ky']}, con số này là {b}{_doi(x)}."
    return levels


def rui_ro(x):
    k = "dưới" if x["chieu_xau"] == "duoi" else "trên"
    m = _vn(x["moc"]) + _unit(x["don_vi"])
    note = ""
    if x["id"] == "dn.doanh_thu_asp" and x.get("ky_goc_moc") and not x.get("moc_bo_sung"):
        note = f" Mốc này dựa trên doanh thu {x['ky_goc_moc']} để hạn chế ảnh hưởng mùa vụ."
    return muc_so_sanh(x) + f" Luận điểm yếu đi nếu {x['ky_sau']} ghi nhận mức {k} {m}." + note


def co_che(rule, sector, ticker, tang, key):
    mau = rule.get("co_che")
    if isinstance(mau, dict):
        mau = next((v for k, v in mau.items() if ticker in k.split() or sector in k.split()), mau.get("*"))
    if key in ("vm.xuat_khau.vn_nk_tq", "ng.nh_cir_noii.noii"):
        # Chuỗi con đo một chỉ tiêu khác biến mẹ.
        mau = danh_muc()["co_che"][key]
    if not mau:
        return ""
    cung, nguoc = ("tăng", "giảm") if tang else ("giảm", "tăng")
    return mau.format(cung=cung, nguoc=nguoc) + f" tại {ticker}"


def truyen_dan(x, rule, sector, ticker):
    """Giữ số quan sát trong phản chứng. Nêu rõ cơ chế là tác động có thể xảy ra."""
    tang = x["chenh_lech"] >= 0
    co = co_che(rule, sector, ticker, tang, x["id"])
    xau = co_che(rule, sector, ticker, x["chieu_xau"] == "tren", x["id"])
    if not co:
        return "", "", ""
    verb = "tăng" if tang else "giảm"
    ten = x["ten_hien_thi"]
    if not ten[:2].isupper():
        ten = ten[:1].lower() + ten[1:]
    start = f"Nếu {ten} {verb}"
    chain = f"{start} và {co[4:]}" if co.startswith("nếu ") else f"{start}, {co}"
    tail = " Nếu " + xau[4:] if xau.startswith("nếu ") else " Khi đó, " + xau
    bac_2 = rule.get("bac_2", {}).get(sector, "").format(ma=ticker)
    return chain + ".", tail + ".", bac_2


def gan_rui_ro(theses, ds, da_dung=None, *, sector=None, ticker=None, scope=None):
    """Giữ phản chứng đã có kỳ và mốc. Bài cũ dùng chỉ tiêu sát nhất với nội dung từng luận điểm."""
    from lib.lap_luan import _nhom
    ds = ds or []
    pool = [x for x in ds if "moc" in x and x["tuoi"] <= 6]
    first = chon(ds, "tong_hop")
    rules = {b["id"]: b for b in danh_muc()["bien"]}
    out = []
    for head, body, old, impact in theses:
        if old and len(re.findall(r"(?:Q[1-4]|\d{2})/20\d\d", old)) >= 2 and re.search(r"vượt|trên|dưới", old):
            original = old
            if ticker and re.search(r"\blãi suất thực trả\b", old, re.I):
                key = "dn.lai_suat_thuc"
                rule = {"co_che": danh_muc()["co_che"][key]}
                mechanism = co_che(rule, sector, ticker, True, key)
                old = re.split(r"(?<=[.!?])\s+Khi đó,", old, maxsplit=1)[0]
                if old.startswith("Trong "):
                    old = "Luận điểm yếu đi nếu " + old[0].lower() + old[1:]
                old += f" Khi đó, {mechanism}."
                if da_dung is not None:
                    da_dung[len(out)] = dict(id=key, cau=old, cau_goc=original, nguon="Phản chứng của bài Tổng hợp",
                                             truyen_dan=f"Nếu lãi suất thực trả tăng, {mechanism}.")
            elif ticker and (known := next((x for x in pool if x["ten_hien_thi"].casefold() in old.casefold()), None)):
                chain, tail, bac_2 = truyen_dan(known, rules[known["bien"]], sector, ticker)
                old += tail
                pool = [x for x in pool if x["bien"] != known["bien"]]
                if da_dung is not None:
                    da_dung[len(out)] = dict(known, cau=old, cau_goc=original, truyen_dan=chain, bac_2=bac_2)
            out.append((head, body, old, impact))
            continue
        match = _nhom(head) or _nhom(body)
        subject = head.casefold()
        def rank(x):
            k = x["bien"]
            specific = next((m.start() for key, rx in (
                ("ng.nh_no_xau", "nợ xấu|dự phòng"), ("ng.nh_nim", "nim|biên lãi|thu nhập lãi"),
                ("vm.tin_dung", "tín dụng|dư nợ"), ("dn.no_vay_chi_phi_lai", "lãi vay|nợ vay|chi phí tài chính|bảo lãnh"),
                ("dn.ton_kho_von_luu_dong", "tồn kho|dòng tiền"), ("dn.boi_so_lich_su", "p/e|bội số"),
                ("dn.roe_tang_truong_eps", "roe"), ("ng.bds_mo_ban_gia_ban", "bàn giao|mở bán"),
                ("ng.ck_margin", "ký quỹ|cho vay"), ("vm.thanh_khoan", "môi giới|thanh khoản"),
                ("vm.lai_suat_huy_dong", "chi phí vốn|huy động"))
                if k == key and (m := re.search(rx, subject))), math.inf)
            # Nếu không bắt được chủ đề, ưu tiên chỉ tiêu trực tiếp của doanh nghiệp.
            general = k not in ("dn.doanh_thu_asp", "dn.bien_gop", "dn.roe_tang_truong_eps")
            return (specific, nhom(x) not in match, general and nhom(x) not in match, x not in first, x["tuoi"], k)
        x = min(pool, key=rank, default=None)
        if x:
            pool = [y for y in pool if y["bien"] != x["bien"]]
            old = rui_ro(x)
            chain, tail, bac_2 = truyen_dan(x, rules[x["bien"]], sector, ticker) if ticker else ("", "", "")
            if (scope and x["bien"].startswith("dn.") and x["ky"].startswith("Q")
                    and x["ky_goc"][-4:] + x["ky_goc"][:2] < scope[-4:] + scope[:2] <= x["ky"][-4:] + x["ky"][:2]):
                old = old.replace(" Luận điểm", " Phạm vi hợp nhất có thể khác giữa hai kỳ. Luận điểm")
            old += tail
            if da_dung is not None:
                da_dung[len(out)] = dict(x, cau=old, truyen_dan=chain, bac_2=bac_2)
        out.append((head, body, old, impact))
    return out


def sai_ten(text, ds):
    """Đối chiếu tên với số và đơn vị cùng câu, không cấm tên chỉ tiêu ở câu có nguồn khác."""
    errors = []
    rules = {b["id"]: b for b in danh_muc()["bien"]}
    cau = re.split(r"(?<=[.!?])\s+|\n", text.casefold().replace("us$/tấn", "usd/tấn"))
    for x in ds:
        if x.get("loai") != "co_so_proxy" or not x.get("ten_hien_thi"):
            continue
        b = rules[x["bien"]]
        for s in cau:
            if x["don_vi"].casefold() not in s and x["ky"].casefold() not in s:
                continue
            values = [x[key] for key in ("gia_tri", "truoc", "moc") if key in x]
            def co_so(v, so_le):
                return re.search(r"(?<![\d.,])" + re.escape(_vn(v, so_le)) + r"(?![\d,])", s)
            wrong = any(w.casefold() in s for w in b.get("tranh", ()))
            pair = ("truoc" in x and x["ky"].casefold() in s and x["ten_hien_thi"].casefold() not in s
                    and all(co_so(x[k], 2) for k in ("gia_tri", "truoc")))
            if pair or wrong and any(co_so(v, d) for v in values for d in range(3)):
                errors.append("Dùng đúng tên “" + x["ten_hien_thi"] + "”.")
    return list(dict.fromkeys(errors))


def vao_goi(data, ds, role):
    """Rút câu trùng và trường rỗng trên bản trả lời. Giữ nguyên bài, trạng thái L1, bảng đo và cờ."""
    chosen = chon(ds, role)
    if not chosen:
        return data
    terms = []
    for x in chosen:
        mark = "<" if x["chieu_xau"] == "duoi" else ">"
        terms.append(f"{cum(x, role)} Mốc {mark}{_vn(x['moc'])}.")
    out = dict(data, dong_luc=terms)
    if doc := data.get("document"):
        summary = doc.get("summary") or {}
        out["document"] = {k: v for k, v in doc.items() if v is not None and k != "summary"}
        if role == "du_phong":
            out["document"] = {k: v for k, v in doc.items() if k in ("doc_id", "defects") and v is not None}
        else:
            out["document"]["summary"] = summary
            # Định giá không dự phóng đã có đủ phương pháp và cơ sở tính trong cờ của công cụ.
            if data.get("engine") == "khong_du_phong" and (value := data.get("value")) and value.get("flags"):
                methods = [{k: v for k, v in m.items() if k != "reason"} for m in value["methods"]]
                out["value"] = dict(value, methods=methods)
                out["document"].pop("portal", None)
                out["value"] = {k: v for k, v in out["value"].items() if v is not None}
    if f := data.get("forecast"):
        skip = {"text", "disclaimer"}
        if role == "du_phong":
            skip.update(("ticker", "family"))
            skip.update(k for k in ("model_ok", "usable", "publishable") if f.get(k) is True)
        out["forecast"] = {k: v for k, v in f.items() if k not in skip and (k == "flags" or v != [])}
    elif data.get("status") == "ngoai_pham_vi" and "FAMILY_UNSUPPORTED" in data.get("why", ""):
        out.pop("why")  # Ngành ngoài mô hình đã ghi ở engine và status.
    if menu := data.get("thuc_don_nganh"):
        # Hai trường này đã có ở cấp ngoài. Giữ nguyên ma trận, các ghi chú và điều kiện chọn.
        out["thuc_don_nganh"] = {k: v for k, v in menu.items()
                                 if k not in ("tinh_huong", "thu_tu_xet") or data.get(k) != v}
    return out


def du_kien(ds):
    """Cùng nguồn cho mức trước, mức sau, thay đổi và mốc. Số của cả bốn đều trích được."""
    for x in ds:
        for field, suffix in (("gia_tri", ""), ("truoc", ".goc"), ("thay_doi", ".doi"), ("moc", ".moc"), ("goc_moc", ".cung_mua")):
            if x.get(field) is None:
                continue
            unit = x["don_vi"]
            if field == "thay_doi":
                unit = "điểm %" if unit == "%" else "°C" if unit == "°C" else "%"
            label = {"thay_doi": "Thay đổi", "moc": "Ngưỡng theo dõi", "goc_moc": "Mức cùng mùa"}.get(field, "")
            yield {"id": "bc.dl." + x["id"] + suffix, "value": x[field], "label": (label + " " + x["ten_hien_thi"]).strip(),
                   "so_ma": x.get("so_ma"),
                   "period": x[{"moc": "ky_sau", "truoc": "ky_goc", "goc_moc": "ky_goc_moc"}.get(field, "ky")], "cap": "doanh_nghiep" if x["id"].startswith("dn.") else "nganh",
                   "ben_ngoai": False, "unit": "the", "don_vi_chu": unit}


def chi_muc(ds, chi, ngoai):
    for x in ds:
        key = "bc.dl." + x["id"]
        if key in chi:
            ngoai.append(key)
            chi[key].update(bien_goc=x["bien"], ap_cho=[nhom(x)], chieu_xau=x["chieu_xau"],
                            moc_nguong=[dict(ten=x.get("moc_bo_sung", x["can_cu"]), so=round(x["moc"], 2),
                                             chieu=x["chieu_xau"], decimals=2, so_le_it_nhat=1, so_diem=x["so_ky"])])


def dong_goi(x):
    k = "dưới" if x["chieu_xau"] == "duoi" else "trên"
    base = x.get("moc_bo_sung", x["can_cu"])
    if "ky_goc_moc" in x:
        base += f". Mức cùng mùa {x['ky_goc_moc']} là {_vn(x['goc_moc'])}{_unit(x['don_vi'])}"
    return (f"bc.dl.{x['id']} | {cum(x, 'du_phong' if x['du_phong'] else 'dinh_gia')} "
            f"Luận điểm yếu đi nếu {x['ky_sau']} ở {k} {_vn(x['moc'])}{_unit(x['don_vi'])}. {base}.")
