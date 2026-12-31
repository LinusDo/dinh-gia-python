"""Truy vấn FIIN theo mã và ngày chốt, ghi báo cáo và dữ liệu thị trường dùng khi định giá."""
import csv
import json
import io
import re
import os
import math
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
from bisect import bisect_left, bisect_right
from ..cau_hinh import doc
from .so_lieu import num
from . import fa_thay_the, lich_su


SQL = doc("loi/truy_van")
NGANH = {ma: nganh for nganh, nhom in doc("loi/nganh").items() for ma in nhom.split()}
BIEN_DO_SAN = {"HOSE": 7, "HSX": 7, "HNX": 10, "UPCOM": 15}  # Biên độ giá trong phiên, phần trăm.
NGAY_DAU_GIA_KHOP = "2023-01-03"  # Chỉ nối giá khớp lệnh chưa điều chỉnh từ ngày này trở đi.
CO_PHIEU_TU_VON_CHU = re.compile(
    r"cổ tức.{0,38}bằng cổ phiếu|cổ tức cổ phiếu|cổ phiếu thưởng|"
    r"trả cổ tức.{0,35}phát hành cổ phiếu|phát hành cổ phiếu.{0,20}trả cổ tức|dividend shares|stock dividend|bonus shares", re.I)


def recipes(ticker, as_of, first_year):
    start = str(int(as_of[:4]) - 6) + "-01-01"
    return {k: v.format(ticker=ticker, day=as_of, start=start, year=first_year, organ="{organ}") for k, v in SQL.items()}


def text(value, digits=6):
    if value is None:
        return ""
    if isinstance(value, float):
        out = f"{value:.{digits}f}".rstrip("0").rstrip(".")
        return "0" if out in ("-0", "") else out
    return str(value)


def bn(value):
    v = num(value)
    return None if v is None else v / 1e9


def day(value):
    return "" if not value or str(value)[:4] in ("1753", "1953", "1900") else str(value)[:10]


def write_csv(path, header, rows, digits=6):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([text(row.get(k), digits) for k in header])
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(buffer.getvalue())


def write_json(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)


def quarter_end(y, q):
    return dt.date(int(y), 3 * int(q), 30 if int(q) in (2, 3) else 31)


def bs_with_cumulative(quarters, cumulative):
    def key(r):
        return int(r["y"]), int(r["q"])

    rows = []
    quarter_of = {5: 4, 6: 2, 9: 3}
    for r in [*quarters, *cumulative]:
        y, length = int(r["y"]), int(r["q"])
        q = quarter_of.get(length, length)
        if (str(r.get("status", "1")) == "1" and 1 <= q <= 4
                and (not r.get("end") or str(r["end"])[:10] == quarter_end(y, q).isoformat())):
            rows.append(r)
    out = {}
    for r in rows:
        if int(r["q"]) <= 5:
            out.setdefault(key(r), r)
    for r in rows:
        y, length = int(r["y"]), int(r["q"])
        if q := quarter_of.get(length):
            copy = {**r, "q": q}
            out.setdefault(key(copy), copy)
    return list(out.values())


def periods(statement_rows, as_of):
    out = {}
    for r in statement_rows:
        y, q = int(r["y"]), int(r["q"])
        end = dt.date(y, 12, 31) if q == 5 else quarter_end(y, q)
        if end <= as_of:
            out[str(y) if q == 5 else f"{y}Q{q}"] = r
    return out


def contiguous_tail(quarters):
    keys = [int(r["period"][:4]) * 4 + int(r["period"][-1]) for r in quarters]
    start = 0
    for n in range(1, len(keys)):
        if keys[n] - keys[n - 1] != 1:
            start = n
    return quarters[start:]


def _he_so_noi_gia(adjusted, raw, traded, first_adj, older, market_days):
    """Hệ số đưa giá khớp lệnh cũ về cùng mức với giá điều chỉnh. None khi không đủ số để nối."""
    if not first_adj or not (older or any(d < first_adj for d in raw)):
        return None
    previous = older[-1] if older else None
    market_at = bisect_left(market_days, first_adj)
    prev_session = market_days[market_at - 1] if market_at else max((d for d in raw if d < first_adj), default=previous)
    previous_close = num((traded.get(previous) or {}).get("c"))
    adjusted_previous = num(adjusted[first_adj].get("prev_close"))
    if adjusted_previous and adjusted_previous > 0 and previous_close and previous_close > 0 and previous == prev_session:
        # Cả hai bảng dùng nghìn đồng. Nhân × 1.000 khi ghi OHLC, sau khi áp dụng hệ số.
        return adjusted_previous / previous_close
    # Phiên liền trước không khớp thì so giá đóng cửa của chính phiên điều chỉnh đầu tiên.
    close_adj = num(adjusted[first_adj]["c"])
    close_traded = num((traded.get(first_adj) or {}).get("c"))
    if close_adj and close_adj > 0 and close_traded and close_traded > 0:
        return close_adj / close_traded
    return None


def _nghin(x):
    """Nghìn đồng -> đồng. Ô trống (ví dụ giá mở cửa phiên cuối chưa có) giữ None."""
    v = num(x)
    return None if v is None else 1000 * v


def prices_daily(rows_adj, rows_raw, rows_traded, as_of_date, market_days=()):
    """Giá ngày từ sáu năm trước: giá điều chỉnh (nghìn đồng × 1.000), nối thêm giá khớp lệnh cũ nhân hệ số.

    Khối lượng FIIN tính theo chục cổ phiếu nên nhân 10.
    """
    adjusted = {r["d"]: r for r in rows_adj}
    raw = {r["d"]: num(r["c"]) for r in rows_raw}
    traded = {r["d"]: r for r in rows_traded}
    first_adj = min(adjusted) if adjusted else None
    older = sorted(d for d in traded if first_adj is None or d < first_adj)
    factor = _he_so_noi_gia(adjusted, raw, traded, first_adj, older, market_days)
    older = [d for d in older if d >= NGAY_DAU_GIA_KHOP]
    unusable = [d for d in older if None in (num(traded[d]["c"]), num(traded[d]["h"]), num(traded[d]["l"]))
                or not num(traded[d]["l"]) <= num(traded[d]["c"]) <= num(traded[d]["h"])]
    sessions = sorted(set(adjusted) | set(raw) | set(older))
    start5 = dt.date(as_of_date.year - 6, 1, 1)
    full = []
    for d in sessions:
        if d < start5.isoformat():
            continue
        row = {"date": d, "close_raw": None if raw.get(d) is None else round(raw[d], 2)}
        t, a = traded.get(d), adjusted.get(d)
        v = None if t is None or num(t["v"]) is None else int(num(t["v"]) * 10)
        if t is None and a:  # lô 41b: phiên không có lệnh khớp (STOCK_PRICE không có dòng) → khối lượng khớp 0
            v = 0
        if a:
            row.update(open=_nghin(a["o"]), high=_nghin(a["h"]), low=_nghin(a["l"]), close=_nghin(a["c"]), volume=v)
        elif d in older and factor and (not unusable or d > unusable[-1]):
            row.update(high=round(1000 * num(t["h"]) * factor, 2), low=round(1000 * num(t["l"]) * factor, 2),
                       close=round(1000 * num(t["c"]) * factor, 2), volume=v)
        full.append(row)
    return full


def bo_sung_quyen(data, as_of):
    groups = {}
    for row in data.get("events") or []:
        ex, public = row.get("exright_date"), row.get("date")
        if row.get("type") != "ISS" or not ex or not public or not public <= ex <= as_of:
            continue
        title = re.search(r"Issues (dividend|bonus) shares at (\d+(?:\.\d+)?)%", row.get("event") or "", re.I)
        rate = num(row.get("exercise_ratio"))
        if not title or not rate or rate <= 0 or not math.isclose(float(title[2]) / 100, rate):
            continue
        method = "DIV" if title[1].lower() == "dividend" else "Bonus"
        groups.setdefault(ex, {})[method, rate] = row
    shares = {r["d"]: num(r["RTD3"]) for r in data.get("ratio_ttm_daily") or [] if r.get("RTD3")}
    issues = list(data.get("share_issues") or [])
    for ex, events in sorted(groups.items()):
        before = shares.get(max((d for d in shares if d < ex), default=""))
        after = shares.get(ex)
        if not before or not after or not math.isfinite(before) or not math.isfinite(after) or before <= 0:
            continue
        known = {(str(r.get("method")).lower(), num(r.get("exercise_ratio"))) for r in issues
                 if r.get("exright_date") == ex and r.get("issue_status") == "D"}
        rights = {(m.lower(), v) for m, v in events} | known
        if any(m not in ("div", "bonus") or not v or not math.isfinite(v) or v <= 0 for m, v in rights) or len({m for m, v in rights}) != len(rights):
            continue
        if abs(after / before - 1 - sum(v for _, v in rights)) >= .0001:
            continue
        for (method, rate), row in events.items():
            if (method.lower(), rate) in known:
                continue
            kind = r"trả cổ tức|chia cổ tức" if method == "DIV" else r"cổ phiếu thưởng|tăng vốn cổ phần từ|nguồn vốn chủ sở hữu"
            news = [r for r in data.get("issue_results") or [] if r.get("id") and ex <= (r.get("public_date") or "") <= as_of
                    and (dt.date.fromisoformat(r["public_date"]) - dt.date.fromisoformat(ex)).days <= 90
                    and re.search(r"kết quả (?:đợt )?phát hành (?:cổ phiếu|cp)\b", r.get("title") or "", re.I)
                    and re.search(kind, r["title"], re.I)]
            if not news:
                continue
            issues.append(dict(exright_date=ex, method=method, exercise_ratio=rate,
                               issue_price=row.get("value_per_share"), issue_status="D"))
    data["share_issues"] = issues


def _phan_loai_quyen(issues, events, as_of):
    """Gom quyền theo ngày giao dịch không hưởng quyền: cổ phiếu không thu tiền, quyền mua có giá, cổ tức tiền."""
    free, paid, cash = {}, {}, {}

    def add(target, row, value):
        date = day(row.get("exright_date"))
        if date and date <= as_of:
            target.setdefault(date, set()).add(value)

    for r in issues or []:
        method, ratio, price = r.get("method"), num(r.get("exercise_ratio")), num(r.get("issue_price"))
        if r.get("issue_status") != "D" or ratio is None or not math.isfinite(ratio) or ratio <= 0:
            continue
        if method in ("Bonus", "DIV") and price in (None, 0):
            add(free, r, ratio)
        elif method == "Rights" and price and math.isfinite(price) and price > 0:
            add(paid, r, (ratio, price))
    for r in events or []:
        ratio, cash_per_share = num(r.get("exercise_ratio")), num(r.get("value_per_share"))
        if CO_PHIEU_TU_VON_CHU.search(r.get("event") or ""):
            if ratio and math.isfinite(ratio) and ratio > 0:
                add(free, r, ratio)
        elif r.get("type") == "DIV" and cash_per_share and math.isfinite(cash_per_share) and cash_per_share > 0:
            add(cash, r, cash_per_share)
    return free, paid, cash


def _gia_tham_chieu_ly_thuyet(prev, cur, date, free, paid, cash, limit_ratio):
    """Giá tham chiếu tính từ tỷ lệ quyền khi ngày đó chỉ có đúng một quyền mỗi loại. None nếu không tính được."""
    if not (date in free or date in paid) or any(len(group.get(date, ())) > 1 for group in (free, paid, cash)):
        return None
    raw0, raw1 = (num(r.get("close_raw")) for r in (prev, cur))
    if not (raw0 and raw1 and min(raw0, raw1) > 0):
        return None
    bonus = next(iter(free.get(date, ())), 0)
    ratio, price = next(iter(paid.get(date, ())), (0, 0))
    dividend = next(iter(cash.get(date, ())), 0)
    theoretical = (raw0 - dividend + ratio * price) / (1 + bonus + ratio)
    if theoretical > 0 and abs(raw1 / theoretical - 1) <= limit_ratio:
        return theoretical * cur["close"] / raw1
    return None


def dieu_chinh_gia_quyen(rows, issues, events, exchange, as_of, market_days=(), *, tham_chieu=None):
    """Phiên nào giá nhảy quá biên độ sàn mà khớp với một sự kiện quyền thì nhân hệ số cho mọi phiên trước đó. Sửa `rows` tại chỗ."""
    limit = BIEN_DO_SAN.get(str(exchange or "").strip().upper())
    if limit is None:
        return
    free, paid, cash = _phan_loai_quyen(issues, events, as_of)
    sessions = [r for r in rows if r.get("close")]
    limit_ratio = (limit + 0.5) / 100  # Cộng 0,5 điểm phần trăm cho sai số làm tròn bước giá.
    tham_chieu = tham_chieu or {}
    for prev, cur in zip(sessions, sessions[1:]):
        date = cur["date"]
        if abs(cur["close"] / prev["close"] - 1) <= limit_ratio:
            continue
        # Bỏ qua khi giữa hai phiên có giá còn phiên thị trường bị thiếu.
        if market_days and bisect_left(market_days, date) - bisect_right(market_days, prev["date"]):
            continue
        reference = num(tham_chieu.get(date))
        theoretical = _gia_tham_chieu_ly_thuyet(prev, cur, date, free, paid, cash, limit_ratio)
        if theoretical is not None:
            reference = theoretical
        if not reference or reference <= 0 or not math.isfinite(reference) or abs(cur["close"] / reference - 1) > limit_ratio:
            continue
        factor = reference / prev["close"]
        for r in rows:
            if r["date"] >= date:
                break
            for col in ("open", "high", "low", "close"):
                if r.get(col) is not None:
                    r[col] = round(r[col] * factor, 2)


def ghi_bv_fiin(folder, rtd, bs):
    write_csv(os.path.join(folder, "bv_fiin_ngay.csv"), ["date", "RTD3", "RTD7", "RTD25"],
              [dict(rtd[d], date=d) for d in sorted(rtd)[-60:]], digits=15)
    write_csv(os.path.join(folder, "bv_fiin_bs.csv"), ["y", "q", "bs_create", "bs_public", "BSA78", "BSA210", "BSA80"], bs)


def sua_mau_so_cu(rtd, metric, bs):
    """Phiên FIIN chia vốn chủ cho số cổ phiếu cũ: tính lại RTD7, RTD25 theo số đang lưu hành trước khi ghi mọi tệp."""
    from . import bv_fiin
    ts = {d: (num(r.get("RTD3")), None, None, num(r.get("RTD25")), num(r.get("RTD7"))) for d, r in rtd.items()}
    ky = [dict(y=int(r["y"]), q=int(r["q"]), cre=r["bs_create"], pub=r["bs_public"], eq=num(r["BSA78"]),
               mi=num(r["BSA210"]) or 0, von=num(r["BSA80"])) for r in bs if r.get("bs_create") and num(r.get("BSA80")) is not None]
    for d, (dung, goc, loi) in bv_fiin.sua(ts, ky).items():
        if loi == "mau_so_cu":
            pb = num(rtd[d].get("RTD25"))
            rtd[d] = dict(rtd[d], RTD7=dung, RTD25=pb * goc / dung if pb else rtd[d].get("RTD25"))
            if (metric.get(d) or {}).get("PB_TTM"):
                metric[d]["PB_TTM"] *= goc / dung


def beta_5p(rows, ticker, as_of):
    """Bình quân RTD35 của tối đa 5 ngày khác nhau có số, tính cả ngày chốt."""
    phien = {}
    for row in rows:
        day = row.get("d") or row.get("date")
        if not day or day > as_of or row.get("ticker", ticker) != ticker:
            continue
        raw = row.get("RTD35", row.get("beta_2y", row.get("beta")))
        beta = num(raw)
        if beta is not None:
            phien[day] = beta
    dates = sorted(phien)[-5:]
    mean = math.fsum(phien[d] for d in dates) / len(dates) if dates else None
    return {"beta_2y_5p": mean, "beta_2y_5p_n": len(dates)}


def von_fiin(rtd):
    history = []
    shares = num(rtd[max(rtd)].get("RTD3")) if rtd else None
    for day in sorted(rtd, reverse=True):
        r = rtd[day]
        n, bv, cap = (num(r.get(k)) for k in ("RTD3", "RTD7", "RTD11"))
        if not n or n <= 0 or n != shares:
            break
        eq = round(n * bv / 1e9, 6) if bv is not None else None
        period = f"{r['y']}Q{r['q']}" if r.get("y") and r.get("q") else None
        price = cap / n if cap else None
        # Với cùng kỳ và vốn, phiên mới hơn có giá cao hơn đã đủ để kiểm trần phát hành.
        if history and history[-1][1:3] == [period, eq] and (history[-1][3] or 0) >= (price or 0):
            continue
        history.append([day, period, eq, price])
    return {"equity_fiin_bn": history[0][2] if history else None, "equity_fiin_history": history}


def gia_va_quyen(data, folder, as_of):
    as_of_date = dt.date.fromisoformat(as_of)
    general = (data["general"] or [{}])[0]
    market_days = sorted({r["d"] for r in data["index"]})
    full = prices_daily(data["prices_adj"], data["close_raw"], data["volume"], as_of_date, market_days)
    references = {r["d"]: 1000 * price for r in data["prices_adj"] if (price := num(r.get("prev_close"))) is not None}
    bo_sung_quyen(data, as_of)
    dieu_chinh_gia_quyen(full, data["share_issues"], data["events"], general.get("exchange"), as_of, market_days,
                        tham_chieu=references)
    write_csv(folder / "prices_daily.csv", ["date", "open", "high", "low", "close", "volume"], full)

    def known(row, announced):
        return {k: v if k == announced or not k.endswith("date") or not v or v <= as_of else "" for k, v in row.items()}

    issues = [dict(exright_date=day(r["exright_date"]), method=r["method"],
                   exercise_ratio=num(r["exercise_ratio"]), issue_price=num(r["issue_price"])) for r in data["share_issues"]]
    write_csv(folder / "share_issues.csv", ["exright_date", "method", "exercise_ratio", "issue_price"], issues)
    dividends = [known({k: day(v) if k.endswith("date") else v for k, v in r.items()}, "public_date")
                 for r in sorted(data["dividends"], key=lambda r: r["public_date"])]
    for dv in dividends:
        dv["value_per_share"] = num(dv["value_per_share"])
    write_csv(folder / "dividends.csv", ["ex_right_date", "payment_date", "value_per_share", "source_year", "duration"], dividends)


def thi_truong(query, ticker, organ, data, folder, as_of, bs):
    as_of_date = dt.date.fromisoformat(as_of)
    rtd = {r["d"]: r for r in data["ratio_ttm_daily"] if r["d"] <= as_of}
    metric = {}
    for r in data["metric_daily"]:
        metric.setdefault(r["d"], {})[r["m"]] = num(r["v"])
    sua_mau_so_cu(rtd, metric, data.get("bv_fiin_bs") or [])
    ghi_bv_fiin(folder, rtd, data.get("bv_fiin_bs") or [])
    history = [dict(date=d, pe=r.get("PE_TTM"), pb=r.get("PB_TTM")) for d, r in sorted(metric.items())]
    history = lich_su.noi_dai(query, ticker, organ, as_of_date, history)
    write_csv(folder / "valuation_history.csv", ["date", "pe", "pb"], history)
    # Giữ độ chính xác của RTD35 khi cần tính lại từ tệp phiên.
    daily = [dict(date=d, pe=num(r["RTD21"]), pb=num(r["RTD25"]),
                  beta_2y=str(r["RTD35"]) if r.get("RTD35") is not None else "")
             for d, r in sorted(rtd.items())]
    write_csv(folder / "valuation_daily.csv", ["date", "pe", "pb", "beta_2y"], daily)
    last = rtd[max(rtd)] if rtd else {}
    backup = fa_thay_the.lay(query, ticker, as_of)
    write_json(folder / fa_thay_the.FILE, backup)
    if not last.get("RTD3") and last.get("d") == as_of:
        today = next((r for r in backup["ratios"] if r["ma"] == ticker and r["d"] == as_of), {})
        last = dict(last, RTD3=today.get("n"))
    shares = num(last.get("RTD3"))
    snapshot = {"ticker": ticker, "price_date": max(rtd) if rtd else None, "ratio_date": max(rtd) if rtd else None,
                "price": None if not shares or not num(last.get("RTD11")) else round(num(last["RTD11"]) / shares, 2),
                "shares_outstanding": None if shares is None else int(shares),
                "pb": num(last.get("RTD25")), "beta_2y": num(last.get("RTD35")), "eps_ttm": num(last.get("RTD14"))}
    snapshot.update(beta_5p(rtd.values(), ticker, as_of))
    snapshot.update(von_fiin(rtd))
    snapshot["bs_public_dates"] = {k: r["bs_public"] for k, r in bs.items() if r.get("bs_public")}
    write_json(os.path.join(folder, "market_snapshot.json"), snapshot)


def build(query, ticker, as_of, folder):
    stamp = dt.date.fromisoformat(as_of)
    sql = recipes(ticker, as_of, stamp.year - 11)
    organizations = query(sql.pop("organization"))
    if not organizations:
        raise ValueError(f"Thiếu thông tin doanh nghiệp {ticker}")
    org = organizations[0]
    organ = org["ORGAN_CODE"]
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", organ):
        raise ValueError("Sai mã tổ chức")
    optional = {"issue_results", "share_issues"}
    needed = {k: q.replace("{organ}", organ) for k, q in sql.items()}

    def get(name):
        try:
            return query(needed[name])
        except Exception:
            if name not in optional:
                raise
            return None
    with ThreadPoolExecutor(6) as pool:
        data = dict(zip(needed, pool.map(get, needed)))
    bs = periods(bs_with_cumulative(data["bs"], data["bs_cumulative"]), stamp)
    fields = ["period", "equity_total", "minority_bs", "charter_capital"]
    reports = [dict(period=k, equity_total=bn(r.get("BSA78")), minority_bs=bn(r.get("BSA210")),
                    charter_capital=bn(r.get("BSA80"))) for k, r in sorted(bs.items())]
    quarters = contiguous_tail([r for r in reports if "Q" in r["period"]])
    write_csv(folder / "fundamentals_quarterly.csv", fields, quarters, digits=3)
    write_csv(folder / "fundamentals_annual.csv", fields, [r for r in reports if "Q" not in r["period"]], digits=3)
    gia_va_quyen(data, folder, as_of)
    thi_truong(query, ticker, organ, data, folder, as_of, bs)
    icb = org["ICB_CODE"] or ""
    write_json(folder / "profile.json", dict(icb_code=icb))
    return dict(icb_code=icb, com_type_code=org["COM_TYPE_CODE"] or "")
