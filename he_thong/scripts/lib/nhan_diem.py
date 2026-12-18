"""Xếp nhãn theo tổng lợi suất. Các phép đo mức rẻ trước v2 chỉ để đối chiếu dữ liệu lưu."""
import calendar
import datetime as dt
import hashlib
import json
import math
import os
import threading
import time

from lib.label import PHAT_LAI_G87
from lib import config, label
from lib.roles import FLOW

CFG = FLOW["z2"].get("nhan_theo_diem") or {}
CO = CFG.get("co") or "NHAN_NGUOC_PHIA_GIA"
T = "`data-prod-cura.FIIN."


def bat():
    """F2 v2 không cần đo mức rẻ để xếp khuyến nghị."""
    if PHAT_LAI_G87:
        return bool(CFG.get("bat"))
    from lib.dinh_gia_v2 import rules
    return rules()["diem_muc_re"]


def beta():
    if PHAT_LAI_G87 or bat():
        return float(CFG.get("beta", 0.2))
    else:
        return 0.0


def mo_ta():
    if PHAT_LAI_G87:
        return (f"điểm khuyến nghị = tổng lợi suất kỳ vọng + {vn(beta(), 1)} × mức rẻ tương đối so với rổ 100 mã (P/B so với P/B hợp lý theo "
                "ROE)")
    else:
        return "Xếp khuyến nghị theo tổng lợi suất, gồm tiềm năng tăng giá và tỷ suất cổ tức tiền mặt 12 tháng tới."


def ro():
    """Danh sách mã của rổ (references/<ro>), đã sắp."""
    with open(os.path.join(config.REFERENCES, CFG.get("ro") or "ro-acbs100.json"), encoding="utf-8") as f:
        return sorted({str(m).strip().upper() for m in json.load(f)["ma"]})


def sql(tickers, day):
    """Một truy vấn cho cả rổ tới ngày dữ liệu, gộp trong SQL để MỖI MÃ MỘT DÒNG (khoảng 101 dòng; bản đầu của lô 38 trả mọi quý, khoảng
    2.300–2.500 dòng, gần trần 3.000 dòng của execute_sql_readonly). Dòng (k = 'ma'): t, y, q (quý mới nhất có vốn chủ, đã kết thúc và
    công bố tới ngày dữ liệu), von_chu_me (BSA78 − BSA210 của quý đó), ln_me_4q (tổng ISA22 của đúng 4 quý liền tới quý đó; thiếu quý hay
    thiếu số thì null), so_quy_ln (số quý có LNST mẹ trong 4 quý), von_hoa, so_cp (RTD11, RTD3 phiên gần nhất trong gia_toi_da_ngay ngày),
    ngay_gia, ngay_cong_bo. Bản cập nhật của mỗi kỳ chọn như qm._sql: bản mới nhất cập nhật tới ngày dữ liệu, không có thì bản sớm nhất."""
    names = ", ".join(f"'{t}'" for t in tickers)
    y0 = int(day[:4]) - 2
    order = f"IF(DATE(UPDATE_DATE) <= '{day}', UPDATE_DATE, NULL) DESC NULLS LAST, UPDATE_DATE ASC"

    def stmt(table, cols):
        return (f"SELECT TICKER t, CAST(YEAR_REPORT AS INT64) y, CAST(LENGTH_REPORT AS INT64) q, {cols}, "
                f"FORMAT_DATE('%F', DATE(PUBLIC_DATE)) d FROM {T}{table}` WHERE TICKER IN (SELECT t FROM ro) AND STATUS = 1 "
                f"AND LENGTH_REPORT BETWEEN 1 AND 4 AND YEAR_REPORT >= {y0} AND (PUBLIC_DATE IS NULL OR DATE(PUBLIC_DATE) <= '{day}') "
                f"QUALIFY ROW_NUMBER() OVER (PARTITION BY TICKER, YEAR_REPORT, LENGTH_REPORT ORDER BY {order}) = 1")
    return (f"WITH ro AS (SELECT t FROM UNNEST([{names}]) t), "
            f"bs AS ({stmt('BALANCE_SHEET', 'CAST(BSA78 AS FLOAT64) eq, CAST(BSA210 AS FLOAT64) mi')}), "
            f"inc AS ({stmt('INCOME_STATEMENT', 'CAST(ISA22 AS FLOAT64) np')}), "
            f"cuoi AS (SELECT * FROM bs WHERE eq IS NOT NULL AND LAST_DAY(DATE(y, 3 * q, 1)) <= DATE '{day}' "
            "QUALIFY ROW_NUMBER() OVER (PARTITION BY t ORDER BY y DESC, q DESC) = 1), "
            "ln4 AS (SELECT c.t, COUNT(i.np) n, SUM(i.np) np FROM cuoi c JOIN inc i ON i.t = c.t "
            "AND i.y * 4 + i.q BETWEEN c.y * 4 + c.q - 3 AND c.y * 4 + c.q GROUP BY c.t), "
            f"px AS (SELECT TICKER t, CAST(RTD11 AS FLOAT64) mcap, CAST(RTD3 AS FLOAT64) sh, CAST(RTD25 AS FLOAT64) pb, "
            "FORMAT_DATE('%F', DATE(TRADING_DATE)) d "
            f"FROM {T}RATIO_TTM_DAILY` WHERE TICKER IN (SELECT t FROM ro) AND DATE(TRADING_DATE) "
            f"BETWEEN DATE_SUB(DATE '{day}', INTERVAL {int(CFG.get('gia_toi_da_ngay', 14))} DAY) AND '{day}' "
            "QUALIFY ROW_NUMBER() OVER (PARTITION BY TICKER ORDER BY TRADING_DATE DESC, UPDATE_DATE DESC) = 1) "
            "SELECT 'ma' k, COALESCE(c.t, p.t) t, c.y, c.q, c.eq - IFNULL(c.mi, 0) von_chu_me, IF(l.n = 4, l.np, NULL) ln_me_4q, "
            "IFNULL(l.n, 0) so_quy_ln, p.mcap von_hoa, p.sh so_cp, p.pb pb_fiin, p.d ngay_gia, c.d ngay_cong_bo "
            "FROM cuoi c FULL OUTER JOIN px p ON p.t = c.t LEFT JOIN ln4 l ON l.t = COALESCE(c.t, p.t)")


def _quarter_end(y, q):
    m = 3 * q
    return dt.date(y, m, calendar.monthrange(y, m)[1])


def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _so_lieu(e, pb_fiin=True):
    """Điền pb, roe, bvps, gia của một mã từ vốn chủ mẹ, LNST mẹ 4 quý, vốn hoá, số cổ phiếu, P/B của FIIN (chung cho hai dạng dòng).
    pb_fiin: P/B hôm nay là RTD25 (dạng mỗi mã một dòng); dạng cũ (cache trước RTD25) tính vốn hoá ÷ vốn chủ mẹ."""
    if e["von_hoa"] and e["so_cp"]:
        e["gia"] = e["von_hoa"] / e["so_cp"]
    if pb_fiin:
        if e["pb_fiin"] is not None and e["pb_fiin"] > 0:
            e["pb"] = e["pb_fiin"]
        elif e["von_hoa"]:
            e["thieu"].append("không có P/B của FIIN (RTD25) ngày dữ liệu")
    if e["von_chu_me"] is not None and e["von_chu_me"] > 0:
        if e["von_hoa"] and not pb_fiin:
            e["pb"] = e["von_hoa"] / e["von_chu_me"]
        if e["so_cp"]:
            e["bvps"] = e["von_chu_me"] / e["so_cp"]
        if e["ln_me_4q"] is not None:
            e["roe"] = e["ln_me_4q"] / e["von_chu_me"]
    elif e["von_chu_me"] is not None:
        e["thieu"].append("vốn chủ sở hữu của cổ đông công ty mẹ không dương")
    return e


def _moi(t):
    return {"ky": None, "von_chu_me": None, "ln_me_4q": None, "von_hoa": None, "so_cp": None, "ngay_gia": None, "pb": None,
            "pb_fiin": None, "roe": None, "bvps": None, "gia": None, "thieu": []}


def so_lieu_ma(rows, day):
    """{mã: {ky, von_chu_me, ln_me_4q, von_hoa, so_cp, ngay_gia, pb, roe, bvps, gia, thieu}} từ các dòng của truy vấn rổ. Đọc cả hai dạng:
    mỗi mã một dòng (k = 'ma', câu `sql` hiện tại) và dạng cũ mỗi quý một dòng (k = bs, is, px; bản đầu của lô 38, cache cũ)."""
    as_of = dt.date.fromisoformat(day)
    out = {}
    for r in rows:
        if r.get("k") != "ma":
            continue
        t = str(r.get("t") or "").upper()
        e = _moi(t)
        try:
            y, q = int(float(r.get("y"))), int(float(r.get("q")))
        except (TypeError, ValueError):
            y = q = None
        if y and q in (1, 2, 3, 4) and _quarter_end(y, q) <= as_of and _f(r.get("von_chu_me")) is not None \
                and not (r.get("ngay_cong_bo") and str(r["ngay_cong_bo"])[:10] > day):
            e["ky"], e["von_chu_me"] = f"{y}Q{q}", _f(r["von_chu_me"])
            e["ln_me_4q"] = _f(r.get("ln_me_4q"))
            if e["ln_me_4q"] is None:
                e["thieu"].append("thiếu LNST mẹ của một trong bốn quý tới " + e["ky"])
        else:
            e["thieu"].append("không có quý BCTC nào có vốn chủ sở hữu đã công bố tới ngày dữ liệu")
        if _f(r.get("von_hoa")) and _f(r.get("so_cp")):
            e.update(von_hoa=_f(r["von_hoa"]), so_cp=_f(r["so_cp"]), ngay_gia=r.get("ngay_gia"), pb_fiin=_f(r.get("pb_fiin")))
        else:
            e["thieu"].append("không có vốn hoá, số cổ phiếu trong 14 ngày tới ngày dữ liệu")
        out[t] = _so_lieu(e)
    if out:
        return out
    bs, inc, px = {}, {}, {}
    for r in rows:
        k, t = r.get("k"), str(r.get("t") or "").upper()
        if k == "px":
            px[t] = r
            continue
        try:  # FIIN qua MCP có thể trả số dạng chuỗi ("2026", "2026.0")
            y, q = int(float(r.get("y"))), int(float(r.get("q")))
        except (TypeError, ValueError):
            continue
        if q not in (1, 2, 3, 4) or _quarter_end(y, q) > as_of or (r.get("d") and str(r["d"])[:10] > day):
            continue
        (bs if k == "bs" else inc).setdefault(t, {})[(y, q)] = r
    for t in sorted(set(bs) | set(inc) | set(px)):
        e = _moi(t)
        quarters = sorted(k for k, r in (bs.get(t) or {}).items() if _f(r.get("v1")) is not None)
        if quarters:
            y, q = quarters[-1]
            r = bs[t][(y, q)]
            e["ky"] = f"{y}Q{q}"
            e["von_chu_me"] = _f(r["v1"]) - (_f(r.get("v2")) or 0.0)
            want = [((y * 4 + q - 1 - i) // 4, (y * 4 + q - 1 - i) % 4 + 1) for i in range(4)]
            vals = [_f(((inc.get(t) or {}).get(k) or {}).get("v1")) for k in want]
            if all(v is not None for v in vals):
                e["ln_me_4q"] = sum(vals)
            else:
                e["thieu"].append("thiếu LNST mẹ của một trong bốn quý tới " + e["ky"])
        else:
            e["thieu"].append("không có quý BCTC nào có vốn chủ sở hữu đã công bố tới ngày dữ liệu")
        p = px.get(t)
        if p and _f(p.get("v1")) and _f(p.get("v2")):
            e.update(von_hoa=_f(p["v1"]), so_cp=_f(p["v2"]), ngay_gia=p.get("d"))
        else:
            e["thieu"].append("không có vốn hoá, số cổ phiếu trong 14 ngày tới ngày dữ liệu")
        out[t] = _so_lieu(e, pb_fiin=False)
    return out


def ols(xs, ys):
    """OLS một biến: {a, b, r2, n, x_min, x_max} (cùng phép của backtest thu_neo_boi_so_cheo.ols)."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    syy = sum((y - my) ** 2 for y in ys)
    b = sxy / sxx if sxx else 0.0
    return {"a": my - b * mx, "b": b, "r2": (sxy * sxy / (sxx * syy)) if sxx and syy else 0.0, "n": n, "x_min": min(xs), "x_max": max(xs)}


def hoi_quy(ma, ro_ma):
    """Hồi quy ln(P/B) theo ROE trên các mã của rổ có điểm hợp lệ; None khi dưới `diem_toi_thieu` điểm."""
    lo, hi = CFG.get("roe_khoang") or [0.0, 0.6]
    plo, phi = CFG.get("pb_khoang") or [0.3, 10.0]
    pts = [(e["roe"], math.log(e["pb"])) for t, e in ma.items() if t in ro_ma and e["roe"] is not None and e["pb"] is not None
           and lo < e["roe"] <= hi and plo <= e["pb"] <= phi]
    if len(pts) < int(CFG.get("diem_toi_thieu", 10)):
        return None, len(pts)
    return ols([p[0] for p in pts], [p[1] for p in pts]), len(pts)


def kc_cua(e, hq):
    """(kc, ROE kẹp, P/B hợp lý) của một mã theo hồi quy; None khi thiếu ROE hoặc P/B."""
    if not e or e.get("roe") is None or not e.get("pb") or e["pb"] <= 0 or hq is None:
        return None
    roe = min(max(e["roe"], hq["x_min"]), hq["x_max"])
    fit = hq["a"] + hq["b"] * roe
    return fit - math.log(e["pb"]), roe, math.exp(fit)


def tinh(ticker, rows, day, ro_ma):
    """Số đo của mã từ các dòng của truy vấn rổ: {kc (0 khi thiếu), co_so (kc tính được), pb_hom_nay, pb_hop_ly, roe_ttm, roe_kep, bvps,
    ky, hoi_quy, n_ro (mã của rổ có kc), ty_le_re_hon (tỷ lệ mã khác của rổ có kc thấp hơn), ghi_chu}."""
    ma = so_lieu_ma(rows, day)
    hq, n_diem = hoi_quy(ma, set(ro_ma))
    notes = []
    tran = int(CFG.get("tran_dong", 3000))
    if len(rows) >= tran:  # execute_sql_readonly trả tối đa 3.000 dòng một trang: chạm trần là có thể thiếu dòng, không dùng hồi quy
        hq = None
        notes.append(f"truy vấn rổ trả {len(rows)} dòng, chạm trần {tran} dòng (có thể thiếu dòng): không dùng hồi quy")
    du = sum(1 for t in set(ro_ma) if (ma.get(t) or {}).get("pb") is not None and (ma.get(t) or {}).get("roe") is not None)
    can = float(CFG.get("ty_le_ma_co_so_toi_thieu", 0.8))
    if ro_ma and du < can * len(set(ro_ma)):  # rổ thiếu số (truy vấn chưa xong, FIIN thiếu kỳ): hồi quy lệch, không dùng
        hq = None
        notes.append(f"rổ chỉ có {du}/{len(set(ro_ma))} mã đủ P/B và ROE, dưới {can * 100:.0f}%: không dùng hồi quy")
    e = ma.get(ticker)
    got = kc_cua(e, hq)
    others = [kc_cua(x, hq) for t, x in ma.items() if t in ro_ma and t != ticker]
    others = [o[0] for o in others if o]
    notes = list((e or {}).get("thieu") or []) + notes
    if hq is None and n_diem < int(CFG.get("diem_toi_thieu", 10)):
        notes.append(f"hồi quy của rổ chỉ có {n_diem} điểm hợp lệ, cần từ {int(CFG.get('diem_toi_thieu', 10))}")
    if e is None:
        notes.append(f"truy vấn rổ không có số của {ticker}")
    bai = None if got else ("chưa lấy được số của rổ nên mức rẻ tương đối bằng 0" if hq is None
                            else "thiếu số của mã nên mức rẻ tương đối bằng 0")
    out = {"kc": got[0] if got else 0.0, "co_so": bool(got), "pb_hom_nay": (e or {}).get("pb"), "pb_hop_ly": got[2] if got else None,
           "roe_ttm": (e or {}).get("roe"), "roe_kep": got[1] if got else None, "bvps": (e or {}).get("bvps"), "ky": (e or {}).get("ky"),
           "gia": (e or {}).get("gia"), "ngay_gia": (e or {}).get("ngay_gia"),
           "hoi_quy": hq and {k: round(v, 6) if isinstance(v, float) else v for k, v in hq.items()},
           "n_ro": len(others) + (1 if got and ticker in ro_ma else 0), "so_dong": len(rows), "so_ma_du_so": du,
           "ty_le_re_hon": (sum(1 for o in others if o < got[0]) / len(others)) if got and others else None,
           "ghi_chu": None if got else "thiếu số nên độ rẻ tương đối bằng 0: " + "; ".join(notes or ["không rõ"]), "ghi_chu_bai": bai}
    return out


def _cache(snap):
    return os.path.join(config.ROOT, "runs", snap["snapshot_id"], "z2", "ro", "ro.json")


def co_tran(fn, giay):
    """Kết quả của fn() chạy ở luồng nền (daemon), chờ tối đa `giay` giây; quá hạn thì TimeoutError (luồng nền tự dừng ở trần mạng của
    fiin, không giữ tiến trình lại khi thoát). Hạn tổng của truy vấn rổ: lượt chạy không chờ quá mức này dù FIIN treo."""
    out = {}

    def run():
        try:
            out["v"] = fn()
        except BaseException as error:  # noqa: BLE001 - chuyển lỗi về luồng chính
            out["e"] = error
    th = threading.Thread(target=run, daemon=True, name="ro-nhan-theo-diem")
    th.start()
    th.join(giay)
    if th.is_alive():
        raise TimeoutError(f"truy vấn rổ quá {giay:g} giây (hạn tổng tran_giay_tong)")
    if "e" in out:
        raise out["e"]
    return out["v"]


def luu_duoc(rows, tickers, day):
    """(được lưu cache, lý do không lưu): không lưu khi không có dòng, chạm trần dòng, hay dưới `ty_le_ma_co_gia_luu` mã có giá."""
    tran = int(CFG.get("tran_dong", 3000))
    if not rows:
        return False, "truy vấn rổ không có dòng nào"
    if len(rows) >= tran:
        return False, f"truy vấn rổ trả {len(rows)} dòng, chạm trần {tran} dòng"
    ma = so_lieu_ma(rows, day)
    co_gia = sum(1 for t in set(tickers) if (ma.get(t) or {}).get("von_hoa"))  # mã có dòng giá (px: vốn hoá, số cổ phiếu)
    can = float(CFG.get("ty_le_ma_co_gia_luu", 0.9))
    if co_gia < can * len(set(tickers)):
        return False, f"chỉ {co_gia}/{len(set(tickers))} mã có giá (vốn hoá, số cổ phiếu), dưới {can * 100:.0f}%"
    return True, None


def lay_ro(snap, tickers, query=None):
    """Các dòng của truy vấn rổ cho ngày dữ liệu: tệp runs/<sid>/z2/ro/ro.json khi đã có (cùng ngày, cùng câu truy vấn, đọc được), không
    thì một truy vấn FIIN (query: hàm như fiin.query) rồi lưu tệp khi số đủ (luu_duoc). RT_FIIN_OFF (kiểm thử ở máy) thì không truy vấn.
    Trả (tài liệu, ms)."""
    day = snap["data_as_of"]
    q = sql(tickers, day)
    qsha = hashlib.sha256(q.encode()).hexdigest()[:16]
    path = _cache(snap)
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):  # tệp hỏng (ghi dở, sửa tay): truy vấn lại
            doc = {}
        if isinstance(doc, dict) and doc.get("data_as_of") == day and doc.get("query_sha256") == qsha and isinstance(doc.get("rows"), list):
            return doc, 0
    if os.environ.get("RT_FIIN_OFF"):
        raise RuntimeError("không truy vấn FIIN ở máy (RT_FIIN_OFF), job chưa có runs/<sid>/z2/ro/ro.json")
    if query is None:  # truy vấn không bắt buộc: `so_lan_thu` lần, mỗi thao tác mạng tối đa `tran_giay_moi_lan` giây, GBQ tự dừng job
        from lib import fiin

        def query(text):
            return fiin.query(text, attempts=int(CFG.get("so_lan_thu", 1)), timeout=float(CFG.get("tran_giay_moi_lan", 20)),
                              timeout_ms=int(CFG.get("cho_dong_bo_ms", 15000)), job_timeout_ms=int(CFG.get("tran_job_ms", 20000)),
                              all_rows=True)
    started = time.time()
    rows = co_tran(lambda: query(q), float(CFG.get("tran_giay_tong", 45)))
    ms = int((time.time() - started) * 1000)
    doc = {"data_as_of": day, "query_sha256": qsha, "rows_sha256": hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()[:16],
           "rows": rows, "ms": ms, "nguon": "FIIN BALANCE_SHEET (BSA78, BSA210), INCOME_STATEMENT (ISA22), RATIO_TTM_DAILY (RTD11, RTD3, RTD25)"}
    ok, why = luu_duoc(rows, tickers, day)
    if ok:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)
        os.replace(path + ".tmp", path)
    else:
        doc["khong_luu"] = why
    return doc, ms


def do_luong(snap, query=None):
    """Số đo độ rẻ tương đối của mã ở op start (mọi nhánh Z2): dict ghi vào trạng thái Z2 (`nhan_theo_diem`); không bao giờ báo lỗi
    (rổ không truy vấn được thì kc = 0 kèm ghi chú). None khi khoá tắt."""
    if not bat():
        return None
    base = {"beta": beta(), "mo_ta": mo_ta(), "ngay": snap["data_as_of"], "ro": CFG.get("ro") or "ro-acbs100.json",
            "trang_thai": CFG.get("trang_thai") or "PROVISIONAL"}
    try:
        tickers = ro()
        doc, ms = lay_ro(snap, sorted(set(tickers) | {snap["ticker"].upper()}), query)
        out = tinh(snap["ticker"].upper(), doc["rows"], snap["data_as_of"], tickers)
        return {**base, **out, "ms_truy_van": ms, "tep": None if doc.get("khong_luu") else os.path.relpath(_cache(snap), config.ROOT),
                "rows_sha256": doc.get("rows_sha256"), **({"khong_luu_cache": doc["khong_luu"]} if doc.get("khong_luu") else {})}
    except Exception as error:  # noqa: BLE001 - rổ không có thì nhãn vẫn chạy với kc = 0; chi tiết lỗi chỉ ở trạng thái Z2
        return {**base, "kc": 0.0, "co_so": False, "pb_hom_nay": None, "pb_hop_ly": None, "roe_ttm": None, "roe_kep": None,
                "hoi_quy": None, "n_ro": 0, "ty_le_re_hon": None, "loi": f"{type(error).__name__}: {str(error)[:300]}",
                "ghi_chu": f"thiếu số nên độ rẻ tương đối bằng 0: không lấy được số của rổ ({type(error).__name__}: {str(error)[:200]})",
                "ghi_chu_bai": "chưa lấy được số của rổ nên mức rẻ tương đối bằng 0"}


def ket_qua(ticker, t, info, tp=None, price=None, bac=None):
    """Giữ giao diện của các lượt cũ. A4 xét điều kiện không đánh giá sau khi tính tổng lợi suất."""
    if PHAT_LAI_G87 or bat():
        watch = label.theo_doi(ticker)
        if watch:
            return {"nhan": watch["nhan"], "diem": None, "kc": None, "theo_diem": False, "chieu": None, "co": []}
        b = bac if isinstance(bac, dict) and bac.get("bac") in ("B", "C") and not bac.get("trong_ro") else None
        if b and b["bac"] == "C":
            return {"nhan": label.CHUA_XEP_HANG, "diem": None, "kc": None, "theo_diem": False, "chieu": None, "co": [], "bac": "C",
                    "ly_do": b.get("ly_do_ngan"), "do_tin": None}
        if t is None:
            return {"nhan": None, "diem": None, "kc": None, "theo_diem": False, "chieu": None, "co": []}
        if b:
            # Lô 43d: điểm theo cách của chính bậc (phu_thi_truong.diem_tu_bac: mức rẻ tổng hợp khi cach_diem = "hang_4", không thì L43-sửa).
            # Không tính lại từ tổng lợi suất, nếu không F2 sẽ ra nhãn L43-sửa.
            from lib import phu_thi_truong
            kq = phu_thi_truong.diem_tu_bac(b, t, tp, price)
            d = kq["diem"]
            up, down = float(CFG.get("nguong_tang", 0.10)), float(CFG.get("nguong_giam", -0.10))
            return {"nhan": label.label(d), "diem": d, "kc": None, "theo_diem": True, "chieu": "tang" if d >= up else "giam" if d <= down else "ngang",
                    "co": [], "bac": "B", "kc_ls": b.get("kc_ls"), "vi_tri_pe": b.get("vi_tri_pe"), "chan": kq["chan"], "do_tin": b.get("do_tin"),
                    "nhanh": b.get("nhanh"), "cach_diem": b.get("cach_diem") or "tong_loi_suat", "hang_tb": b.get("hang_tb")}
        if not bat() or not info:
            return {"nhan": label.label(t), "diem": None, "kc": None, "theo_diem": False, "chieu": None, "co": []}
        kc = info.get("kc") or 0.0
        d = t + beta() * kc
        up, down = float(CFG.get("nguong_tang", 0.10)), float(CFG.get("nguong_giam", -0.10))
        chieu = "tang" if d >= up else "giam" if d <= down else "ngang"
        co = []
        if tp is not None and price and ((chieu == "tang" and tp <= price) or (chieu == "giam" and tp >= price)):  # như backtest nguoc_phia
            co.append({"code": CO, "text": f"điểm khuyến nghị báo {'tăng' if chieu == 'tang' else 'giảm'} nhưng giá mục tiêu "
                                           f"{'không cao' if chieu == 'tang' else 'không thấp'} hơn giá ngày dữ liệu"})
        return {"nhan": label.label(d), "diem": d, "kc": kc, "theo_diem": True, "chieu": chieu, "co": co}
    else:
        return {"nhan": label.label_for(ticker, t), "diem": None, "kc": None, "theo_diem": False,
                "chieu": None, "co": []}


def lech_hop_ly(kc):
    """P/B hiện tại so với P/B hợp lý: exp(−kc) − 1 (dương = cao hơn, đắt hơn rổ theo ROE)."""
    return math.exp(-kc) - 1


def so_voi_hop_ly(kc):
    """Câu "P/B hiện tại cao hơn (thấp hơn) P/B hợp lý x%" cho bài Z2, F2 (lô 38: không in kc như phần trăm)."""
    x = lech_hop_ly(kc)
    if abs(x) < 0.0005:
        return "P/B hiện tại bằng P/B hợp lý"
    return f"P/B hiện tại {'cao' if x > 0 else 'thấp'} hơn P/B hợp lý {vn(abs(x) * 100)}%"


def vn(x, places=1):
    """Số kiểu Việt Nam cho câu chữ."""
    s = f"{abs(float(x)):,.{places}f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return ("-" if round(float(x), places) < 0 else "") + s


def _pct(x):
    """Phần trăm trong phép cộng của nhãn ngoài rổ, có ngoặc khi âm."""
    s = f"{vn(abs(x) * 100)}%"
    return f"(−{s})" if round(x * 100, 1) < 0 else s


def phep_cong(t, kc, diem):
    """Phép cộng điểm với phần đóng góp của mức rẻ tương đối, tính bằng điểm phần trăm."""
    contribution = beta() * kc * 100
    sign = "−" if round(contribution, 1) < 0 else "+"
    return f"{_pct_chu(t)} {sign} {vn(abs(contribution))} điểm phần trăm = {_pct_chu(diem)}"


def chi_tiet(info, kq, t):
    """Phần đóng góp vào điểm và chênh lệch P/B của mã so với P/B hợp lý."""
    if not kq or not kq.get("theo_diem"):
        return None
    bits = [f"tổng lợi suất kỳ vọng (gồm cổ tức) {_pct_chu(t)}"]
    if info.get("pb_hom_nay") is not None and info.get("pb_hop_ly") is not None:
        x = lech_hop_ly(kq["kc"])
        tuc = ("P/B hiện tại bằng P/B hợp lý" if abs(x) < 0.0005 else f"P/B hiện tại {'cao' if x > 0 else 'thấp'} hơn {vn(abs(x) * 100)}%")
        bits.append(f"{tuc} (P/B hiện tại {vn(info['pb_hom_nay'], 2)} lần, P/B hợp lý {vn(info['pb_hop_ly'], 2)} lần)")
    else:
        bits.append(info.get("ghi_chu_bai") or "chưa lấy được số của rổ nên mức rẻ tương đối bằng 0")
    bits.append(f"điểm = {phep_cong(t, kq['kc'], kq['diem'])}")
    if info.get("ty_le_re_hon") is not None:
        bits.append(f"rẻ hơn {vn(info['ty_le_re_hon'] * 100, 0)}% số mã trong rổ")
    return ". ".join(_dau(b.rstrip(".")) for b in bits) + "."


# Lô 41 (02/12/2026 tối): ROE của điểm khuyến nghị là LNST công ty mẹ 4 quý ÷ vốn chủ của cổ đông công ty mẹ CUỐI KỲ (quý mới nhất), khác ROE
# 4 quý của Bảng 9 và bài KQKD (peers.csv roe_ttm_pct: ÷ vốn chủ bình quân đầu và cuối kỳ). Hai số khác nhau là đúng định nghĩa (HPG 27/11:
# 18,4% và 20,0%; VCB: 16,4% và 17,5%); không đổi cách tính (điểm giữ nguyên), chỉ ghi rõ tên.
ROE_TEN = "ROE 4 quý gần nhất trên vốn chủ cuối kỳ"


def _vn_dau(x, places=1):
    """Số kiểu Việt Nam có dấu: +13,0; −8,8 (dấu trừ U+2212 như f2_md)."""
    s = vn(abs(x), places)
    r = round(x, places)
    return ("−" if r < 0 else "+" if r > 0 else "") + s


def cau_f2(info, kq, t, bac=None, tp=None, price=None, *, kem_so=False):
    """Các câu ngắn của dòng "Điểm khuyến nghị" ở F2 (lô 41: kết luận trước, câu dưới 25 chữ, không chữ nội bộ); [] khi không theo điểm.
    Cùng số với chi_tiet và phép cộng (phep_cong); ROE ghi rõ vốn chủ cuối kỳ (khác ROE vốn chủ bình quân của Bảng 9).
    Lô 43 (`bac`, lib/phu_thi_truong.py): bậc B in các câu của bậc B; bậc A thêm độ tin cậy vào cuối câu đầu (rổ: cao; ngoài rổ: trung
    bình, kèm câu mã nằm ngoài rổ). `kem_so=True` trả (câu, dữ liệu ô điểm) cho nơi dựng báo cáo.
    Điểm, lợi suất, phần đóng góp, chênh lệch P/B, ROE và thứ hạng dùng đơn vị phần trăm hoặc điểm phần trăm, chưa làm tròn."""
    if not kq or not kq.get("theo_diem"):
        return ([], {}) if kem_so else []
    info = info or {}
    re_hon = info.get("ty_le_re_hon")
    tin = bac.get("do_tin") if isinstance(bac, dict) and (bac.get("bac") == "A" or bac.get("bo_fa3")) else kq.get("do_tin")
    kc = kq.get("kc")
    pb, pbjl, roe = (info.get(k) for k in ("pb_hom_nay", "pb_hop_ly", "roe_ttm"))
    so = {"diem": kq["diem"] * 100, "tong_loi_suat": t * 100,
          "phan_cong_muc_re": None if kc is None else beta() * kc * 100,
          "pb_hien_tai": pb, "pb_hop_ly": pbjl,
          "chenh_pb_pct": lech_hop_ly(kc) * 100 if pb is not None and pbjl and kc is not None else None,
          "roe_cuoi_ky": None if roe is None else roe * 100,
          "hang_re_pct": None if re_hon is None else re_hon * 100,
          "do_tin_cay": tin, "khuyen_nghi": kq["nhan"]}
    if kq.get("bac") == "B" and bac and tp is not None and price:
        from lib import phu_thi_truong
        out = phu_thi_truong.cau_bac_b(bac, kq, t, tp, price)
        return (out, so) if kem_so else out
    # Văn phong F2 04/12/2026 (mẫu D RATING_SCORE_DETAIL, bản đích HPG): kết luận trước, không đọc lại phép logarit (quy tắc B15),
    # câu P/B hợp lý tách riêng cho dưới 25 chữ. Số giữ nguyên.
    out = [f"Cổ phiếu đạt mức {kq['nhan']} với điểm {_vn_dau(kq['diem'] * 100)}%" + (f" (độ tin cậy {tin})" if tin else "") + "."]
    if re_hon is not None:
        out.append(f"Cổ phiếu rẻ hơn {vn(re_hon * 100, 0)}% số mã đủ dữ liệu dùng để so sánh trong rổ 100 mã.")
        out.append("Thứ hạng dựa trên chênh lệch giữa P/B hiện tại và P/B hợp lý của từng mã.")
    if tin and bac and not bac.get("trong_ro"):
        out.append("Mã nằm ngoài rổ 100 mã theo dõi chính.")
    loi_suat = f"Tổng lợi suất kỳ vọng là {_pct_chu(t)}."
    if so["phan_cong_muc_re"] is not None:
        loi_suat += f" Mức rẻ tương đối đóng góp {_vn_dau(so['phan_cong_muc_re'])} điểm phần trăm."
    out.append(loi_suat)
    if pb is not None and pbjl is not None and kc is not None:
        lech = so_voi_hop_ly_f2(kc)
        out.append(f"P/B hiện tại ở mức {vn(info['pb_hom_nay'], 2)} lần, " + (f"{lech} so với P/B hợp lý là {vn(info['pb_hop_ly'], 2)} lần."
                                                                         if lech else "bằng P/B hợp lý."))
        out.append("Điểm dùng chênh lệch giữa hai mức P/B của chính cổ phiếu.")
        if info.get("roe_ttm") is not None:
            out.append(f"Mức P/B hợp lý tính theo {ROE_TEN} đạt {vn(info['roe_ttm'] * 100)}% (Bảng 9 dùng vốn chủ bình quân).")
            out.append("Khi định giá theo P/B lịch sử, báo cáo dùng P/B các năm trước của cổ phiếu. "
                       "P/B hợp lý được ước tính bằng cách so sánh ROE trên vốn chủ cuối kỳ với các mã trong rổ.")
    else:
        out.append(_dau(info.get("ghi_chu_bai") or "chưa lấy được số của rổ nên mức rẻ tương đối bằng 0") + ".")
    return (out, so) if kem_so else out


def _dau(s):
    return s[:1].upper() + s[1:] if s else s


def _pct_chu(x):
    """Phần trăm một chữ số lẻ trong câu chữ F2 (04/12/2026): 6,5%; số âm dùng dấu trừ: −10,6%."""
    return ("−" if round(x * 100, 1) < 0 else "") + f"{vn(abs(x) * 100)}%"


def so_voi_hop_ly_f2(kc):
    """Vế "thấp hơn 27,7%" / "cao hơn 5,0%" của câu P/B hiện tại so với P/B hợp lý ở F2 (mẫu D 04/12/2026); None khi bằng nhau."""
    x = lech_hop_ly(kc)
    if abs(x) < 0.0005:
        return None
    return f"{'cao' if x > 0 else 'thấp'} hơn {vn(abs(x) * 100)}%"
