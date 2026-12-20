"""Từ các nguồn tỷ số theo ngày, kiểm tra đoạn giao và trả chuỗi P/E, P/B đã nối."""
import datetime as dt
from statistics import median
from .so_lieu import num

STALE_DAYS = 10
NOI_NGAY = 14
NGUONG_NOI = 0.10
COT = ("pe", "pb")
T = "`data-prod-cura.FIIN."


def sql(ticker, organ, d0, d1):
    """Một truy vấn: mỗi phiên d trong [d0, d1] một dòng {d, m (vốn hoá, đồng), npat (đồng), basis (TTM | LFY), eq (đồng)}."""
    y0 = int(d0[:4]) - 2
    return (
        f"WITH px AS (SELECT DATE(TRADING_DATE) d, RYD11 / RYD1 p FROM {T}RATIO_YEAR_DAILY` WHERE TICKER = '{ticker}' AND RYD1 > 0 "
        f"AND RYD11 > 0 AND DATE(TRADING_DATE) BETWEEN '{d0}' AND '{d1}' "
        f"QUALIFY ROW_NUMBER() OVER (PARTITION BY DATE(TRADING_DATE) ORDER BY YEAR_REPORT DESC, UPDATE_DATE DESC) = 1), "
        f"sh AS (SELECT DATE(TRADING_DATE) d, OUTSTANDING_SHARE n FROM {T}OWNER_SHIP` WHERE ORGAN_CODE = '{organ}' AND STATUS = 1 "
        f"AND OUTSTANDING_SHARE > 0 AND DATE(TRADING_DATE) BETWEEN DATE_SUB(DATE '{d0}', INTERVAL 40 DAY) AND '{d1}'), "
        f"x AS (SELECT px.d, px.p * ARRAY_AGG(sh.n ORDER BY sh.d DESC LIMIT 1)[OFFSET(0)] m FROM px JOIN sh "
        f"ON sh.d BETWEEN DATE_SUB(px.d, INTERVAL 40 DAY) AND px.d GROUP BY px.d, px.p), "
        f"isr AS (SELECT YEAR_REPORT y, LENGTH_REPORT q, DATE(PUBLIC_DATE) pub, UPDATE_DATE upd, ISA22 v FROM {T}INCOME_STATEMENT` "
        f"WHERE TICKER = '{ticker}' AND STATUS = 1 AND LENGTH_REPORT BETWEEN 1 AND 5 AND PUBLIC_DATE IS NOT NULL AND ISA22 IS NOT NULL "
        f"AND YEAR_REPORT >= {y0}), "
        f"qv AS (SELECT x.d, i.y * 4 + i.q k, i.v FROM x JOIN isr i ON i.pub <= x.d AND i.q <= 4 "
        f"QUALIFY ROW_NUMBER() OVER (PARTITION BY x.d, i.y, i.q ORDER BY i.pub DESC, i.upd DESC) = 1), "
        f"ttm AS (SELECT d, a[OFFSET(0)].k k, IF(ARRAY_LENGTH(a) = 4 AND a[OFFSET(0)].k - a[OFFSET(3)].k = 3, "
        f"(SELECT SUM(v) FROM UNNEST(a)), NULL) v FROM (SELECT d, ARRAY_AGG(STRUCT(k, v) ORDER BY k DESC LIMIT 4) a FROM qv GROUP BY d)), "
        f"fy AS (SELECT x.d, i.y * 4 + 4 k, i.v FROM x JOIN isr i ON i.pub <= x.d AND i.q = 5 "
        f"QUALIFY ROW_NUMBER() OVER (PARTITION BY x.d ORDER BY i.y DESC, i.pub DESC, i.upd DESC) = 1), "
        f"bs AS (SELECT YEAR_REPORT * 4 + CASE LENGTH_REPORT WHEN 5 THEN 4 WHEN 6 THEN 2 WHEN 9 THEN 3 ELSE LENGTH_REPORT END k, "
        f"DATE(PUBLIC_DATE) pub, UPDATE_DATE upd, BSA78 - IFNULL(BSA210, 0) eq FROM {T}BALANCE_SHEET` WHERE TICKER = '{ticker}' "
        f"AND STATUS = 1 AND PUBLIC_DATE IS NOT NULL AND BSA78 IS NOT NULL AND LENGTH_REPORT IN (1, 2, 3, 4, 5, 6, 9) "
        f"AND YEAR_REPORT >= {y0}), "
        f"eq AS (SELECT x.d, b.eq FROM x JOIN bs b ON b.pub <= x.d "
        f"QUALIFY ROW_NUMBER() OVER (PARTITION BY x.d ORDER BY b.k DESC, b.pub DESC, b.upd DESC) = 1) "
        f"SELECT FORMAT_DATE('%F', x.d) d, x.m, "
        f"CASE WHEN ttm.v IS NOT NULL AND ttm.k >= IFNULL(fy.k, 0) THEN ttm.v ELSE fy.v END npat, "
        f"CASE WHEN ttm.v IS NOT NULL AND ttm.k >= IFNULL(fy.k, 0) THEN 'TTM' WHEN fy.v IS NOT NULL THEN 'LFY' END basis, eq.eq "
        f"FROM x LEFT JOIN ttm USING (d) LEFT JOIN fy USING (d) LEFT JOIN eq USING (d) ORDER BY 1"
    )


def tinh(rows):
    """Dòng truy vấn → [{date, pe, pb, basis}] theo ngày; bội số không dương (lỗ, vốn chủ âm) để trống như ô trống."""
    out = []
    for r in rows:
        m, npat, eq = num(r.get("m")), num(r.get("npat")), num(r.get("eq"))
        if not r.get("d") or not m or m <= 0:
            continue
        out.append({"date": r["d"], "pe": round(m / npat, 6) if npat and npat > 0 else None,
                    "pb": round(m / eq, 6) if eq and eq > 0 else None, "basis": r.get("basis")})
    out.sort(key=lambda x: x["date"])
    return out


def _noi(history, tinh_rows, m, cuoi):
    """(tỷ lệ trung vị tự tính ÷ ANL, số phiên chung) của bội số m trong NOI_NGAY ngày tới ngày dừng cuoi; (None, 0) khi không có."""
    d0 = (dt.date.fromisoformat(cuoi) - dt.timedelta(days=NOI_NGAY)).isoformat()
    anl = {r["date"]: r.get(m) for r in history if d0 <= r["date"] <= cuoi}
    ty = sorted(r[m] / anl[r["date"]] for r in tinh_rows
                if r["date"] in anl and r[m] is not None and anl[r["date"]] is not None and anl[r["date"]] > 0)
    return (median(ty), len(ty)) if ty else (None, 0)


def noi_dai(query, ticker, organ, as_of_date, history):
    """Nối riêng từng bội số khi đủ phiên chung và sai lệch trong ngưỡng."""
    cuoi = {m: max((r["date"] for r in history if r.get(m) is not None), default=None) for m in COT}
    tre = [m for m in COT if cuoi[m] and (as_of_date - dt.date.fromisoformat(cuoi[m])).days > STALE_DAYS]
    if not tre:
        return history
    d0 = (dt.date.fromisoformat(min(cuoi[m] for m in tre)) - dt.timedelta(days=NOI_NGAY)).isoformat()
    q = sql(ticker, organ, d0, as_of_date.isoformat())
    try:
        rows = query(q)
    except Exception:
        return history
    tu = tinh(rows)
    by = {r["date"]: dict(r) for r in history}
    for m in tre:
        ty, _ = _noi(history, tu, m, cuoi[m])
        if ty is None or abs(ty - 1) > NGUONG_NOI:
            continue
        for r in tu:
            if r["date"] > cuoi[m] and r[m] is not None:
                row = by.setdefault(r["date"], {"date": r["date"], "pe": None, "pb": None})
                if row.get(m) is None:
                    row[m] = r[m]
    return [by[d] for d in sorted(by)]
