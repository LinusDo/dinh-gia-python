"""P/E, P/B tự tính nối dài valuation_history.csv sau ngày chuỗi ANL_V_METRIC_DAILY dừng (việc 7d, 09/12/2026, PROVISIONAL).

Vì sao: view ANL_V_METRIC_DAILY lấy RATIO_TTM_DAILY.RTD21, RTD25 nhưng bỏ dòng INDEX_BASIS = 'LFY'. Mã không có BCTC quý chỉ có dòng
LFY, cộng dòng MRY trong mùa báo cáo năm; dòng MRY cuối là 15/04/2026 nên chuỗi P/E của 351 mã, P/B của 320 mã dừng ở 15/04/2026
(GBQ 09/12/2026), công cụ định giá gắn MULTIPLES_STALE (stale_days 10).

Cách tính (một truy vấn GBQ một mã, gọi như các truy vấn khác của bundle.py):
- vốn hoá ngày d = giá thô RATIO_YEAR_DAILY.RYD11 / RYD1 × OWNER_SHIP.OUTSTANDING_SHARE bản gần nhất trong 40 ngày tới d. Không dùng
  STOCK_PRICE.MAT_PRICE: giá đã điều chỉnh lùi theo cổ tức, chia tách (bẫy đơn vị), lệch trung vị 2,7% P/E.
- P/E = vốn hoá ÷ LNST mẹ ISA22 bốn quý liên tiếp (bản công bố, PUBLIC_DATE ≤ d); thiếu quý hoặc báo cáo năm mới hơn thì LNST năm
  gần nhất đã công bố (LFY), như hãng. LNST ≤ 0 thì để trống.
- P/B = vốn hoá ÷ (BSA78 − BSA210) của bảng cân đối công bố gần nhất (PUBLIC_DATE ≤ d). Vốn chủ ≤ 0 thì để trống.
Đối chiếu (09/12/2026, ket-qua-chay/sua-diem-mo-pp-0412/viec-7): 72 mã rổ L1, 12/2025–12/2026, so ANL: |tự tính/ANL − 1| trung vị P/E
0,35%, P90 14,3% (lệch dồn ở mùa báo cáo, lệch quý); P/B 0,0%, P90 7,5%. 351 mã dừng, so dòng LFY của hãng 16/04/2025–08/12/2026:
P/E trung vị 0,0%, P90 4,5% (n 81.896); P/B 0,0%, P90 3,9% (n 88.894). Ngày nối 15/04/2026, so ANL: P/E trung vị 0,0%, 10,3% số mã
lệch trên 10% (31/301); P/B 0,0%, 6,9% (22/319). Lệch lớn là mã đổi số cổ phiếu mạnh (CAT, DSH 2025–2026): hãng tính P/E = giá ÷ EPS
theo số cổ phiếu cũ, P/B LFY = vốn hoá mới ÷ vốn chủ năm cũ; ở đây mọi phần cùng số cổ phiếu, vốn chủ mới nhất.

Kiểm chỗ nối: trung vị tự tính ÷ ANL ở các phiên chung trong NOI_NGAY ngày tới ngày dừng phải lệch không quá NGUONG_NOI; lệch hơn
hoặc không có phiên chung thì không nối bội số đó (MULTIPLES_STALE giữ nguyên), cảnh báo nêu mức lệch.
Không trộn im lặng: mỗi bội số được nối ghi một cảnh báo manifest nêu ngày dừng, số phiên nối, mức lệch ở chỗ nối và nguồn; truy vấn
ghi vào sources (khối boi_so_tu_tinh).
"""
import datetime as dt
import hashlib
import json

BAT = True  # công tắc: False thì bundle giữ nguyên chuỗi ANL_V_METRIC_DAILY như trước (phiên chính quyết, không qua flow.json)
STALE_DAYS = 10  # bằng settings.VALUATION['stale_days'] của công cụ định giá: trễ hơn thì công cụ gắn MULTIPLES_STALE
NOI_NGAY = 14  # số ngày trước ngày dừng dùng để kiểm chỗ nối (tự tính so ANL)
NGUONG_NOI = 0.10  # lệch trung vị tối đa ở chỗ nối; hơn thì không nối (hai cách tính khác nhau, trộn sẽ làm lệch phân vị 5 năm)
COT = ("pe", "pb")
KHOI = "boi_so_tu_tinh"
NGUON = ("tự tính: giá thô RYD11/RYD1 × OWNER_SHIP.OUTSTANDING_SHARE; LNST mẹ ISA22 bốn quý liên tiếp theo PUBLIC_DATE, thiếu thì năm "
         "gần nhất (LFY); vốn chủ mẹ BSA78 − BSA210 bản công bố gần nhất")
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


def _so(v):
    """Số của GBQ (NUMERIC trả về dạng chuỗi) hoặc None."""
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def tinh(rows):
    """Dòng truy vấn → [{date, pe, pb, basis}] theo ngày; bội số không dương (lỗ, vốn chủ âm) để trống như ô trống."""
    out = []
    for r in rows:
        m, npat, eq = _so(r.get("m")), _so(r.get("npat")), _so(r.get("eq"))
        if not r.get("d") or not m or m <= 0:
            continue
        out.append({"date": r["d"], "pe": round(m / npat, 6) if npat and npat > 0 else None,
                    "pb": round(m / eq, 6) if eq and eq > 0 else None, "basis": r.get("basis")})
    out.sort(key=lambda x: x["date"])
    return out


def _nguon(sql_text, rows):
    """Bản ghi sources như bundle.source_of (khối, số dòng, băm truy vấn, băm dòng)."""
    return {"block": KHOI, "rows": len(rows), "query_sha256": hashlib.sha256(sql_text.encode()).hexdigest()[:16],
            "rows_sha256": hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()[:16]}


def _noi(history, tinh_rows, m, cuoi):
    """(tỷ lệ trung vị tự tính ÷ ANL, số phiên chung) của bội số m trong NOI_NGAY ngày tới ngày dừng cuoi; (None, 0) khi không có."""
    d0 = (dt.date.fromisoformat(cuoi) - dt.timedelta(days=NOI_NGAY)).isoformat()
    anl = {r["date"]: r.get(m) for r in history if d0 <= r["date"] <= cuoi}
    ty = sorted(r[m] / anl[r["date"]] for r in tinh_rows
                if r["date"] in anl and r[m] is not None and anl[r["date"]] is not None and anl[r["date"]] > 0)
    if not ty:
        return None, 0
    k = len(ty) // 2
    return (ty[k] if len(ty) % 2 else (ty[k - 1] + ty[k]) / 2), len(ty)


def noi_dai(query, ticker, organ, as_of_date, history, sources, warnings, bat=None):
    """history (dòng {date, pe, pb, ps, ev_ebitda} của valuation_history.csv, ANL_V_METRIC_DAILY) nối thêm P/E, P/B tự tính cho các
    phiên sau ngày cuối có số của từng bội số, khi bội số đó trễ hơn STALE_DAYS ngày so as_of_date và chỗ nối khớp (NGUONG_NOI).
    Trả history mới (theo ngày); cảnh báo, nguồn ghi vào warnings, sources. Tắt (BAT hoặc bat = False), history rỗng, chưa trễ: trả
    nguyên history, không truy vấn. Truy vấn lỗi: giữ nguyên history, ghi cảnh báo (bundle không hỏng vì phần nối)."""
    if not (BAT if bat is None else bat) or not history:
        return history
    cuoi = {m: max((r["date"] for r in history if r.get(m) is not None), default=None) for m in COT}
    tre = [m for m in COT if cuoi[m] and (as_of_date - dt.date.fromisoformat(cuoi[m])).days > STALE_DAYS]
    if not tre:
        return history
    d0 = (dt.date.fromisoformat(min(cuoi[m] for m in tre)) - dt.timedelta(days=NOI_NGAY)).isoformat()
    q = sql(ticker, organ, d0, as_of_date.isoformat())
    try:
        rows = query(q)
    except Exception as e:  # noqa: BLE001 (phần nối không được làm hỏng bundle)
        warnings.append(f"valuation_history: {', '.join(tre)} của ANL_V_METRIC_DAILY dừng {min(cuoi[m] for m in tre)}; không nối được "
                        f"P/E, P/B tự tính ({type(e).__name__}: {str(e)[:160]})")
        return history
    sources.append(_nguon(q, rows))
    tu = tinh(rows)
    by = {r["date"]: dict(r) for r in history}
    for m in tre:
        ty, n = _noi(history, tu, m, cuoi[m])
        lech = None if ty is None else f"{(ty - 1) * 100:+.1f}%"
        if ty is None or abs(ty - 1) > NGUONG_NOI:
            warnings.append(f"valuation_history: {m} của ANL_V_METRIC_DAILY dừng {cuoi[m]}; không nối {m} tự tính: "
                            + ("không có phiên chung để kiểm chỗ nối" if ty is None else
                               f"chỗ nối lệch {lech} (trung vị {n} phiên, ngưỡng {NGUONG_NOI:.0%})"))
            continue
        them, goc = [], {}
        for r in tu:
            if r["date"] > cuoi[m] and r[m] is not None:
                row = by.setdefault(r["date"], {"date": r["date"], "pe": None, "pb": None, "ps": None, "ev_ebitda": None})
                if row.get(m) is None:
                    row[m] = r[m]
                    them.append(r["date"])
                    goc[r.get("basis") or "?"] = goc.get(r.get("basis") or "?", 0) + 1
        if not them:
            warnings.append(f"valuation_history: {m} của ANL_V_METRIC_DAILY dừng {cuoi[m]}; tự tính không ra phiên nào để nối "
                            f"({len(rows)} dòng truy vấn)")
            continue
        ky = f"; kỳ LNST {', '.join(f'{k} {v}' for k, v in sorted(goc.items()))}" if m == "pe" else ""
        warnings.append(f"valuation_history: {m} của ANL_V_METRIC_DAILY dừng {cuoi[m]}; nối {len(them)} phiên {m} tự tính "
                        f"{them[0]}…{them[-1]}, chỗ nối lệch {lech} so ANL ({n} phiên){ky} ({NGUON})")
    return [by[d] for d in sorted(by)]
