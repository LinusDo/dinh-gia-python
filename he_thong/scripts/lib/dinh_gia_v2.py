"""A2 và A4 của F2 v2. Phép tính thuần trên bản ghi F2 và bundle tại ngày chốt."""
import calendar
import csv
import datetime as dt
import json
import math
import os
import re
from pathlib import Path
from decimal import Decimal
from statistics import mean, median

from lib import label


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def rows(path):
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


CFG = read_json(Path(__file__).resolve().parents[2] / "references/tham-so-v2.json")
# Phát lại các bộ hồi quy v2 đã lưu trước G128. Khi dựng mới dùng công tắc trong JSON.
if os.environ.get("RT_F2_REPLAY") == "v2":
    CFG["dinh_gia"]["che_do"] = "v2"
    CFG["tp"]["trong_so_ta"] = 0
LIMIT = CFG["thresholds"]
KDG = label.KDG
MA_KDG = re.compile(r"K[1-8]", re.I)


def num(v):
    try:
        x = float(v)
    except (ValueError, TypeError):
        return None
    return x if math.isfinite(x) and not isinstance(v, bool) else None


def vn(x, n=2):
    return f"{x:,.{n}f}".translate(str.maketrans(",.", ".,")) if x is not None else "thiếu"


def horizon(day):
    return dt.date.fromisoformat(day) + dt.timedelta(days=365)


def dividend_forecast(series, day, calendar_rows=None):
    """Lịch chi đủ năm có thể rỗng. Phân biệt dự phóng bằng 0 với thiếu dự phóng."""
    end = horizon(day)
    if calendar_rows is not None:
        payments = [num(r.get("dps")) for r in calendar_rows if day < r["payment_date"] <= end.isoformat()]
        return "Lịch chi", sum(payments) if None not in payments and all(x >= 0 for x in payments) else None
    for key in (f"{end.year}F", day[:4] + "F"):
        value = num(series.get(key))
        if value is not None and value >= 0:
            return key, value
    return None, None


def securities(profile):
    return (str(profile.get("company_type", "")).upper() == "SECURITIES"
            or profile.get("com_type_code") == "CK" or str(profile.get("icb_code")) == "8777")


def securities_cash(bundle, day):
    """Chỉ tính các đợt đã công bố khi công ty chứng khoán chưa có dự phóng."""
    path = bundle / "dividends.csv"
    if not path.is_file() or not path.stat().st_size:
        return None, None
    payments = []
    for r in rows(path):
        if not r.get("public_date"):
            return None, None
        if r["public_date"] > day:
            continue
        if not r.get("payment_date"):
            return None, None
        payments.append(dict(payment_date=r["payment_date"], dps=r.get("value_per_share")))
    _, cash = dividend_forecast({}, day, payments)
    if cash is None:
        return None, None
    reason = ("FiinGroup chưa ghi nhận lịch chi tiền trong 12 tháng tới. Do thiếu dự phóng, ACBS tạm tính cổ tức bằng 0."
              if not cash else "Chưa có dự phóng nên chỉ tính các đợt chi tiền đã công bố trong 12 tháng tới.")
    return cash, reason


def source_inputs(folder, ticker, day):
    """Đọc hai bảng A7 của cùng lô. Thiếu đối chứng khác với sai lệch vượt dung sai."""
    folder = Path(folder)
    checks = [r for r in rows(folder / "a7-doi-chieu.csv") if r["ma"] == ticker]
    rights = next((r for r in rows(folder / "su-kien-quyen.csv") if r["ma"] == ticker and
                   r["pham_vi"] == "12_thang" and r["ngay_danh_gia"] == day), None)
    if not rights or not checks:
        raise ValueError(f"Thiếu kết quả A7 đúng ngày cho {ticker}.")
    diffs = [dict(field=r["chi_tieu"], period=r["ky"], a1=r["so_he_thong"], a7=r["so_nguon_2"],
                  diff_pct=num(r["lech_pct"]), exceeds_tolerance=True, source=r["link"])
             for r in checks if r["dat"] == "lệch"]
    missing = sum(r["dat"] not in ("đạt", "lệch") for r in checks)
    check = dict(status="fail" if diffs else "pending" if missing else "pass", diffs=diffs,
                 missing=missing, checked=len(checks)-missing)
    check["plans"] = [dict(name=r["chi_tieu"].split(" — ")[-1], value=num(r["so_nguon_2"]),
                           unit=r["don_vi"], source=r["link"], status=r["dat"]) for r in checks
                      if r["chi_tieu"].startswith("Kế hoạch") and r["ky"] == day[:4]
                      and r["link"] and num(r["so_nguon_2"]) is not None]
    result = dict(source_check=check)
    if rights["trang_thai"] != "du_nguon":
        return result
    check["rights_source"] = rights["link"]
    result["verified_actions"] = verified_issues(rights)
    return result


def recheck_rights(bundle, day, check):
    """Tính lại A1 từ công bố gốc trong bundle, không lấy số A7 làm đầu vào."""
    start = (dt.date.fromisoformat(day) - dt.timedelta(days=365)).isoformat()
    span = f"{start} → {day}"
    rates = {}
    for r in rows(bundle / "su_kien.csv"):
        ex = r.get("exright_date", "")
        if not start < ex <= day or not "0" < r.get("public_date", "") <= day or r.get("type") != "ISS":
            continue
        match = re.search(r"Issues dividend shares at ([0-9]+(?:[.][0-9]+)?)%", r["event"], re.I)
        if not match or num(r["ratio"]) is None:
            return
        rate = Decimal(match[1]) / 100
        # Bản số có thể bị làm tròn. Nếu hai trường mâu thuẫn thì giữ cờ.
        if rate <= 0 or abs(rate - Decimal(r["ratio"])) > Decimal("0.000005") or ex in rates:
            return
        rates[ex] = rate
    if not rates:
        return
    for r in rows(bundle / "share_issues.csv"):
        ex = r.get("exright_date", "")
        if start < ex <= day and r.get("issue_status") != "N" and r.get("method", "").upper() != "EMPL":
            if ex not in rates or r["method"].upper() != "DIV" or num(r["exercise_ratio"]) is None:
                return
            if abs(Decimal(r["exercise_ratio"]) - rates[ex]) > Decimal("0.000005"):
                return
    factor = math.prod(1 + x for x in rates.values())
    payments = [r for r in rows(bundle / "dividends.csv") if start < r["ex_right_date"] <= day
                and "0" < r["public_date"] <= day]
    values = {("Hệ số số cổ phiếu từ quyền 12 tháng", span): factor}
    for ex, x in rates.items():
        values["Phát hành cổ phiếu cho cổ đông hiện hữu", ex] = 100 * x
    if payments and all(num(r["value_per_share"]) is not None for r in payments):
        values["DPS tiền mặt 12 tháng, quy về cổ phiếu cuối kỳ", span] = sum(
            Decimal(r["value_per_share"]) / math.prod(1 + x for ex, x in rates.items() if ex >= r["ex_right_date"])
            for r in payments)
    remain = []
    for diff in check["diffs"]:
        x = values.get((diff["field"], diff["period"]))
        if x is None or not diff["source"] or num(diff["a7"]) is None or x != Decimal(diff["a7"]):
            remain.append(diff)
            continue
        check.setdefault("reconciled", []).append(dict(diff, recalculated=str(x), rates={k: str(v) for k, v in rates.items()},
            calculation_source="su_kien.csv:event" + (" + dividends.csv" if diff["field"].startswith("DPS") else "")))
    check["diffs"] = remain
    if not remain:
        check["status"] = "pending" if check["missing"] else "pass"


def verified_issues(rights):
    """Đối chiếu số cổ phiếu của cả cửa sổ A7 trước khi lọc theo ngày khuyến nghị."""
    events = []
    for part in rights["su_kien"].split(" | "):
        match = re.fullmatch(r"(\d{4}-\d{2}-\d{2}) (Quyền mua cổ phiếu|Phát hành cổ phiếu cho cổ đông hiện hữu) "
                             r"([0-9.]+)%(?: giá ([0-9.]+) đ/cp)?", part)
        if match:
            ex, kind, ratio, cost = match.groups()
            events.append(dict(date=ex, method="rights" if kind.startswith("Quyền") else "bonus",
                               ratio=float(ratio)/100, issue_price=num(cost)))
    groups = {e["date"] for e in events}
    shares = math.prod(1 + sum(e["ratio"] for e in events if e["date"] == ex) for ex in sorted(groups))
    if not math.isclose(shares, float(rights["he_so_dieu_chinh"]), abs_tol=1e-9):
        raise ValueError(f"Chưa khớp hệ số số cổ phiếu A7 của {rights['ma']}.")
    return events


def actions(bundle, day, verified=None):
    """Gộp quyền cùng ngày trước khi nhân hệ số giữa các ngày. Không lấy ngày đăng ký thay ngày GDKHQ."""
    groups = {}
    prices = {}
    for r in rows(bundle / "share_issues.csv") if verified is None else verified:
        ex = r.get("exright_date") or r.get("date")
        kind = (r.get("method") or r.get("type") or "").lower()
        if (r.get("public_date") or day) > day:
            continue
        if not ex or ex > day or kind not in ("div", "bonus", "rights", "split") or r.get("issue_status") == "N":
            continue
        ratio = num(r.get("exercise_ratio", r.get("ratio")))
        cost = num(r.get("issue_price")) if kind == "rights" else 0
        if ratio is None or ratio <= 0:
            continue
        groups.setdefault(ex, set()).add((kind, ratio, cost))
    result = []
    for ex, group in sorted(groups.items()):
        total = sum(x[1] for x in group)
        item = dict(date=ex, ratio=total, source="share_issues.csv" if verified is None else "A7",
                    issues=[dict(method=k, ratio=r, issue_price=p) for k, r, p in sorted(group, key=str)])
        factor = 1 + total
        if any(x[0] == "rights" for x in group):
            if not prices:
                prices = {r["date"]: num(r.get("close_raw")) for r in rows(bundle / "prices_daily.csv")}
            last = max((d for d, p in prices.items() if d < ex and p and p > 0), default=None)
            price = prices.get(last)
            if not price or any(x[2] is None or x[2] < 0 for x in group):
                factor = None
            else:
                terp = (price + sum(r * p for _, r, p in group)) / factor
                item.update(close_raw=price, close_date=last, terp=terp)
                factor = price / terp
        result.append(dict(item, factor=factor, share_factor=1 + total))
    return result


def factor_after(events, day):
    factors = [r["factor"] for r in events if r["date"] > day]
    return None if None in factors else math.prod(factors)


def annual_share_basis(bundle, day):
    """RTD3 theo ngày, đơn vị cổ phiếu. Không hồi tố phát hành thu tiền.

    Một mức lưu hành có hiệu lực tới lần thay đổi kế tiếp, kể cả ngày nghỉ.
    Quy đổi cổ tức cổ phiếu, thưởng và tách trên phần trước ngày hưởng quyền.
    """
    history = {r["date"]: num(r["shares"]) for r in rows(bundle / "shares_history.csv")
               if r["date"] and r["date"] <= day}
    if not history:
        return {}
    free = {}
    for r in rows(bundle / "share_issues.csv"):
        ex = r.get("exright_date")
        if (r.get("issue_status") != "D" or (r.get("public_date") or day) > day or not ex or ex > day
                or (r.get("method") or "").upper() not in ("DIV", "BONUS", "SPLIT")):
            continue
        free.setdefault(ex, set()).add((r["method"].upper(), num(r.get("exercise_ratio"))))
    points = {}
    for date, shares in sorted(history.items()):
        if not shares or shares <= 0:
            continue
        ratios = [rate for ex, group in free.items() if ex > date for _, rate in group]
        if any(rate is None or rate <= 0 for rate in ratios):
            continue
        scale = math.prod(1 + sum(rate for _, rate in group) for ex, group in free.items() if ex > date)
        points[dt.date.fromisoformat(date)] = shares * scale
    result = {}
    for year in sorted({d.year for d in points if d.year < int(day[:4])}):
        start, end = dt.date(year, 1, 1), dt.date(year + 1, 1, 1)
        prior = max((d for d in points if d <= start), default=None)
        if not prior:
            continue
        dates = [start] + [d for d in points if start < d < end] + [end]
        # Không kéo số dư qua tháng bị mất dữ liệu hay năm chưa đủ phiên.
        if (start - prior).days > 31 or any((b-a).days > 31 for a, b in zip(dates, dates[1:])):
            continue
        weighted = sum((b-a).days * points[prior if a == start else a] for a, b in zip(dates, dates[1:]))
        result[str(year)] = dict(eps=weighted / (end-start).days, bvps=points[dates[-2]])
    return result


def annual_dividends(bundle, day):
    """Các đợt tiền đã chốt quyền theo niên độ, trước quy đổi cổ phiếu."""
    payments = {}
    for r in rows(bundle / "dividends.csv"):
        ex, year = r.get("ex_right_date"), r.get("source_year")
        if (r.get("public_date") or day) > day or not ex or ex > day or not year or not year.isdigit():
            continue
        amount = num(r.get("value_per_share"))
        if amount is None or amount < 0:
            continue
        payments[year + "A", ex, r.get("duration"), amount] = r
    return payments


def dividends(bundle, series, events, day, *, nominal=None):
    """Tách số tiền danh nghĩa với chuỗi đã quy về số cổ phiếu hiện tại."""
    raw, current, paid = {}, {}, set()
    for (year, ex, _, amount), r in annual_dividends(bundle, day).items():
        if r.get("payment_date") and r["payment_date"] <= day:
            paid.add(year)
        raw[year] = raw.get(year, 0) + amount
        # Cổ tức cùng ngày chốt quyền tính trên số cổ phiếu trước đợt phát hành.
        adj = math.prod(1 + sum(i["ratio"] for i in e["issues"] if i["method"] in ("div", "bonus", "split"))
                        if "issues" in e else e["share_factor"] for e in events if e["date"] >= ex)
        base = current.get(year, 0)
        current[year] = base + amount / adj if base is not None and adj else None
    if nominal is not None:
        nominal.update(raw)
    out = dict(series)
    # Bổ sung năm đã chốt từ các đợt thực trả, không suy ra số 0 khi thiếu dữ liệu.
    years = {f"{int(day[:4]) - lag}A" for lag in range(1, 5)}
    for year, amount in current.items():
        if year in years and (num(out.get(year)) in (None, 0) or num(out.get(year)) == raw[year]) and (
                year < max(raw) or year in paid):
            out[year] = amount
    for year, value in series.items():
        if not num(value):
            continue
        # Một số lượt cũ dùng lại mức tiền năm trước mà chưa quy đổi. Chỉ sửa khi đối chiếu khớp.
        matches = [y for y in raw if y == year] if year.endswith("A") else sorted(raw, reverse=True)[:1]
        for y in matches:
            if current[y] is not None and math.isclose(value, current[y], abs_tol=0.005):
                break
            if math.isclose(value, raw[y], abs_tol=0.005):
                out[year] = current[y]
                break
    return out


def weights(day):
    """Cùng cửa sổ bốn quý trọn với quick_model_tools.valuation_tool.window."""
    end = horizon(day)
    q = (end.month - 1) // 3
    if end.month % 3 == 0 and end.day == calendar.monthrange(end.year, end.month)[1]:
        q += 1
    return {f"{y}F": w for y, w in ((end.year - 1, 1 - q / 4), (end.year, q / 4)) if w}


def forward(series, w):
    if all(num(series.get(k)) is not None for k in w):
        return sum(num(series[k]) * v for k, v in w.items())
    return None


def per_share(series, shares):
    # LNST và vốn chủ tính theo tỷ, số cổ phiếu theo triệu. Mẫu số đã gồm cổ phiếu thưởng.
    return {k: num(v) * 1000 / shares if shares and num(v) is not None else None for k, v in series.items()}


def von_gop_moi(market, reports, period, cfg=None):
    """Đối chiếu từng phiên cùng RTD3 với kỳ FIIN. Vốn điều lệ L1 quyết định khi nào dừng cộng."""
    rule = (CFG if cfg is None else cfg)["von_gop_moi"]
    if not rule["bat"]:
        return {}
    missing = dict(code="VON_FIIN_LECH_BCTC", text="Thiếu dữ liệu đối chiếu vốn góp mới sau quý báo cáo.")
    review = dict(code="VON_FIIN_LECH_BCTC", text="Cần kiểm tra chênh lệch vốn chủ giữa FiinGroup và báo cáo quý.")
    n, eq, price = (num(market.get(k)) for k in ("shares_outstanding", "equity_fiin_bn", "price"))
    day = market.get("ratio_date")
    if not re.fullmatch(r"\d{4}Q[1-4]", period or "") or market.get("price_date", day) != day:
        return missing
    books = {r["period"]: r for r in reports}
    dates = market.get("bs_public_dates") or {}

    def available(key, date):
        row = books.get(key, {})
        start = row.get("available_date") or dates.get(key)
        return row if not start or start <= date else {}

    charter = num(available(period, day).get("charter_capital")) if day else None
    if None in (charter, n, eq, price) or min(charter, n, price) <= 0:
        return missing
    par = rule["menh_gia"]
    if charter * 1e9 / par >= n * (1 - rule["dung_sai_co_phieu"]):
        return review

    # Lịch sử trong bundle xếp mới nhất trước, dừng ngay khi RTD3 thay đổi.
    history = market.get("equity_fiin_history") or []
    status = missing
    current_gap = None
    for date, q, value, px in history:
        if not date or date > day or not re.fullmatch(r"\d{4}Q[1-5]", q or ""):
            continue
        if date == day:
            value, px = eq, price
        if value is None or not px or px <= 0:
            continue
        # Kỳ 5 là báo cáo năm. Ưu tiên số năm nếu đã có, sau đó đến quý IV cùng ngày chốt.
        if q.endswith("Q5"):
            row = available(q[:4], date) or available(q[:4] + "Q4", date)
        else:
            row = available(q, date)
        gross, mi, capital = (num(row.get(k)) for k in ("equity_total", "minority_bs", "charter_capital"))
        if None in (gross, mi, capital) or capital <= 0:
            continue
        status = review
        book = gross - mi
        extra = n - capital * 1e9 / par
        amount = round(value - book, 6)
        if date == day:
            current_gap = amount
            # Khi chuyển kỳ, FIIN đôi lúc vẫn trả vốn chưa tăng của quý trước (SHB).
            if amount < 0:
                y, quarter = int(q[:4]), min(4, int(q[-1]))
                prior = available(f"{y}Q{quarter-1}" if quarter > 1 else f"{y-1}Q4", date)
                total, minority = num(prior.get("equity_total")), num(prior.get("minority_bs"))
                if (num(prior.get("charter_capital")) == capital and None not in (total, minority)
                        and round(total - minority - value, 6) == 0):
                    current_gap = 0
        elif capital != charter or current_gap not in (None, 0, amount):
            # Không chuyển nguyên khoản cũ khi L1 đã ghi nhận một phần vốn.
            continue
        if book <= 0 or extra <= 0 or amount <= book * rule["nguong_von"]:
            continue
        if not rule["gia_toi_thieu"] <= amount * 1e9 / extra <= px * rule["gia_toi_da_tren_thi_gia"]:
            continue
        formatted = vn(amount, 2).rstrip("0").rstrip(",")
        return dict(code="VON_GOP_MOI", amount_bn=amount, period=period, confirmed=date,
                    text=f"Vốn chủ đã cộng {formatted} tỷ đồng vốn góp mới sau quý {period[-1]}/{period[:4]}.")
    return status


def forecast_equity(fields, npat, shares, dps, capital=0):
    """Chỉ hoàn nhập chênh lệch cổ tức khi đối chiếu được đủ cầu nối vốn của năm dự phóng."""
    equity = dict(fields.get("f2.fin.bs.equity_parent") or {})
    if capital:
        equity = {k: num(v) + capital if k.endswith("F") and num(v) is not None else v for k, v in equity.items()}
    original = fields.get("f2.fin.dps") or {}
    changes, roe = {}, {}
    for k, profit in npat.items():
        year = int(k[:4]) - 1
        prior = f"{year}F" if f"{year}F" in npat else f"{year}A"
        opening, closing = num(equity.get(prior)), num(equity.get(k))
        roe[k] = None
        if None in (opening, closing, profit):
            continue
        paid, current = num(original.get(k)), num(dps.get(k))
        if prior in npat and shares and None not in (paid, current) and paid != current:
            implied = (opening + profit - closing) * 1000 / shares
            if math.isclose(implied, paid, abs_tol=.01):
                changes[k] = (paid - current) * shares / 1000
                closing += changes[k]
                equity[k] = closing
        if opening + closing > 0:
            roe[k] = 200 * profit / (opening + closing)
    return equity, roe, changes


def historical_roe(bundle, year):
    """ROE mẹ dùng bình quân vốn chủ đầu và cuối năm. Cần đúng năm kỳ liền nhau."""
    annual = {int(r["period"]): r for r in rows(bundle / "fundamentals_annual.csv") if r["period"].isdigit()}
    equity = {}
    out = {}
    for y in range(year - 6, year):
        r = annual.get(y, {})
        total, minority, profit = (num(r.get(k)) for k in ("equity_total", "minority_bs", "npat_parent"))
        if total is None or minority is None:
            continue
        equity[y] = total - minority
        if profit is not None and y - 1 in equity and equity[y] + equity[y - 1] > 0:
            out[str(y)] = 200 * profit / (equity[y] + equity[y - 1])
    return out


def one_offs(bundle, quarters, review, notes):
    """Dấu hiệu cần kiểm tra khác với số tiền được phép loại khỏi lợi nhuận."""
    flagged = []
    other = next((r for r in rows(bundle / "statements/is.csv")
                  if r["path"].endswith(".other_incomes")), {})
    for r in quarters:
        period, pbt = r["period"], num(r.get("pbt"))
        for key, name in (("fin_income", "Doanh thu tài chính"), ("other_income", "Thu nhập khác"),
                          ("disposal_gain", "Lãi thanh lý")):
            amount = num(r.get(key))
            source = "fundamentals_quarterly.csv"
            if key == "other_income" and amount is None:
                amount = num(other.get(period))
                source = "statements/is.csv"
            if amount is not None and pbt is not None and amount > LIMIT["one_off"] * abs(pbt):
                flagged.append(dict(period=period, item=name, amount_bn=None, income_bn=amount, pbt_bn=pbt,
                                    source=source, uncertain=True))
    verified = review.get("da_xac_minh") or review.get("khoan") or []
    for r in [*verified, *notes]:
        text = r.get("text") or r.get("ban_chat_rut_gon") or r.get("description") or ""
        word = re.search(r"chuyển nhượng|thanh lý|hoàn nhập|đánh giá lại", text, re.I)
        if not word and r not in verified:
            continue
        period = r.get("period") or r.get("quarter")
        if period:
            period = re.sub(r"^Q([1-4])/(\d{4})$", r"\2Q\1", period)
        amount = num(r.get("amount_bn", r.get("amount")))
        item = r.get("ban_chat_rut_gon") or (word.group() if word else "Khoản đã rà soát")
        source = r.get("source") or r.get("nguon_url") or "ra_soat.khoan"
        flagged.append(dict(period=period, item=item, amount_bn=amount, source=source,
                            uncertain=amount is None and num(r.get("npat_bn")) is None, npat_bn=num(r.get("npat_bn"))))
    return flagged


def earnings(bundle, fields, data, shares, npat, w, day):
    pub = {r["year"] + "Q" + r["quarter"]: r["public_date"] for r in rows(bundle / "bctc_cong_bo.csv")}
    quarters = []
    for r in rows(bundle / "fundamentals_quarterly.csv"):
        period = r["period"]
        if not re.fullmatch(r"\d{4}Q[1-4]", period):
            continue
        y, month = int(period[:4]), int(period[-1]) * 3
        end = dt.date(y, month, calendar.monthrange(y, month)[1]).isoformat()
        if end <= day and (not pub or "0" < pub.get(period, "") <= day):
            quarters.append(r)
    history_rows = sorted(quarters, key=lambda r: r["period"])
    quarters = history_rows[-4:]
    last = {r["period"]: num(r.get("npat_parent")) for r in quarters[-4:]}
    ordinals = [4 * int(k[:4]) + int(k[-1]) for k in last]
    complete = len(last) == 4 and ordinals[-1] - ordinals[0] == 3 and None not in last.values()
    reported = sum(last.values()) if complete else None
    notes = []
    supplied = data.get("notes") or []
    for r in (supplied if isinstance(supplied, list) else [supplied]) + rows(bundle / "notes.csv"):
        if isinstance(r, str):
            r = dict(text=r, source="notes")
        if isinstance(r, dict) and (r.get("published_date") or r.get("public_date") or day) <= day:
            notes.append({"source": "notes.csv", **r})
    flags = one_offs(bundle, quarters, data.get("ra_soat") or {}, notes)
    from lib import a3
    loans = {r["path"]: r for r in rows(bundle / "statements/bs.csv") if r["path"] in a3.CHO_VAY}
    regular = a3._thuong_xuyen(history_rows, loans, a3.SO_QUY_SUAT_THU)
    verified = {r["ky"]: r["nguon_url"] for r in a3.da_xac_minh(data, "thuong_xuyen")
                if r["dong"] == "financial_income"}
    deals = {(r["period"], r["income_item"]): r
             for r in rows(Path(__file__).resolve().parents[2] / "references/giao-dich-bat-thuong.csv")
             if r["ticker"] == data["ticker"]}
    for entry in flags:
        period = entry["period"]
        entry["in_ltm"] = period in last
        # F6 chỉ xác định tên giao dịch. Doanh thu tài chính không phải lãi chuyển nhượng.
        if deal := deals.get((period, entry["item"])):
            entry.update(item=deal["item"], item_source=deal["source"], income_item=entry["item"])
        if entry["item"] == "Doanh thu tài chính" and (period in verified or period in regular):
            entry.update(uncertain=False, recurring=True, check_source=verified.get(period) or
                         "Suất thu trên tiền, đầu tư và cho vay so với bốn quý trước theo A3.")

    eps = per_share(npat, shares)
    model = {k: num(v) for k, v in (fields.get("f2.fin.ratio.eps_core") or {}).items() if num(v) is not None}
    core = {k: model.get(k, v) for k, v in eps.items()}
    # Khoản đã loại trong mô hình chỉ được trừ một lần. Ước tính số sau thuế theo EPS làm tròn.
    net = {}
    for k in core:
        if k in model and shares and core[k] is not None and eps[k] is not None:
            net[k] = npat[k] - core[k] * shares / 1000
    for r in flags:
        period = r["period"] or ""
        key = period[:4] + "F"
        if r.get("npat_bn") is not None and key in core and key not in model and shares and core[key] is not None:
            core[key] -= r["npat_bn"] * 1000 / shares
            net[key] = net.get(key, 0) + r["npat_bn"]
    for key, amount in net.items():
        signals = [r for r in flags if (r["period"] or "").startswith(key[:4])]
        if signals and len({r["period"] for r in signals}) == 1 and key in model:
            signals[0]["estimated_npat_bn"] = amount
            signals[0]["estimate_source"] = "LNST mẹ trừ EPS lõi đã làm tròn nhân số cổ phiếu"
    in_scope = [r for r in flags if not r.get("recurring") and (r["period"] in last or not r["period"])]
    # Không gắn nhãn lõi cho số báo cáo nếu chưa tách được khoản nghi vấn trong năm đó.
    for r in in_scope:
        key = (r["period"] or "")[:4] + "F"
        if key in core and key not in net and r.get("npat_bn") is None:
            core[key] = None
    def unresolved_flag(r):
        if not r["period"] or r["uncertain"]:
            return True
        # Khoản đã xác minh trước năm dự phóng không mặc nhiên lặp lại.
        year = r["period"][:4] + "F"
        return year in npat and year not in net and r.get("npat_bn") is None

    uncertain = any(unresolved_flag(r) for r in in_scope)
    # Không áp toàn bộ chênh lệch của năm dự phóng lên bốn quý thực hiện.
    # Chỉ ước tính khi quy được khoản của mô hình về một quý duy nhất thuộc cửa sổ.
    adjustments = {}
    unresolved = any(not r["period"] for r in in_scope)
    for period in last:
        signals = [r for r in in_scope if r["period"] == period]
        if not signals:
            continue
        explicit = [r["npat_bn"] for r in signals if r.get("npat_bn") is not None]
        if explicit:
            adjustments[period] = sum(explicit)
        elif any(r.get("estimated_npat_bn") is not None for r in signals):
            adjustments[period] = next(r["estimated_npat_bn"] for r in signals if r.get("estimated_npat_bn") is not None)
        else:
            unresolved = True
    if any(k[:4] in {q[:4] for q in last} and not any(q.startswith(k[:4]) for q in adjustments) for k in net):
        unresolved = True
    ltm = reported - sum(adjustments.values()) if reported is not None and not unresolved else None
    return dict(npat_reported_ltm=reported, npat_core_ltm=ltm, quarters=last, eps_core_fwd12m=forward(core, w),
                eps_core=core, npat_core={k: v * shares / 1000 if shares and v is not None else None for k, v in core.items()},
                adjustments_npat_bn=net, ltm_adjustments_bn=adjustments, one_offs=flags, uncertain=uncertain or reported is None,
                one_offs_checked=bool(quarters), check_reason="Đối chiếu từng quý với LNTT, thuyết minh sẵn có và EPS lõi của mô hình.",
                source="fundamentals_quarterly.csv, f2.fin.is.npat_parent, f2.fin.ratio.eps_core (làm tròn đồng)")


def peers(bundle, ticker, day, sector):
    """peers.csv do bundle chọn cùng ICB cấp 4. Loại chính mã đang định giá."""
    result = {}
    for r in rows(bundle / "peers.csv"):
        code, cap, pe = r.get("ticker"), num(r.get("market_cap_bn") or r.get("mcap_bn")), num(r.get("pe"))
        if (not code or code == ticker or (r.get("icb_code") or sector) != sector or
                (r.get("as_of") or day) > day or (r.get("ratio_date") or day) > day):
            continue
        if cap and cap > LIMIT["peer_cap_bn"] and pe and 0 < pe < LIMIT["max_pe"]:
            result[code] = dict(cap_bn=cap, pe=pe)
    return result


def justified(roe, coe, g):
    if None not in (roe, coe, g) and min(roe, coe) > g:
        return (roe - g) / (coe - g)
    return None


def reported_book(bundle, earn, market, day):
    """Đồng/cp theo vốn mẹ cuối quý, cộng tiền phát hành đã thu sau ngày khóa sổ."""
    period = max(earn["quarters"], default="")
    row = next((r for r in rows(bundle / "fundamentals_quarterly.csv") if r["period"] == period), {})
    total, minority = num(row.get("equity_total")), num(row.get("minority_bs"))
    count = num(market.get("shares_outstanding"))
    if None in (total, minority) or total <= minority or not count or count <= 0:
        return {}
    month = int(period[-1])*3
    end = dt.date(int(period[:4]), month, calendar.monthrange(int(period[:4]), month)[1]).isoformat()
    proceeds = 0
    for r in rows(bundle / "share_issues.csv"):
        if (r.get("issue_status") == "D" and end < r.get("issue_date", "") <= day
                and r.get("method") in ("Rights", "RIGHT", "RI", "EMPL", "PP")):
            size, price = num(r.get("issue_volume")), num(r.get("issue_price"))
            if None in (size, price):
                return {}
            proceeds += size * price / 1e9
    return dict(period=period, equity_bn=total-minority, proceeds_bn=proceeds,
                reported_bvps=(total-minority+proceeds)*1e9/count)


def peer_books(bundle, ticker, day, sector):
    result = {}
    for r in rows(bundle / "peers.csv"):
        code, cap, pb = r.get("ticker"), num(r.get("market_cap_bn") or r.get("mcap_bn")), num(r.get("pb"))
        if (code and code != ticker and (r.get("icb_code") or sector) == sector and
                (r.get("as_of") or day) <= day and (r.get("ratio_date") or day) <= day
                and cap and cap > LIMIT["peer_cap_bn"] and pb and pb > 0):
            result[code] = pb
    return result


def sector_bounds(params, book):
    """Khoảng của ngành trên vốn dự phóng. Không trả hai lần cho tăng vốn ở đầu trên."""
    low, high = params.get("pb_p05"), params.get("pb_p95")
    if not low or not high or not book or book <= 0:
        return None, None
    # Dự án chưa có RNAV, không nâng doanh nghiệp sinh lời dưới chi phí vốn
    # lên ngang ngành. Chiết giảm theo phần chi phí vốn mà ROE bền vững bù được.
    roe = params.get("roe")
    if params["icb"] == "8633" and roe and 0 < roe < params["coe"]:
        ratio = roe / params["coe"]
        params["roe_discount"] = ratio
        low, high = low * ratio, high * ratio
    if params.get("reported_bvps"):
        high = min(high, high * params["reported_bvps"] / book)
    return low, max(low, high)


def valuation(bundle, ticker, day, sector, fields, forecast, earn, market, *, scope_changed=False):
    """F3. Phân biệt P/B Gordon, giá trị đối chiếu và bội số cuối cùng."""
    fy = sorted(forecast["npat"])
    hist = historical_roe(bundle, int(day[:4]))
    middle = median(hist.values()) if len(hist) == 5 else None
    roes = forecast["roe_pct"]
    projected = forward(roes, forecast["weights"])
    sustainable = None
    if middle is not None and forecast["has_2y"] and len(fy) == 2 and all(roes.get(k) is not None for k in fy):
        sustainable = mean([middle, roes[fy[0]], roes[fy[1]]]) / 100
    capm = CFG["capm"]
    sector_params = CFG["sectors"].get(sector, {}) if day >= capm["as_of"] else {}
    g = sector_params.get("g")
    coe = capm["rf"] + sector_params["beta"] * capm["erp_vn"] if sector_params else None
    book = forward(forecast["bvps"], forecast["weights"])
    eps = earn["eps_core_fwd12m"]
    gap = abs(projected - middle) if None not in (projected, middle) else None
    params = dict(icb=sector, **sector_params, roe=sustainable, roe_history_pct=hist, median_pct=middle,
                  projected_pct=projected, roe_gap_pp=gap, history_eligible=gap is not None and gap <= LIMIT["roe_gap_pp"],
                  rf=capm["rf"], erp=capm["erp_vn"], **reported_book(bundle, earn, market, day))
    latest = params.get("reported_bvps")
    roe = sustainable
    if not forecast["has_2y"] and middle is not None:
        roe = middle / 100
        params.update(reference_only=True, reference_roe=roe)
    if not forecast["has_2y"] or sector == "8633":
        # Thiếu RNAV, không cộng trước phần tăng vốn từ các dự án chưa bàn giao.
        book = latest
    raw = justified(roe, coe, g)
    low, high = sector_bounds(params, book)
    pb = min(high, max(low, raw)) if low and raw else raw
    group = peer_books(bundle, ticker, day, sector)
    peer_pb = median(group.values()) if group else None
    peer_value = peer_pb * latest if peer_pb and latest else None
    params.update(pb=raw, pb_bounded=pb, pb_low=low, pb_high=high, bvps=book,
                  pb_peers=group, pb_peer_median=peer_pb)
    # F3 so sánh với Gordon gốc. Biên ngành không phải một cách định giá.
    reference = raw * book if raw and book and book > 0 else None
    limit = LIMIT["cross_check"] + 1e-12
    ordinary = sector not in ("8355", "8777", "8633")
    fallback = ""
    if ordinary:
        sample = peers(bundle, ticker, day, sector)
        pe = median(x["pe"] for x in sample.values()) if sample else None
        current = num(market.get("pe"))
        circular = bool(pe and current and abs(pe - current) <= abs(current) * LIMIT["circular"] + 1e-12)
        params.update(peers=sample, peer_median=pe, circular=circular)
        if not eps or eps <= 0 or (earn.get("uncertain") and not earn.get("adjustments_npat_bn")):
            fallback = "Thiếu EPS lõi dương đủ căn cứ."
        elif not pe:
            fallback = "Thiếu nhóm so sánh P/E."
        elif circular:
            fallback = "P/E nhóm trùng mức hiện tại."
        if fallback:
            params["pe_unavailable"] = fallback
    use_pe = ordinary and not fallback
    if use_pe:
        method, kind, base, primary = "PE", "peer", eps, pe * eps
    else:
        method, kind, base, primary = "PB_ROE", "justified", book, reference
    pb_diff = abs(primary / reference - 1) if use_pe and primary and reference else None
    # Nếu cả hai cùng ra ngoài biên, cần thêm giá độc lập trên vốn đã công bố.
    # Khi lệch trên 30%, ưu tiên xử lý trực tiếp cặp P/E và Gordon.
    outside = bool(latest and low and primary and reference and (
        max(primary, reference) < params["pb_p05"] * latest or
        min(primary, reference) > params["pb_p95"] * latest))
    check_peer = not use_pe or (outside and pb_diff <= limit and peer_value is not None)
    other = peer_value if check_peer else reference
    second_method = "peer_pb" if check_peer else "justified"
    # Chỉ đối chiếu lịch sử dự án trên phạm vi ổn định và cổ phiếu đủ tự do chuyển nhượng.
    if (params.get("roe_discount") and not scope_changed and not (fields.get("f2.q.analysis") or {}).get("doi_pham_vi")
            and (free_float_pct(market) or 0) >= LIMIT["free_float_pct"]
            and projected and projected > 0 and middle and middle > 0):
        prices = [num(r["pb"]) for r in rows(bundle / "valuation_history.csv")
                  if str(int(day[:4])-5)+day[4:] < r["date"] <= day and (num(r.get("pb")) or 0) > 0]
        if len(prices) >= 5 * 200:
            scale = 1 if params["history_eligible"] else projected / middle
            params.update(history_pb=median(prices), history_scale=scale, history_count=len(prices))
            other = params["history_pb"] * scale * book
            second_method = "hist_adj"
    diff = abs(primary / other - 1) if primary and other else None
    raw_gap = diff if not use_pe else None
    large = diff is not None and diff > limit
    blend = large and (not params.get("roe_discount") or second_method == "hist_adj")
    fair = mean([primary, other]) if blend else primary
    if blend:
        kind = "hist_adj" if second_method == "hist_adj" else "peer"
    mult = fair / base if fair and base else None
    if use_pe and not blend:
        mult = pe
    before_bounds = fair
    # Chỉ chặn P/B thiếu xác nhận. Không ép kết quả bình quân hay hai cách
    # đã nhất trí về sàn/trần của ngành.
    unconfirmed = large or diff is None or params.get("reference_only") or fallback
    if mult and low and not use_pe and not blend and unconfirmed:
        mult = min(high, max(low, mult))
    if mult:
        fair = base * mult
    current = num(market.get("pe" if use_pe else "pb"))
    circular_final = bool(kind != "justified" and mult and current and
                          abs(mult / current - 1) <= LIMIT["circular"] + 1e-12)
    if circular_final:
        # Không được đổi bội số một lượng tùy ý để vượt ngưỡng 1%.
        fair = mult = None
    downgrade = bool(fallback or circular_final or diff is None or large and not blend or not low)
    text = fallback + " Dùng P/B theo ROE. " if fallback else ""
    if use_pe:
        text += (f"Trung vị P/E của {len(sample)} mã cùng ngành là {vn(pe, 3)} lần. "
                 f"EPS lõi 12 tháng tới {vn(eps, 0)} đồng cho {vn(primary, 0)} đồng. ")
    if reference:
        name = "ROE bền vững" if sustainable is not None else "ROE trung vị 5 năm"
        text += (f"{name} {vn(100*roe)}%, COE {vn(100*coe)}%, g {vn(100*g)}% cho P/B {vn(raw, 3)} lần "
                 f"trên BVPS {vn(book, 0)} đồng, tương ứng {vn(reference, 0)} đồng.")
    else:
        text += "Chưa đủ cơ sở xác định P/B hợp lý dương."
    if second_method == "hist_adj":
        text += f" P/B lịch sử {vn(params['history_pb'])} lần nhân hệ số ROE {vn(scale)} cho {vn(other, 0)} đồng."
    elif check_peer and other:
        if use_pe:
            text += f" Hai giá trị lệch {vn(pb_diff*100, 1)}% nhưng cùng ngoài biên ngành."
        text += f" P/B nhóm {vn(peer_pb, 3)} lần trên BVPS {vn(latest, 0)} đồng cho {vn(other, 0)} đồng."
    if diff is not None:
        pair = "Giá theo P/E và P/B nhóm lệch" if use_pe and check_peer else "Lệch"
        text += f" {pair} {vn(diff*100, 1)}%."
    else:
        text += " Thiếu giá trị đối chiếu."
    if blend:
        text += f" Bình quân {vn(before_bounds, 0)} đồng."
    elif fair and abs(fair-before_bounds) > .01:
        text += f" Áp biên ngành {vn(low, 3)}–{vn(high, 3)} lần."
    if circular_final:
        text += " Bội số trùng mức hiện tại, chưa đủ cơ sở định giá."
    elif fair:
        text += f" {'P/E' if use_pe else 'P/B'} áp dụng {vn(mult, 3)} lần"
        text += f", tương ứng {vn(fair, 0)} đồng." if abs(fair-before_bounds) > .01 else "."
    if downgrade:
        text += " Hạ độ tin cậy."
    return dict(method=method, target_multiple=mult, current_multiple=current,
                multiple_basis=dict(type=kind, params=params, text=text), fundamental_value=fair,
                base_value=base, base_name="EPS lõi 12 tháng tới" if use_pe else
                "BVPS cuối quý sau quyền" if params.get("proceeds_bn") else
                "BVPS cuối quý" if book == latest else "BVPS 12 tháng tới",
                cross_check=dict(pb_value=reference, primary_value=primary, second_value=other,
                                 second_method=second_method, raw_gap_pct=raw_gap*100 if raw_gap is not None else None,
                                 gap_pct=diff * 100 if diff is not None else None, averaged=blend,
                                 before_bounds=before_bounds, circular=circular_final,
                                 pb_gap_pct=pb_diff * 100 if pb_diff is not None else None, downgrade=downgrade))


def roe_comparison(bundle, day, earn):
    """So sánh ROE bốn quý với trung vị năm, cùng dùng vốn chủ của cổ đông công ty mẹ."""
    history = historical_roe(bundle, int(day[:4]))
    last = max(earn["quarters"], default="")
    net = earn["npat_reported_ltm"]
    if not last or net is None or len(history) != 5:
        return {}
    periods = {last, str(int(last[:4]) - 1) + last[4:]}
    equity = []
    for row in rows(bundle / "fundamentals_quarterly.csv"):
        if row["period"] in periods:
            total, minority = num(row.get("equity_total")), num(row.get("minority_bs"))
            if None not in (total, minority):
                equity.append(total - minority)
    if len(equity) != 2 or sum(equity) <= 0:
        return {}
    return dict(roe_ttm_pct=200 * net / sum(equity), median_pct=median(history.values()))


def scope_peers(bundle, ticker, day, sector, method):
    """Rổ định giá theo F3, loại các bên liên quan như ở bảng so sánh."""
    from lib.bundle import related_peers
    units = read_json(bundle / "ownership.json").get("gbq_subsidiaries", {}).get("units") or []
    excluded = related_peers(ticker, units, day)
    if method == "PE":
        values = {k: r["pe"] for k, r in peers(bundle, ticker, day, sector).items()}
    else:
        values = peer_books(bundle, ticker, day, sector)
    return {k: x for k, x in values.items() if k not in excluded}


def listed_stakes(units, ticker, day):
    """FIIN ghi tỷ lệ trực tiếp theo điểm phần trăm. Bản thoái vốn mới nhất thay thế bản cũ."""
    latest = {}
    for r in units:
        code, stamp = r.get("ticker"), r.get("public_date") or ""
        try:
            date = dt.date.fromisoformat(stamp)
        except (ValueError, TypeError):
            continue
        if (code and code != ticker and re.fullmatch(r"[A-Z0-9]{3}", code)
                and date.year not in (1753, 1900, 1953) and stamp <= day and stamp > latest.get(code, {}).get("public_date", "")):
            latest[code] = r
    return {k: r for k, r in sorted(latest.items()) if num(r.get("pct")) != 0}


def replay_before_g128(rule):
    """Phát lại phiên bản lưu có phương pháp F3 cũ. Cấu hình v2 chạy mới vẫn qua chốt chặn."""
    return os.environ.get("RT_F2_REPLAY") == "v2" and rule.get("dinh_gia", "v2") == "v2"


def peer_guard(bundle, ticker, day, sector, market, v):
    """Phân vị 90 nội suy tuyến tính. Chỉ xét phương án thay thế, trước khi làm tròn để in."""
    price, fair = num(market.get("price")), num(v.get("fundamental_value"))
    basis = v["multiple_basis"]
    fallback = basis.get("type") == "peer" or basis.get("params", {}).get("pe_unavailable")
    if (not fallback or not price or price <= 0 or not fair or abs(fair - price) <= price * .5
            or market.get("ratio_date", day) != day):
        return {}
    return extreme_multiples(bundle, ticker, day, sector, market)


def extreme_multiples(bundle, ticker, day, sector, market):
    result = {}
    for method in ("PB", "PE"):
        current = num(market.get(method.lower()))
        values = sorted(scope_peers(bundle, ticker, day, sector, method).values())
        if values and current:
            i, fraction = divmod((len(values) - 1) * 9, 10)
            p90 = values[i] + (values[min(i + 1, len(values) - 1)] - values[i]) * fraction / 10
            if current > p90:
                result[method] = dict(current=current, p90=p90, n=len(values))
    return result


def sotp_queries(ticker, day, stakes):
    """Chỉ SELECT. Không coi báo cáo không rõ phạm vi là báo cáo riêng."""
    if not stakes or not all(re.fullmatch("[A-Z0-9]{3}", s) for s in [ticker, *stakes]):
        return {}
    day = dt.date.fromisoformat(day).isoformat()
    codes = ", ".join(f"'{code}'" for code in stakes)
    return {
        "market": f"""SELECT TICKER ticker, DATE(TRADING_DATE) ratio_date, RTD11 / 1e9 market_cap_bn
FROM `data-prod-cura.FIIN.RATIO_TTM_DAILY` r
WHERE TICKER IN ({codes}) AND DATE(TRADING_DATE) = '{day}'
AND COALESCE(JSON_VALUE(TO_JSON_STRING(r), '$.STATUS'), '1') = '1'
QUALIFY ROW_NUMBER() OVER (PARTITION BY TICKER ORDER BY UPDATE_DATE DESC) = 1""",
        "parent": f"""SELECT TICKER ticker, DATE(END_DATE) end_date, DATE(PUBLIC_DATE) public_date,
BSA53 / 1e9 BSA53, BSA54 / 1e9 BSA54, BSA56 / 1e9 BSA56, BSA71 / 1e9 BSA71, BSA2 / 1e9 BSA2
FROM `data-prod-cura.FIIN.BALANCE_SHEET` b
WHERE TICKER = '{ticker}' AND STATUS = 1 AND DATE(END_DATE) <= DATE(PUBLIC_DATE)
AND DATE(PUBLIC_DATE) <= '{day}' AND DATE(UPDATE_DATE) <= '{day}'
AND LOWER(JSON_VALUE(TO_JSON_STRING(b), '$.IS_CONSOLIDATED')) IN ('false', '0')
ORDER BY END_DATE DESC, UPDATE_DATE DESC, BALANCE_SHEET_ID DESC LIMIT 1""",
        "books": f"""SELECT TICKER ticker, DATE(END_DATE) end_date, DATE(PUBLIC_DATE) public_date,
(BSA78 - BSA210) / 1e9 equity_bn
FROM `data-prod-cura.FIIN.BALANCE_SHEET` b
WHERE TICKER IN ('{ticker}', {codes}) AND STATUS = 1 AND DATE(END_DATE) <= DATE(PUBLIC_DATE)
AND DATE(PUBLIC_DATE) <= '{day}' AND DATE(UPDATE_DATE) <= '{day}'
AND LOWER(JSON_VALUE(TO_JSON_STRING(b), '$.IS_CONSOLIDATED')) IN ('true', '1')
QUALIFY ROW_NUMBER() OVER (PARTITION BY TICKER, END_DATE ORDER BY UPDATE_DATE DESC, BALANCE_SHEET_ID DESC) = 1""",
    }


def parent_book(parent, ticker, day, stakes, books=()):
    """Bảng cân đối riêng, đơn vị tỷ đồng. Loại đúng giá ghi sổ của các khoản sẽ thay bằng thị giá."""
    end, public = parent.get("end_date"), parent.get("public_date")
    if (parent.get("ticker") != ticker or parent.get("consolidated") is not False
            or not end or not public or not end <= public <= day):
        return {}
    amounts = {k: num(parent.get(k)) for k in ("BSA53", "BSA54", "BSA56", "BSA71", "BSA2")}
    if any(x is None or x < 0 for x in amounts.values()):
        return {}
    assets, liabilities, short, long, cash = amounts.values()
    if assets <= 0 or short + long > liabilities or cash > assets:
        return {}
    result = dict(end_date=end, public_date=public, amounts=amounts, net_debt_bn=short + long - cash)
    book = parent.get("listed_book_bn") or {}
    if not book and stakes:
        # Khi không có sổ chi tiết, tách phần đã niêm yết theo vốn thuộc cổ đông mẹ cùng kỳ.
        # Vốn hợp nhất đã trừ nợ mẹ nên phải cộng lại để có giá trị trước nợ.
        equity = {r["ticker"]: num(r.get("equity_bn")) for r in books
                  if r.get("end_date") == end and end <= (r.get("public_date") or "") <= day}
        if all(equity.get(k) is not None for k in [ticker, *stakes]) and all(
                0 < (num(r.get("pct")) or 0) <= 100 and r["public_date"] <= end for r in stakes.values()):
            listed = {k: equity[k] * num(r["pct"]) / 100 for k, r in stakes.items()}
            residual = equity[ticker] - math.fsum(listed.values()) + result["net_debt_bn"]
            return dict(result, equity_bn=equity, listed_book_bn=listed, residual_bn=residual)
    if not stakes or set(book) != set(stakes) or any(num(x) is None or num(x) < 0 for x in book.values()):
        return result
    cost = math.fsum(num(x) for x in book.values())
    if cost > assets - cash:
        return result
    # Tách tiền và nợ vay ra trước, sau đó mới trừ nợ ròng một lần.
    return dict(result, listed_book_bn=book, residual_bn=assets - cash - cost - (liabilities - short - long))


def sotp_valuation(bundle, ticker, day, market, stakes, guard):
    """Tổng giá trị từng phần. Không ngoại suy phần thiếu và không dùng nợ hợp nhất thay nợ riêng."""
    source = read_json(bundle / "sotp.json")
    parent = parent_book(source.get("parent") or {}, ticker, day, stakes, source.get("books", []))
    caps = {}
    for r in [*rows(bundle / "peers.csv"), *source.get("market", [])]:
        cap = num(r.get("market_cap_bn") or r.get("mcap_bn"))
        if r.get("ratio_date") == day and r.get("as_of", day) == day and cap and cap > 0:
            caps[r["ticker"]] = cap
    parts, missing = [], []
    for code, unit in stakes.items():
        pct, cap = num(unit.get("pct")), caps.get(code)
        amount = cap * pct / 100 if pct and 0 < pct <= 100 and cap else None
        parts.append(dict(ticker=code, pct=pct, public_date=unit["public_date"], cap_bn=cap, value_bn=amount))
    if not stakes or any(not r["pct"] or not 0 < r["pct"] <= 100 for r in parts):
        missing.append("tỷ lệ sở hữu ở các doanh nghiệp niêm yết")
    if absent := [r["ticker"] for r in parts if not r["cap_bn"]]:
        missing.append("vốn hóa " + ", ".join(absent))
    if "net_debt_bn" not in parent:
        missing.append("nợ ròng riêng của công ty mẹ")
    if "residual_bn" not in parent:
        missing.append("giá trị sổ sách phần còn lại")
    shares = num(market.get("shares_outstanding"))
    if not shares or shares <= 0 or not shares.is_integer():
        missing.append("số cổ phiếu lưu hành")
    nav = fair = None
    if not missing:
        nav = math.fsum(r["value_bn"] for r in parts) + parent["residual_bn"] - parent["net_debt_bn"]
        if nav > 0:
            fair = round(nav * 1e9 / shares, 2)
        if not fair:
            missing.append("giá trị tài sản ròng dương")
    params = dict(method_id="sotp", source="FIIN.CORPORATE_SHARE_HOLDER, RATIO_TTM_DAILY, BALANCE_SHEET",
                  parts=parts, parent=parent, shares=shares, nav_bn=nav, discount_pct=0, missing=missing, guard=guard)
    return dict(method="SOTP", target_multiple=None, current_multiple=None, base_name="Giá trị tài sản ròng mỗi cổ phiếu",
                base_value=fair, fundamental_value=fair, cross_check=dict(downgrade=True),
                multiple_basis=dict(type="sotp", params=params, text=sotp_text(params, day)))


def sotp_text(params, day):
    """Ghi rõ ngày sở hữu, ngày vốn hóa và các phần chưa thể cộng trong Bảng 5."""
    parts, parent, shares = params["parts"], params["parent"], params["shares"]
    missing, nav = params["missing"], params["nav_bn"]
    details = []
    for r in parts:
        text = f"{r['ticker']} {vn(r['pct'])}%"
        if r["value_bn"] is not None:
            text += f" × {vn(r['cap_bn'], 1)} = {vn(r['value_bn'], 1)}"
        details.append(text)
    stamp = dt.date.fromisoformat(day).strftime("%d/%m/%Y")
    if parts:
        dates = sorted({dt.date.fromisoformat(r["public_date"]).strftime("%d/%m/%Y") for r in parts})
        by_date = len(dates) == 1
        if not by_date:
            details = [f"{s} ({r['public_date']})" for s, r in zip(details, parts)]
        title = "FIIN, sở hữu" + (" " + dates[0] if by_date else "") + f" × vốn hóa {stamp} (tỷ đồng)"
        details = [title + ". " + ". ".join(details)]
    if parent:
        details.append(f"BCTC riêng {parent['end_date']} (FIIN), nợ vay trừ tiền {vn(parent['net_debt_bn'], 1)} tỷ đồng")
        if "residual_bn" in parent:
            if "equity_bn" in parent:
                details.append("Vốn hợp nhất thuộc cổ đông mẹ theo FIIN trừ phần vốn sổ sách đã niêm yết, cộng lại nợ ròng mẹ")
            details.append(f"Phần còn lại trước nợ theo sổ sách {vn(parent['residual_bn'], 1)} tỷ đồng, đã loại các khoản trên")
    if shares and shares > 0:
        details.append(f"FIIN ngày {stamp} ghi nhận {vn(shares, 0)} cổ phiếu")
    if missing:
        details.append("Thiếu " + ", ".join(missing))
    else:
        details.append(f"Cộng các phần rồi trừ nợ ròng được {vn(nav, 1)} tỷ đồng, chia cho số cổ phiếu lưu hành, không chiết khấu")
    return ". ".join(details) + "."


MISSING_TA = "Chưa có mục tiêu kỹ thuật, giá mục tiêu dùng giá trị cơ bản"


def approved_history(ticker, since, params, config=None):
    """Ngoại lệ LT05 gắn với lần đổi phạm vi và đúng nhóm thiếu vốn hóa đã duyệt."""
    policy = (config or CFG)["policy"]
    approval = policy.get("lt05_history_exception", {}).get(ticker, {})
    parts = params.get("parts") or []
    absent = sorted(r["ticker"] for r in parts if r.get("cap_bn") is None)
    return bool(ticker in policy["requires_sotp"] and approval.get("reason")
                and since and since == approval.get("since") and absent and absent == approval.get("missing_caps")
                and params.get("nav_bn") is None and "vốn hóa " + ", ".join(absent) in params.get("missing", [])
                and all(0 < (num(r.get("pct")) or 0) <= 100 for r in parts)
                and any(r["pct"] > 50 for r in parts) and any(r.get("value_bn") for r in parts))


def history_warning(p):
    parts = p["sotp_reference"]["parts"]
    missing = ", ".join(r["ticker"] for r in parts if r["cap_bn"] is None)
    return (f"Phạm vi hợp nhất thay đổi từ {p['scope_change']['since']}, định giá từng mảng chưa đủ dữ liệu "
            f"do thiếu vốn hóa {missing}, giá trị cơ bản dùng P/B lịch sử của chính mã "
            "chưa điều chỉnh phạm vi hợp nhất, độ tin cậy thấp")


def sotp_rows(params, day):
    parts = [r for r in params["parts"] if r["value_bn"] is not None]
    stamp = dt.date.fromisoformat(day).strftime("%d/%m/%Y")
    rows = [[r["ticker"], vn(r["value_bn"]), f"{vn(r['pct'])}% × {vn(r['cap_bn'])}",
             "FIIN, sở hữu " + dt.date.fromisoformat(r["public_date"]).strftime("%d/%m/%Y") + ", vốn hóa " + stamp]
            for r in parts]
    rows.append(["Tổng từng phần", vn(math.fsum(r["value_bn"] for r in parts)),
                 "Thiếu " + ", ".join(params["missing"]), "FIIN"])
    return rows


def sotp_reason(v):
    params = v.get("multiple_basis", {}).get("params", {})
    if v.get("method") == "SOTP" and params.get("missing"):
        if params.get("guard"):
            return "Bội số ngành không phù hợp và thiếu dữ liệu định giá từng phần."
        return "Thiếu dữ liệu để định giá từng phần."
    return ""


def scope_valuation(bundle, ticker, day, sector, fields, forecast, earn, market, original):
    """Giữ cơ sở G87 nếu có thể, thay bội số cũ bằng bội số nhóm so sánh."""
    for method in (("PE", "PB") if original["method"] == "PE" else ("PB",)):
        key = method.lower()
        sample = scope_peers(bundle, ticker, day, sector, method)
        current = num(market.get(key))
        if not sample:
            continue
        mult = median(sample.values())
        if current and abs(mult / current - 1) <= LIMIT["circular"] + 1e-12:
            continue
        base, name = original.get("base_value"), original.get("base_name")
        if method == "PB" and (original["method"] != "PB" or not base):
            price = num(market.get("price"))
            if not price or not current or current <= 0 or market.get("ratio_date", day) != day:
                continue
            base, name = round(price / current, 2), "BVPS theo P/B công bố"
        if not base or base <= 0:
            continue
        label = "P/E" if method == "PE" else "P/B"
        group = (f"Chỉ {next(iter(sample))} đủ điều kiện so sánh, với {label}"
                 if len(sample) == 1 else f"Trung vị {label} của {len(sample)} mã so sánh")
        text = f"Phạm vi hợp nhất thay đổi. {group} ở mức {vn(mult, 4)} lần."
        if method == "PE" and earn["uncertain"]:
            text += " Chưa tách được khoản bất thường khỏi EPS nên độ tin cậy thấp."
        params = dict(source="peers.csv", method_id=key, icb=sector, sample=sample,
                      prior_method=original["method"])
        return dict(method=method, target_multiple=mult, current_multiple=current, base_name=name,
                    base_value=base, fundamental_value=round(base * mult, 2), cross_check=dict(downgrade=True),
                    multiple_basis=dict(type="peer", params=params, text=text))
    # Rổ rỗng hoặc bội số trùng thị giá. Thử các cách còn tính được của F3.
    return valuation(bundle, ticker, day, sector, fields, forecast, earn, market, scope_changed=True)


NGUYEN_TAC_BDS = "Bất động sản dùng nguyên tắc của nhóm lợi nhuận biến động mạnh: P/B trung vị 5 năm × BVPS 12 tháng tới."


def dung_bvps_toi(sector, config=None):
    mode = (config or CFG).get("bat_dong_san", {}).get("bvps", "12_thang")
    if mode not in ("hien_tai", "12_thang"):
        raise ValueError("Kỳ BVPS bất động sản không hợp lệ.")
    return str(sector) == "8633" and mode == "12_thang"


def bvps_bds(day, current, series, brief, config=None):
    """Vốn cuối năm của L1 đã xét cổ tức và vốn mới. Làm tròn từng năm như công cụ định giá."""
    years = [f"{int(day[:4]) + i}F" for i in range(2)]
    values = [num(series.get(y)) for y in years]
    flags = brief.get("flags") or []
    if brief.get("publishable") is False or any(
            (f.get("code") if isinstance(f, dict) else str(f).split(":")[0]) == "NOT_PUBLISHABLE" for f in flags):
        return current, "Mô hình chưa cho phép công bố dự phóng."
    if None in values:
        return current, "Thiếu dự phóng cho hai năm liên tiếp."
    book = round(forward({y: round(x, 2) for y, x in zip(years, values)}, weights(day)), 6)
    if not current / 3 <= book <= 3 * current:
        return current, "BVPS dự phóng nằm ngoài khoảng từ một phần ba đến ba lần số đã công bố."
    floor = (config or CFG).get("bat_dong_san", {}).get("san_so_voi_hien_tai", .9)
    if book < round(current * floor, 6):
        percent = vn(100 * floor).rstrip("0").rstrip(",")
        return current, f"BVPS 12 tháng tới thấp hơn {percent}% BVPS hiện tại."
    return book, ""


def valuation_g87(fields, market, bundle, day, forecast, earn, mix, *, da_chot=False, bds=None):
    """Giữ kết quả định giá Z2 trước khi ghép kỹ thuật, cả khi đọc lại bản lưu.

    Z2 làm tròn cơ sở và giá trị mỗi cổ phiếu riêng rẽ. Nhân lại các số
    đã làm tròn sẽ làm lệch giá trị gốc, kể cả ở kịch bản cơ sở.
    """
    methods = fields.get("f2.val.methods") or []
    row = methods[0] if len(methods) == 1 else {}
    method = (row.get("id") or "").upper()
    fair = num(fields.get("f2.rec.fa3"))
    base, mult, value = (num(row.get(k)) for k in ("base", "multiple", "value"))
    pe = method == "PE"
    current = num(market.get("pe" if pe else "pb"))
    params = dict(source="f2.val.methods", method_id=row.get("id"), period=row.get("period"))
    name = "EPS 12 tháng tới" if pe else "BVPS 12 tháng tới"
    kind = "justified" if method == "PB_ROE" else "history"
    direct = method in ("PB_ROE", "RESIDUAL_INCOME") and mult is None
    if (not fair or fair <= 0 or num(row.get("weight")) != 100 or not direct and (
            not base or base <= 0 or not mult or mult <= 0 or method not in ("PE", "PB", "PB_CONG_BO_P50", "PB_ROE"))):
        fair = base = mult = None
        text = "Chưa đủ dữ liệu về phương pháp, bội số hoặc giá trị cơ bản."
    elif direct:
        # Hai phương pháp này có thể trả thẳng giá trị, không có bội số đầu vào.
        if value is None or abs(value - fair) > .01:
            raise ValueError("Giá trị trực tiếp không khớp phương pháp đã chọn.")
        name, base, current = "Giá trị cơ bản", fair, None
        if method == "RESIDUAL_INCOME":
            kind = "residual_income"
            text = "Cộng giá trị hiện tại của thu nhập thặng dư vào giá trị sổ sách."
        else:
            text = "Định giá theo ROE, chi phí vốn và tăng trưởng dài hạn."
    elif (value is not None and abs(value - fair) > .01) or abs(base * mult - fair) > .005 * (1 + mult) + 1e-6:
        raise ValueError("Giá trị cơ bản không khớp phương pháp định giá đã chọn.")
    elif method == "PB_CONG_BO_P50":
        from lib.khong_du_phong import KhongDinhGia, lich_su_pb, pb_fiin
        try:
            hist = lich_su_pb(bundle / "valuation_history.csv", day, da_chot=da_chot)
        except KhongDinhGia:
            hist = None
        date, pb, source = pb_fiin(bundle, day)
        current = num(pb)
        if not hist:
            return dict(method=method, target_multiple=None, current_multiple=current, base_name=None,
                        base_value=None, fundamental_value=None, cross_check=dict(downgrade=False),
                        multiple_basis=dict(type=kind, params=params, text="Thiếu lịch sử P/B để kiểm tra trung vị 5 năm."))
        reported = bds["hien_tai"] if bds else base
        if current and current > 0 and date == day and market.get("price"):
            if abs(float(market["price"]) / current - reported) > .0051:
                raise ValueError("BVPS không khớp giá và P/B cùng ngày.")
            params.update(pb_date=date, pb_source=source)
        if hist["p50"] != mult:
            raise ValueError("P/B đã chọn khác trung vị lịch sử tại ngày chốt.")
        params.update(history_pb=hist["p50"], observations=hist["n"], **roe_comparison(bundle, day, earn))
        name = "BVPS theo P/B công bố" if current and current > 0 else "BVPS công bố"
        text = f"P/B trung vị 5 năm của cổ phiếu là {vn(mult, 4)} lần. "
        if "roe_ttm_pct" in params:
            text += (f"ROE bốn quý gần nhất là {vn(params['roe_ttm_pct'])}%, "
                     f"so với trung vị 5 năm là {vn(params['median_pct'])}%.")
            if params["roe_ttm_pct"] < params["median_pct"]:
                text += " Định giá có thể quá cao nếu ROE không phục hồi."
            if abs(params["roe_ttm_pct"] - params["median_pct"]) > LIMIT["roe_gap_pp"]:
                text += " Lưu ý: ROE chênh nhiều so với lịch sử nên P/B trung vị có thể thiếu tính đại diện."
        else:
            text += "Thiếu dữ liệu so sánh ROE hiện tại với lịch sử."
        if bds:
            params["bvps_bds"] = bds
            if bds["ly_do"]:
                text += " " + bds["ly_do"] + " Dùng BVPS đã công bố."
            else:
                name = "BVPS 12 tháng tới"
                base = bds["gia_tri"]
                fair = mult * base
                text = NGUYEN_TAC_BDS + " " + text
                if bds.get("truoc_ra_soat"):
                    text += (" BVPS định giá lấy từ bài Dự phóng trước khi rà soát khoản bất thường. "
                             "Bảng tài chính trình bày dự phóng sau rà soát.")
    elif method == "PB" and mix:
        params["pb_mix"] = mix
        weight = mix["trong_so"]
        text = (f"P/B gồm {vn(100*(1-weight), 0)}% theo lịch sử ({vn(mix['lich_su'], 4)} lần) "
                f"và {vn(100*weight, 0)}% theo ROE và chi phí vốn ({vn(mix['noi_tai'], 4)} lần"
                + (f" sau khi giới hạn theo lịch sử, trước giới hạn là {vn(mix['noi_tai_chua_gioi_han'], 4)} lần"
                   if mix.get("gioi_han") and mix.get("noi_tai_chua_gioi_han") is not None else "") + ").")
    else:
        label = "P/E" if pe else "P/B"
        if current and round(current, 4) == mult:
            text = f"Giữ {label} hiện tại ở mức {vn(mult, 4)} lần và áp dụng cho {name}."
        elif method == "PB_ROE":
            text = f"P/B theo ROE và chi phí vốn là {vn(mult, 4)} lần."
        else:
            text = f"Chọn {label} {vn(mult, 4)} lần theo lịch sử 5 năm của cổ phiếu."
        core = earn["eps_core_fwd12m"]
        if pe and earn["adjustments_npat_bn"] and core and core > 0:
            # EPS từng năm trong bản lưu đã làm tròn đến đồng.
            if abs(core - base) > .5:
                params.update(original_base=base, original_value=fair)
                base, fair = core, core * mult
            name = "EPS lõi 12 tháng tới"
            text += " EPS đã điều chỉnh khoản bất thường theo dự phóng."
        elif pe and earn["uncertain"]:
            text += " Chưa tách được khoản bất thường khỏi EPS nên độ tin cậy thấp."
    if method == "PB" and fair and forecast["dividend_adjustments_bn"]:
        # Chỉ thay cơ sở nếu cầu nối vốn đã xác nhận số cổ tức cũ và BVPS
        # ban đầu khớp Z2. Không điều chỉnh lần nữa khi đọc số sau quyền.
        shares = num(market.get("shares_outstanding"))
        original = per_share(fields.get("f2.fin.bs.equity_parent") or {}, shares / 1e6 if shares else None)
        before = forward(original, forecast["weights"])
        after = forward(forecast["bvps"], forecast["weights"])
        if before and after and abs(before - base) <= .01 and abs(after - base) > .01:
            params.update(original_base=base, original_value=fair, dividend_adjusted=True)
            base, fair = round(after, 2), round(after * mult, 2)
            text += " BVPS đã tính lại theo cổ tức trên số cổ phiếu sau quyền."
    return dict(method=method, target_multiple=mult, current_multiple=current, base_name=name,
                base_value=base, fundamental_value=fair, cross_check=dict(downgrade=False),
                multiple_basis=dict(type=kind, params=params, text=text))


def confidence(p):
    low, medium = [], []
    value = p["valuation"]
    drivers = {x.get("name") or x.get("text") or x.get("id") for x in p["qualitative"]["key_drivers"]
               if isinstance(x, dict) and x.get("source")}
    drivers.discard(None)
    if not p["forecast"]["has_2y"]:
        low.append("Thiếu dự phóng hai năm.")
    if p["free_float_pct"] is None or p["free_float_pct"] < LIMIT["free_float_pct"]:
        low.append("Thiếu tỷ lệ tự do chuyển nhượng hoặc tỷ lệ dưới 10%.")
    if p["earnings"]["uncertain"]:
        low.append("Chưa tách chắc chắn khoản bất thường.")
    if p["real_estate"] and value["method"] != "RNAV":
        low.append("Chưa có RNAV cho doanh nghiệp bất động sản.")
    if not drivers:
        low.append("Chưa có động lực chính kèm nguồn.")
    if value["multiple_basis"].get("params", {}).get("pe_unavailable"):
        low.append(value["multiple_basis"]["params"]["pe_unavailable"])
    elif value["cross_check"]["downgrade"]:
        low.append("Thiếu cơ sở đối chiếu hoặc hai cách định giá lệch trên 30% mà chưa thể bình quân.")
    if value["fundamental_value"] is None or (p["dy_fwd_pct"] is None and p.get("rules", {}).get("dinh_gia") != "cu_g87"):
        low.append("Thiếu dữ liệu tính tổng lợi suất.")
    if len(drivers) == 1:
        medium.append("Chỉ có một động lực chính kèm nguồn.")
    if p["scope_change"]["flag"]:
        low.append("Phạm vi hợp nhất thay đổi.")
    if value["method"] == "SOTP":
        medium.append("Giá trị các khoản đầu tư thay đổi theo thị giá.")
    elif value["multiple_basis"]["type"] == "residual_income":
        medium.append("Định giá theo thu nhập thặng dư.")
    elif value["multiple_basis"]["type"] != "justified" and value["method"] != "RNAV":
        medium.append("Định giá có dùng bội số lịch sử." if value["multiple_basis"]["type"] in ("hist_adj", "history")
                      else "Định giá theo nhóm so sánh.")
    return ("thấp" if low else "trung bình" if medium else "cao",
            low + medium or ["Đủ hai năm dự phóng, cơ sở định giá, thanh khoản và ít nhất hai động lực có nguồn."])


def discrepancy(check):
    if check.get("status") in ("fail", "mismatch", "force_kdg") or check.get("material"):
        return True
    for d in check.get("diffs", []):
        if not isinstance(d, dict) or d.get("core") is False:
            continue
        if d.get("exceeds_tolerance") or d.get("material"):
            return True
        exact = d.get("field") in ("shares", "shares_out_m", "shares_outstanding", "corporate_actions", "adj_factor")
        gap = num(d.get("diff_pct"))
        if gap is not None and abs(gap) > (0 if exact else LIMIT["source_financial"] * 100):
            return True
        a, b = num(d.get("a1")), num(d.get("a7"))
        if None not in (a, b) and abs(a-b) > (0 if exact else abs(b) * LIMIT["source_financial"]):
            return True
    return False


def rules(config=None):
    cfg = CFG if config is None else config
    bonus, limit, weight = cfg["xep_nhan"]["diem_muc_re"], cfg["kdg"]["k1_nguong"], cfg["tp"]["trong_so_ta"]
    if (not isinstance(bonus, bool) or num(weight) is None or not 0 <= weight < 1
            or limit is not None and (num(limit) is None or limit < 0)):
        raise ValueError("Tham số xếp nhãn, K1 hoặc tỷ trọng kỹ thuật không hợp lệ.")
    mode = cfg["kdg"].get("che_do", "dac_ta")
    if mode not in ("dac_biet", "dac_ta"):
        raise ValueError("Chế độ không đánh giá không hợp lệ.")
    valuation = cfg.get("dinh_gia", {}).get("che_do", "cu_g87")
    if valuation not in ("cu_g87", "v2"):
        raise ValueError("Chế độ định giá không hợp lệ.")
    if valuation == "cu_g87":
        bonus = False
    return dict(che_do=mode, diem_muc_re=bonus, k1_nguong=limit, trong_so_ta=weight, dinh_gia=valuation)


def ty_trong_vn(weight):
    """Tỷ trọng cơ bản, kỹ thuật hiển thị nhất quán từ cùng cấu hình."""
    ta = Decimal(str(weight)) * 100
    return tuple(format(v.normalize(), "f").replace(".", ",") + "%" for v in (100 - ta, ta))


def target(fair, ta, weight):
    # Một số bản Z2 lưu giá dạng chuỗi thập phân.
    fair, ta = num(fair), num(ta)
    if not fair or fair <= 0:
        return None
    if not weight or not ta or ta <= 0:
        return fair
    return fair * (1 - weight) + ta * weight


def reference(fields, price, fair):
    def level(key):
        x = num(fields.get("f2.scen." + key))
        return x if x and x > 0 else None

    ta = level("up.target_lo")
    same = None
    if price and fair and ta and price not in (fair, ta):
        same = (ta > price) == (fair > price)
    return dict(target_3m=ta, support=[level("down.support_lo"), level("down.support_hi")],
                resistance=[level("up.target_lo"), level("up.target_hi")],
                trigger=level("up.trigger"), trend=fields.get("f2.scen.tilt"),
                dong_chieu_fa=same, source="f2.scen")


def technical_risk(ref, price):
    """Khi mục tiêu vẫn cao nhưng xu hướng giảm, chỉ dùng hỗ trợ dưới thị giá."""
    target = ref.get("target_3m")
    below = price and target and 0 < target < price
    if not below and ref.get("trend") != "down":
        return None
    if ref.get("direction"):
        levels = [x for x in ref["support"] if x]
        return dict(levels=levels, downside=1-levels[0]/price if levels else None, source="prices_daily")
    levels = [target] if below else ref.get("support") or []
    if below:
        levels += ref.get("resistance") or []
    prices = sorted({x for x in levels if x and price and 0 < x < price})
    drop = (price - prices[0]) / price if prices else None
    return dict(levels=prices, downside=drop, source="up.target" if below else "down.support")


def rate(p):
    """Giữ giá trị tham khảo phục vụ kiểm toán. Khi KĐG, xóa giá mục tiêu và lợi suất phụ thuộc."""
    p["confidence"], p["confidence_reasons"] = confidence(p)
    fair, price, dy = p["valuation"]["fundamental_value"], p["price"], p["dy_fwd_pct"]
    rule = p.get("rules") or rules()
    limit = rule["k1_nguong"]
    fair = target(fair, (p.get("ta_reference") or {}).get("target_3m"), rule["trong_so_ta"])
    special = rule.get("che_do") == "dac_biet"
    up = (fair - price) / price if price and price > 0 and fair and fair > 0 else None
    total = up + dy / 100 if up is not None and dy is not None else None
    # Không suy diễn cổ tức bằng 0 khi thiếu dự phóng. Chỉ tính phần lợi suất từ giá.
    if special and dy is None:
        total = up
    raw = label.label(total + (p.get("bonus_pp") or 0) / 100) if total is not None else None
    scope, qa = p["scope_change"], p["qa"]
    conditions = [
        (limit is not None and up is not None and abs(up) > limit,
         f"Tiềm năng tăng hoặc giảm vượt {vn(limit*100, 2).rstrip('0').rstrip(',')}%." if limit is not None else ""),
        (p["confidence"] == "thấp" and (special or raw in ("Mua", "Bán")), "Độ tin cậy thấp khi lợi suất ở mức Mua hoặc Bán."),
        (p["legal_flags"], "Có sự kiện pháp lý, kiểm toán hoặc hạn chế giao dịch trọng yếu."),
        (scope["flag"] and (special or scope["material"] is not False or scope.get("uncertain")), "Phạm vi hợp nhất thay đổi trọng yếu hoặc chưa đo được tác động."),
        (not p["forecast"]["has_2y"], "Thiếu dự phóng hai năm."),
        (qa["status"] in ("force_kdg", "warning") or (qa["status"] != "pass" and qa["rounds"] > LIMIT["max_qa_rounds"]), "Kiểm tra chất lượng vẫn lỗi sau hai vòng sửa."),
        (discrepancy(p["source_check"]), "Chỉ tiêu cốt lõi lệch nguồn vượt dung sai."),
        (p["requires_sotp"] and p["valuation"]["method"] != "SOTP", "Chưa có định giá từng phần cho tập đoàn đa ngành."),
    ]
    reasons = [f"K{i} {text}" for i, (yes, text) in enumerate(conditions, 1) if yes]
    p.pop("warning_codes", None)
    if special:
        p["warning_codes"] = [r[:2] for r in reasons if not r.startswith("K3")]
        reasons = [r for r in reasons if r.startswith("K3")]
        if raw is None:
            reasons.append((sotp_reason(p["valuation"]) or "Thiếu dữ liệu để xác định giá mục tiêu.") if not fair or fair <= 0 else
                           "Thiếu thị giá để tính lợi suất.")
        elif dy is None:
            p["warning_codes"].append("DPS")
    elif sotp_reason(p["valuation"]):
        reasons.append(sotp_reason(p["valuation"]))
    elif not reasons and (raw is None or p["valuation"]["multiple_basis"].get("params", {}).get("pe_unavailable")):
        reasons.append("Thiếu cơ sở định giá, thị giá hoặc cổ tức dự phóng.")
    if not reasons and special and rule["trong_so_ta"] and (num((p.get("ta_reference") or {}).get("target_3m")) or 0) <= 0:
        p["warning_codes"].append("TA")
    p["score_pct"] = None if reasons else total * 100 + (p.get("bonus_pp") or 0)
    p.update(rating=KDG if reasons else raw, kdg_reasons=reasons, tp=None if reasons else fair,
             upside_pct=None if reasons else up * 100, total_return_pct=None if reasons else total * 100)


TOT_KHI_TANG = {"gross_margin", "revenue_yoy_growth", "loan_growth", "deposit_growth", "fee_to_loans", "yield_iea"}
LECH_TOI_DA = .5  # PROVISIONAL (G212): giá trị cơ bản của kịch bản không lệch quá 50% so với cơ sở.


def _muc(x, d):
    return vn(x * 100, 2) + "%" if d["ty_le"] else vn(x, 4)


def dieu_kien_kich_ban(key, row):
    """Câu nêu điều kiện của kịch bản: năm mẫu của chính mã, hoặc mức dao động lịch sử khi không năm nào tốt hay xấu hơn dự phóng."""
    chieu = 1 if key == "bull" else -1
    co = [d for d in row.get("yeu_to") or [] if None not in (d.get("muc"), d.get("du_phong")) and d["muc"] != d["du_phong"]]
    dung = [d for d in co if (1 if d["id"] in TOT_KHI_TANG else -1) * (d["muc"] - d["du_phong"]) * chieu > 0][:2]
    if not dung:
        return None
    ve = " và ".join(f"{d['ten']} là {_muc(d['muc'], d)} so với {_muc(d['du_phong'], d)}" for d in dung)
    nam = row.get("nam_tuong_tu")
    ngan = " và ".join(f"{d['ten']} là {_muc(d['muc'], d)}" for d in dung)
    if nam:
        return dict(cau=f"Lặp lại năm {nam}, khi {ve} trong dự phóng {dung[0]['nam']}.", ngan=f"{ngan} như năm {nam}")
    return dict(cau=f"Chưa năm nào {'tốt' if key == 'bull' else 'xấu'} hơn dự phóng cơ sở. Kịch bản lấy {ve} trong dự phóng "
                    f"{dung[0]['nam']}, theo mức dao động thường gặp của các năm qua.", ngan=ngan)


def kich_ban_lich_su(p, rows):
    """{bear, bull} theo lịch sử của chính mã (G212, chủ dự án chốt 17/12/2026), thay cho mức cộng trừ 10%.

    Mã có dự phóng: lặp lại điều kiện của một năm xấu, một năm tốt có thật. Mã định giá theo P/B thì bội số đổi theo ROE của năm đó,
    trong vùng P/B 5 năm. Mã không có dự phóng: P/B ở mức thấp, mức cao của 5 năm. Chỉ lấy tỷ lệ so với Cơ sở của công cụ, nên dòng Cơ
    sở luôn bằng giá mục tiêu. Dòng nào thiếu hoặc ngược phía so với Cơ sở thì không trả về."""
    v = p["valuation"]
    fair, base, mult = v["fundamental_value"], v["base_value"], v["target_multiple"]
    dong = {r.get("kich_ban"): r for r in (rows or {}).get("dong") or []} if isinstance(rows, dict) else {}
    goc = num((dong.get("base") or {}).get("gia_tri_co_ban"))
    if not goc or goc <= 0 or not fair or fair <= 0 or not base or base <= 0:
        return {}
    out = {}
    for key, chieu in (("bear", -1), ("bull", 1)):
        row = dong.get(key) or {}
        gia = num(row.get("gia_tri_co_ban"))
        if gia is None or (gia - goc) * chieu <= 0:
            continue
        ty = gia / goc
        chan = min(max(ty, 1 - LECH_TOI_DA), 1 + LECH_TOI_DA)
        co_so, co_so_goc = num(row.get("co_so")), num((dong.get("base") or {}).get("co_so"))
        basis = base * co_so / co_so_goc if co_so is not None and co_so_goc and co_so_goc > 0 else base
        if row.get("yeu_to"):
            dk = dieu_kien_kich_ban(key, row)
        elif row.get("boi_so_pb") is not None:
            dk = dict(cau=f"P/B ở mức {'cao' if key == 'bull' else 'thấp'} của 5 năm qua.",
                      ngan=f"P/B về mức {'cao' if key == 'bull' else 'thấp'} của 5 năm qua")
        else:
            dk = None
        if not dk:
            continue
        out[key] = dict(fundamental_value=fair * chan, base_value=basis, multiple=fair * ty / basis if mult is not None and basis > 0 else None,
                        dieu_kien=dk, gioi_han=chan != ty, tan_suat=row.get("tan_suat"), nam=row.get("nam_tuong_tu"), lnst_ky=row.get("lnst_ky"),
                        goc=row)
    return out


def scenarios(p, rows=None):
    v = p["valuation"]
    base, mult, fair = v["base_value"], v["target_multiple"], v["fundamental_value"]
    price, dps = p["price"], p["forecast"]["dps_fwd12m"]
    out = dict(bear={}, base={}, bull={})
    sensitivity = []
    if not fair or fair <= 0 or not price or price <= 0:
        return out, sensitivity
    shock = LIMIT["sensitivity"]
    ta = (p.get("ta_reference") or {}).get("target_3m")
    weight = (p.get("rules") or rules())["trong_so_ta"] if ta and p["tp"] else 0
    scale = mult if mult is not None else 1  # Giá trị trực tiếp biến động cùng tỷ lệ với cơ sở.
    # Khi giữ nguyên TA, mức FA hòa vốn phải loại phần đóng góp của TA.
    breakeven = (price - (ta or 0) * weight) / (scale * (1 - weight))
    bear_base = min(base, breakeven) if breakeven > 0 else base
    lich_su = kich_ban_lich_su(p, rows)
    for key, basis in (("bear", bear_base * (1-shock)), ("base", base), ("bull", base * (1+shock))):
        fa = fair if key == "base" else basis * scale
        kb = lich_su.get(key)
        boi = mult
        if kb:
            fa, basis, boi = kb["fundamental_value"], kb["base_value"], kb["multiple"]
        amount = target(fa, ta, weight)
        cash = 0 if key == "bear" and dps is not None else dps
        total = label.total_return(amount, price, cash)
        if cash is None and "DPS" in p.get("warning_codes", []):
            total = (amount - price) / price
        assumption = f"{v['base_name']} đạt {vn(basis, 0)} đồng"
        if boi is not None and not (kb and kb["gioi_han"]):
            places = 4 if abs(round(boi, 2) - boi) > abs(boi) * .005 else 2
            assumption += f", bội số {vn(boi, places)} lần"
        if kb:
            assumption = kb["dieu_kien"]["cau"] + " " + assumption
            if kb["gioi_han"]:
                assumption += f". Giá trị cơ bản giới hạn ở mức lệch {vn(LECH_TOI_DA * 100, 0)}% so với cơ sở"
        out[key] = dict(base_value=basis, multiple=boi, fundamental_value=fa, value=amount, dps=cash, upside_pct=(amount/price-1)*100,
                        total_return_pct=total * 100 if total is not None else None,
                        rating=label.label(total + (p.get("bonus_pp") or 0) / 100) if total is not None and p["tp"] else None,
                        assumption=assumption + "."
                                   + (" Giả định không trả cổ tức tiền mặt." if key == "bear" and dps else ""))
        if kb:
            out[key].update(theo_lich_su=True, gioi_han=kb["gioi_han"], dieu_kien=kb["dieu_kien"]["ngan"], tan_suat=kb["tan_suat"], nam_tuong_tu=kb["nam"],
                            lnst_ky=kb["lnst_ky"], goc=kb["goc"])
    if p["tp"]:
        for direction, change in (("down", -shock), ("up", shock)):
            x = base + p["tp"] * change / (scale * (1 - weight))
            variable = v["base_name"] if v["base_name"] == "BVPS 12 tháng tới" and p.get("real_estate") else "mức " + v["base_name"]
            sensitivity.append(dict(metric=v["base_name"], variable=variable, base=base, period=horizon(p["data_date"]).strftime("%m/%Y"),
                                    unit="đồng", threshold=round(x, 2), direction=direction, tp_change_pct=change*100,
                                    points=[dict(value=x, tp=p["tp"]*(1+change))]))
    return out, sensitivity


def qualitative(fields):
    """Khi phát lại G87, chỉ nhận động lực có nguồn từ thẻ luận điểm đã lưu."""
    drivers = []
    for row in fields.get("f2.p1.thesis") or []:
        d = row.get("dong_luc") or {}
        if d.get("nguon") and d.get("ten_hien_thi") and not d["nguon"].startswith("Phản chứng"):
            drivers.append(dict(id=d.get("id"), name=d["ten_hien_thi"], source=d["nguon"], period=d.get("ky")))
    return dict(key_drivers=drivers, events=[], market_debate=[])


def special_event(title):
    """Phân biệt cảnh báo thông thường với sự kiện phải dừng khuyến nghị."""
    if re.search(r"gỡ bỏ|đưa .*ra khỏi|hủy bỏ|không bị|hết hạn đình chỉ", title, re.I):
        return None
    hit = re.search(r"đình chỉ giao dịch|kiểm soát đặc biệt|từ chối (?:đưa ra )?ý kiến|"
                    r"ý kiến (?:kiểm toán )?trái ngược|kiểm toán (?:từ chối|trái ngược)", title, re.I)
    if not hit and re.search(r"lãnh đạo|chủ tịch|giám đốc|HĐQT|ban điều hành|kế toán trưởng|người nội bộ", title, re.I):
        hit = re.search(r"khởi tố|tạm giam", title, re.I)
    return hit[0] if hit else None


def legal_flags(bundle, ticker, day, *, special=None):
    if special is None:
        special = rules()["che_do"] == "dac_biet"
    flags = []
    news = rows(bundle / "phap_ly.csv")
    if not news:
        news = [dict(ngay=r.get("PUBLIC_DATE", "")[:10], tieu_de=r.get("NEWS_TITLE"), nguon=r.get("NEWS_SOURCE"))
                for r in read_json(bundle / "news_phap_ly.json").get("rows", [])]
    if not news:
        # Các bản lưu trước G87 chỉ có tin 90 ngày, có thể bỏ sót sự kiện pháp lý đã công bố.
        flags.extend(r for r in CFG["legal_events"] if r["ticker"] == ticker and r["date"] <= day <= r["known_through"])
    for r in news:
        if not r.get("ngay") or r["ngay"] > day:
            continue
        title = r.get("tieu_de") or ""
        if special:
            if event := special_event(title):
                flags.append(dict(date=r["ngay"], source=r.get("nguon") or "phap_ly.csv", event=event))
            continue
        if re.search("gỡ bỏ|đưa .*ra khỏi|hủy bỏ|không bị", title, re.I):
            continue
        hit = re.search(r"khởi tố|tạm giam|cảnh báo|kiểm soát đặc biệt|diện kiểm soát|đình chỉ giao dịch|"
                        r"ý kiến ngoại trừ|kiểm toán ngoại trừ|từ chối (đưa ra )?ý kiến", title, re.I)
        if hit:
            flags.append(dict(date=r["ngay"], source=r.get("nguon") or "phap_ly.csv", event=hit[0]))
    return flags


def history(p, fields, events):
    day = p["data_date"]
    published = [r for r in fields.get("f2.rec.history") or [] if r.get("date") and r["date"] < day
                 and (r.get("source") == "acbs-web" or r.get("published") is True)]
    old = max(published, key=lambda r: r["date"], default=None)
    since = [e for e in events if old and e["date"] > old["date"]]
    factor = factor_after(since, "")
    p.update(adj_factor_vs_last=factor, corporate_actions_since_last=since, report_type="update" if old else "initiation",
             last_published=None, history_label="Khởi tạo")
    if not old:
        return
    tp = num(old.get("tp"))
    adj = tp / factor if tp and factor else None
    before, after = old.get("label"), p["rating"]
    p["last_published"] = dict(date=old["date"], rating=before, tp=tp, tp_adj=adj)
    if after == KDG:
        p["history_label"] = ("Không đánh giá" if before == KDG else "Chuyển sang Không đánh giá") + ": " + p["kdg_reasons"][0]
    elif before not in label.LABELS:
        p["history_label"] = f"Bắt đầu đánh giá: {after}"
    elif not adj:
        p["history_label"] = "Thiếu giá mục tiêu kỳ trước sau điều chỉnh"
    else:
        delta = (p["tp"]/adj-1)*100
        if before != after:
            action = "Nâng" if label.LABELS.index(before) > label.LABELS.index(after) else "Hạ"
            sign = "+" if delta >= 0 else "−"
            p["history_label"] = f"{action} từ {before}; TP {sign}{vn(abs(delta), 1)}%"
            p["rating_change_reason"] = (f"Giá mục tiêu từ {vn(adj, 0)} đồng thành {vn(p['tp'], 0)} đồng "
                                         f"cho tổng lợi suất {vn(p['total_return_pct'], 1)}% tại thị giá {vn(p['price'], 0)} đồng.")
        elif abs(delta) < 1:
            p["history_label"] = "Giữ khuyến nghị và giá mục tiêu"
        else:
            p["history_label"] = f"{'Nâng' if delta > 0 else 'Hạ'} giá mục tiêu {vn(abs(delta), 1)}%"


def check_stability(p, bundle, fields):
    """Chỉ coi là đổi phương pháp khi có bằng chứng về phương pháp của kỳ đã công bố."""
    prev = p["last_published"]
    if not prev:
        return
    start = prev["date"]
    old = next((r for r in fields.get("f2.rec.history") or []
                if r.get("date") == start and (r.get("source") == "acbs-web" or r.get("published"))), {})
    method = old.get("method") or old.get("phuong_phap")
    if isinstance(method, str):
        method = method.strip().upper().replace("/", "")
        if method == "PB" and p["rules"].get("dinh_gia") != "cu_g87":
            method = "PB_ROE"
    # Dấu chuyển từ giá ghép sang giá thuần cơ bản chỉ có hiệu lực một kỳ.
    old_weight = num((fields.get("f2.rec.cach_tinh") or {}).get("ty_trong_ky_thuat_pct"))
    version = old.get("valuation_version")
    transition = (version != "v2" and not method and old_weight and old_weight > 0
                  and p["rules"]["trong_so_ta"] == 0 and p["data_date"] == CFG["policy"]["transition_date"])
    # G142 thay chính sách G141 tại kỳ chuyển đổi. Lưu nguồn riêng, không suy tỷ trọng của bài cũ.
    mixed = (not method and version != "v2" and p["rules"]["dinh_gia"] == "cu_g87"
             and p["data_date"] == CFG["policy"]["transition_date"] and p["rules"]["trong_so_ta"] > 0
             and p["ta_reference"]["target_3m"] is not None)
    p["method_changed"] = bool(mixed or transition or method and method != p["valuation"]["method"])
    if method and p["method_changed"]:
        p["method_transition"] = dict(date=p["data_date"], prior_method=method,
                                      current_method=p["valuation"]["method"], source="f2.rec.history")
    if transition:
        p["method_transition"] = dict(date=p["data_date"], prior_ta_pct=old_weight, current_ta_pct=0,
                                      source="f2.rec.cach_tinh.ty_trong_ky_thuat_pct")
    if mixed:
        p["method_transition"] = dict(date=p["data_date"], prior_ta_pct=0, current_ta_pct=100 * p["rules"]["trong_so_ta"],
                                      source="references/tham-so-v2.json:tp")
    if p["method_changed"] and p["tp"] and prev["tp_adj"]:
        if mixed:
            why = "Đổi phương pháp sang bình quân gia quyền giữa giá trị cơ bản và mục tiêu kỹ thuật"
        elif transition:
            why = "Đổi phương pháp sang định giá thuần cơ bản"
        elif p["rules"].get("dinh_gia") == "cu_g87":
            why = "Thay đổi phương pháp định giá"
        else:
            why = "Đổi phương pháp sang " + ("P/E trên EPS lõi" if p["valuation"]["method"] == "PE" else "P/B theo ROE")
        p["method_change_reason"] = why
        reason = (f"{why}, giá mục tiêu từ {vn(prev['tp_adj'], 0)} đồng "
                  f"thành {vn(p['tp'], 0)} đồng cho tổng lợi suất {vn(p['total_return_pct'], 1)}% "
                  f"tại thị giá {vn(p['price'], 0)} đồng.")
        p["rating_change_reason"] = reason
    p["earnings_release_dates"] = sorted({r["public_date"] for r in rows(bundle / "bctc_cong_bo.csv")
                                           if start < r["public_date"] <= p["data_date"]})
    p["new_earnings_since_last"] = bool(p["earnings_release_dates"])
    if p["tp"] and prev["tp_adj"]:
        delta = 100 * (p["tp"] / prev["tp_adj"] - 1)
        blocked = abs(delta) > LIMIT["stability_pct"] and not (
            p["method_changed"] or p["new_earnings_since_last"] or p["corporate_actions_since_last"])
        p["stability"] = dict(delta_pct=delta, blocked=blocked, code="LS04" if blocked else None)


def scope_evidence(bundle, change, day):
    """Xác nhận quy mô biến động tại mốc A2, không gán toàn bộ biến động cho một giao dịch."""
    match = re.fullmatch(r"Q([1-4])/(\d{4})", str(change))
    if not match:
        return {}
    q, y = map(int, match.groups())
    end, start = f"{y}Q{q}", f"{y-(q==1)}Q{q-1 if q>1 else 4}"
    published = {r["year"]+"Q"+r["quarter"] for r in rows(bundle/"bctc_cong_bo.csv")
                 if "0" < r["public_date"] <= day}
    if not {start, end} <= published:
        return {}
    facts = {r["period"]: r for r in rows(bundle/"fundamentals_quarterly.csv")}
    investments = next((r for r in rows(bundle/"statements/bs.csv")
                        if r["path"] == "long_term_investments.investments_in_associates"), {})
    equity = num(facts.get(start, {}).get("equity_total"))
    opening, closing = (num(facts.get(k, {}).get("minority_bs")) for k in (start, end))
    before, after = (num(investments.get(k)) for k in (start, end))
    if None in (opening, closing, before, after) or not equity or equity <= 0:
        return {}
    loss, gain = opening - closing, after - before
    if min(loss, gain) <= LIMIT["scope_equity"] * equity:
        return {}
    return dict(material=True, impact=dict(periods=[start, end], minority_drop_bn=loss,
                associate_increase_bn=gain, opening_equity_bn=equity,
                source="fundamentals_quarterly.csv, statements/bs.csv"),
                impact_note=f"Lợi ích thiểu số giảm {vn(loss, 1)} tỷ đồng, đầu tư liên kết tăng {vn(gain, 1)} tỷ đồng. "
                            f"Cả hai vượt 10% vốn chủ đầu quý ({vn(equity, 1)} tỷ đồng).")


def tach_dinh_gia(method, multiple, base, p50, growth, forward_growth, bank=False):
    """Tách hai lớp theo đúng bội số đã chốt, không tính lại giá hay nhãn."""
    out = dict.fromkeys(("pe_muc_tieu", "eps_4_quy", "tang_truong_eps_toi", "tang_truong_da_qua",
                         "gia_tri_lop1", "ly_do_thuong_phat"))
    out["he_so_thuong_phat"] = 0.
    if method in ("pb", "pb_cong_bo_p50") and (multiple or 0) > 0 and (base or 0) > 0:
        out["gia_tri_lop1"] = multiple * base
        return out
    if (method != "pe" or any(x is None or x <= 0 for x in (multiple, base, p50))
            or growth is None or growth <= -1 or forward_growth is None or forward_growth <= -1):
        return out
    anchor = p50 / (1 + growth)
    out.update(pe_muc_tieu=anchor * (1 + forward_growth),
               eps_4_quy=base / (1 + forward_growth), tang_truong_eps_toi=forward_growth,
               tang_truong_da_qua=growth)
    if abs(multiple - round(anchor, 4)) <= 1e-9:
        anchor = multiple
    elif abs(multiple - anchor) > 1e-9:
        if growth < 0:
            reason = "loi_nhuan_giam"
        elif multiple > anchor and abs(multiple - p50) <= 1e-9:
            reason = "thuong_tang_truong"
        else:
            reason = "nang_len_san"
        out.update(he_so_thuong_phat=multiple / anchor - 1, ly_do_thuong_phat=reason)
    out["gia_tri_lop1"] = anchor * base
    return out


def hai_lop(v, z2, *, bank=False, growth=None, forward_growth=None, p50=None):
    method = (v.get("method") or "").lower()
    params = (v.get("multiple_basis") or {}).get("params") or {}
    backup = params.get("can_cu_fa") or z2.get("can_cu_fa") or {}
    anchors = (z2.get("boi_so_5_nam") or {}).get(method) or {}
    matrix = z2.get("ma_tran") or {}
    info = ((z2.get("thuc_don") or {}).get("tinh_huong") or {}).get("so_lieu") or {}
    growth = num((matrix.get("c1f2") or {}).get("g", growth))
    forward_growth = num(info.get("eps_forward_growth", forward_growth))
    if backup:
        p50 = backup.get("p50")
        growth = forward_growth = backup.get("growth")
    elif params.get("source") == "peers.csv" or (matrix.get("moc") or {}).get(method) == "nhom_cung_pham_vi":
        # Đổi phạm vi hợp nhất: không gán trung vị lịch sử của mã cho bội số nhóm.
        p50 = None
        if method == "pe" and growth is not None and num(v.get("target_multiple")):
            # Bội số nhóm đã tính trên EPS dự phóng. Quy về bốn quý, giữ nguyên giá.
            multiple, base = num(v["target_multiple"]), num(v.get("base_value"))
            out = tach_dinh_gia(method, multiple, base, None, growth, forward_growth)
            if base and forward_growth is not None and forward_growth > -1:
                out.update(pe_muc_tieu=multiple * (1 + forward_growth), eps_4_quy=base / (1 + forward_growth),
                           tang_truong_eps_toi=forward_growth, tang_truong_da_qua=growth,
                           gia_tri_lop1=multiple * base)
            return out
    else:
        p50 = anchors.get("p50", p50)
    out = tach_dinh_gia(method, num(v.get("target_multiple")), num(v.get("base_value")),
                        num(p50), num(growth), num(forward_growth), bank)
    # Agent nâng bội số trên mức của luật nhờ chất xúc tác: ghi đúng sự kiện đã dẫn.
    co = next((f for f in (z2.get("value") or {}).get("flags") or []
               if isinstance(f, dict) and f.get("code") == "VUOT_MA_TRAN_CHAT_XUC_TAC"), None)
    if co and out["he_so_thuong_phat"] > 0:
        ten = [c["text"] for c in z2.get("chat_xuc_tac") or []
               if re.search(rf"(?<![0-9A-Za-z]){re.escape(c['code'])}(?![0-9])", str(co.get("text") or ""))]
        out.update(ly_do_thuong_phat="chat_xuc_tac", chat_xuc_tac=ten)
    return out


def tang_truong_cu(years):
    """Dùng quy tắc của mô hình khi bản lưu cũ chưa ghi tốc độ tăng trưởng."""
    from forecast_flow import _c1f2
    known = sorted(y[:4] for y in years if re.fullmatch(r"\d{4}A", y))[-3:]
    if len(known) >= 2:
        return _c1f2(dict(npat_parent=years, nam_da_cong_bo=known))["g"]


def bo_sung_hai_lop(p, data, bundle):
    # Bản G206 đã ghi tỷ lệ theo đúng đơn vị. Phát lại giữ cả lý do và số đã chốt.
    if "thuong_phat" in p and "ly_do_thuong_phat" in p:
        saved = p.copy()
        saved["he_so_thuong_phat"] = saved.pop("thuong_phat")
        return saved
    v = p.get("valuation") or {}
    method = (v.get("method") or "").lower()
    z2 = data.get("z2") or {}
    p50 = None
    if method in ("pe", "pb") and not z2.get("boi_so_5_nam") and bundle:
        from lib import qm
        path = Path(bundle) / qm.QM["multiples"]
        if path.is_file():
            hist, _ = qm.tools()["valuation"].history(path, p["data_date"], [])
            p50 = (hist.get(method) or {}).get("anchors", {}).get("p50")
    growth = (data.get("c1f2") or {}).get("g")
    if method == "pe" and growth is None and not (z2.get("ma_tran") or {}).get("c1f2"):
        years = next((r.get("value") for r in data.get("fields", []) if r["code"] == "f2.fin.is.npat_parent"), None)
        if years:
            growth = tang_truong_cu(years)
    eps = next((num(r.get("value")) for r in data.get("fields", []) if r["code"] == "f2.info.eps_ttm"), None)
    base = num(v.get("base_value"))
    forward = base / eps - 1 if base and eps and eps > 0 else None
    p = {k: v for k, v in p.items() if k not in ("he_so_toi_uu", "ly_do_he_so", "thuong_phat")}
    layers = hai_lop(v, z2, bank=data.get("family") == "bank", growth=growth,
                     forward_growth=forward, p50=p50)
    # Z2 làm tròn riêng giá trị và cơ sở. Giữ nguyên giá trị đã chốt đến từng xu.
    fair = num(v.get("fundamental_value"))
    if layers["gia_tri_lop1"] is not None and fair and fair > 0:
        layers["gia_tri_lop1"] = fair / (1 + layers["he_so_thuong_phat"])
    return {**p, **layers}


def cau_he_so(p, bank=False):
    rate = p.get("he_so_thuong_phat")
    if not rate or bank or round(abs(rate) * 100, 2) == 0:
        return ""
    why = {"thuong_tang_truong": "vì EPS 12 tháng tới dự kiến tăng mạnh và lợi nhuận bình quân 3 năm qua tăng",
           "nang_len_san": "để đưa P/E lên mức sàn của 5 năm qua",
           "loi_nhuan_giam": "vì lợi nhuận 3 năm qua giảm",
           "chat_xuc_tac": "nhờ chất xúc tác" + (f" ({'; '.join(p.get('chat_xuc_tac') or [])})" if p.get("chat_xuc_tac") else "")
           }[p["ly_do_thuong_phat"]]
    if rate > 0 and p["ly_do_thuong_phat"] == "loi_nhuan_giam":
        why = "do P/E thị trường cao hơn mức tính theo lợi nhuận 3 năm qua"
    percent = vn(abs(rate) * 100).rstrip("0").rstrip(",")
    return f"Hệ số thưởng phạt {'+' if rate > 0 else '−'}{percent}% {why}."


def cong_thuc_pe(p):
    """Tốc độ tăng trưởng trong dữ liệu là tỷ lệ, trong báo cáo là phần trăm."""
    def change(x):
        return f"1 {'+' if x >= 0 else '−'} {vn(abs(x) * 100)}%"

    future, past = p["tang_truong_eps_toi"], p["tang_truong_da_qua"]
    return (f"P/E mục tiêu bằng P/E trung vị 5 năm × ({change(future)}) ÷ ({change(past)}). "
            "Hai tỷ lệ lần lượt là tăng trưởng EPS 12 tháng tới và tăng trưởng bình quân 3 năm qua.")


def phep_tinh_pe(p):
    """Phép nhân đủ hai bước, để tự tính lại được giá trị cơ bản từ bảng phương pháp."""
    lop1 = vn(p["gia_tri_lop1"], 0)
    if not cau_he_so(p):
        return f"P/E mục tiêu nhân EPS bốn quý cho {lop1} đồng."
    rate = p["he_so_thuong_phat"]
    percent = vn(abs(rate) * 100).rstrip("0").rstrip(",")
    hai = f"cộng {percent}% theo hệ số thưởng phạt thành" if rate > 0 else f"trừ {percent}% theo hệ số thưởng phạt còn"
    return f"P/E mục tiêu nhân EPS bốn quý cho {lop1} đồng, {hai} {vn(p['valuation']['fundamental_value'], 0)} đồng."


def quy_doi_pe(v):
    return (f'Quy đổi theo EPS 12 tháng tới, giá trị này tương ứng với P/E {vn(v["target_multiple"])} lần '
            f'× EPS {vn(v["base_value"], 0)} đồng.')


def build_payload(data, bundle, *, a3=None, qa=None, source_check=None, verified_actions=None, config=None):
    """Đầu vào là f2.data.json hoặc các trường từ Resolver. Không truy vấn ngoài ngày chốt."""
    bundle = Path(bundle)
    day, ticker = data["data_as_of"], data["ticker"]
    fields = {r["code"]: r.get("value") for r in data["fields"] if r.get("state", "ok") == "ok"}
    market, profile = (read_json(bundle / f"{file}.json") for file in ("market_snapshot", "profile"))
    if market.get("ticker", ticker) != ticker or market.get("price_date", day) != day:
        raise ValueError("Thị giá khác mã hoặc ngày chốt.")
    sector = str(profile.get("icb_code", ""))
    price = num(market.get("price"))
    if price is not None and price <= 0:
        price = None
    count = num(market.get("shares_outstanding"))
    shares = count / 1e6 if count and count > 0 else None
    events = actions(bundle, day, verified_actions)
    if verified_actions is not None:
        # A7 chỉ thay các quyền trong cửa sổ đã kiểm, giữ các kỳ trước cho chuỗi lịch sử.
        start = (dt.date.fromisoformat(day) - dt.timedelta(days=365)).isoformat()
        events = [e for e in actions(bundle, day) if e["date"] <= start] + events
    nominal = {}
    dps = dividends(bundle, fields.get("f2.fin.dps") or {}, events, day, nominal=nominal)
    rule = rules(config)
    dps_source, cash = dividend_forecast(dps, day, data.get("dividend_schedule"))
    dps_reason = None
    if (rule["dinh_gia"] == "cu_g87" and securities(profile)
            and cash is None and data.get("dividend_schedule") is None):
        cash, dps_reason = securities_cash(bundle, day)
        if dps_reason:
            dps_source = "dividends.csv"
    earnings_series = fields.get("f2.fin.is.npat_parent") or {}
    years = [f"{year}F" for year in (int(day[:4]), int(day[:4]) + 1) if f"{year}F" in earnings_series]
    npat = {k: num(earnings_series[k]) for k in years}
    has_two = len(years) == 2 and int(years[1][:4])-int(years[0][:4]) == 1 and None not in npat.values()
    w = weights(day)
    saved = (data.get("payload_v2") or {}).get("forecast") or {}
    capital = data.get("von_gop_moi") or saved.get("von_gop_moi") or {}
    applied = bool(saved.get("von_gop_moi")) and saved.get("equity_parent") == fields.get("f2.fin.bs.equity_parent")
    addition = 0 if applied else capital.get("amount_bn", 0)
    equity, roe, changes = forecast_equity(fields, npat, shares, dps, addition)
    bvps = per_share(equity, shares)
    annual_eps = per_share(earnings_series, shares)
    basis = annual_share_basis(bundle, day)
    note = "Thiếu lịch sử lưu hành nên các năm cùng dùng số cổ phiếu ngày dữ liệu."
    if (bundle / "shares_history.csv").is_file():
        note = ("Số cổ phiếu dùng cho EPS là bình quân theo ngày, cho BVPS là cuối năm "
                "(đã xét quyền miễn phí), cho dự phóng là số hiện tại.")
        for series, source, key in ((annual_eps, earnings_series, "eps"), (bvps, equity, "bvps")):
            for k in series:
                if k.endswith("A"):
                    count_year = basis.get(k[:-1], {}).get(key)
                    value = num(source.get(k))
                    series[k] = value * 1e9 / count_year if count_year and value is not None else None
    forecast = dict(has_2y=has_two, npat=npat, dps_fwd12m=cash, dps_source=dps_source, dps=dps,
                    weights=w, roe_pct=roe, equity_parent=equity, dividend_adjustments_bn=changes,
                    bvps=bvps, eps=annual_eps, share_basis=note, shares_by_year=basis, dps_nominal=nominal)
    if capital:
        forecast["von_gop_moi"] = capital
    if nam_cong := data.get("nam_cong") or saved.get("nam_cong"):
        forecast["nam_cong"] = nam_cong
    if dps_reason:
        forecast["dps_reason"] = dps_reason
    earn = earnings(bundle, fields, data, shares, npat, w, day)
    scope = data.get("scope_change") or {}
    change = (scope.get("since") or (data.get("doi_chieu_du_phong") or {}).get("pham_vi_hop_nhat")
              or (fields.get("f2.q.analysis") or {}).get("doi_pham_vi"))
    flag = bool(change or scope.get("flag") or scope.get("material"))
    units = read_json(bundle / "ownership.json").get("gbq_subsidiaries", {}).get("units") or []
    stakes = listed_stakes(units, ticker, day)
    controlled = any((num(r.get("pct")) or 0) > 50 or r.get("controlled") is True for r in stakes.values())
    required = bool(data.get("requires_sotp") or ticker in CFG["policy"]["requires_sotp"] or flag and controlled)
    # Bài đã phát hành trước G168 phải đối chiếu cùng quy ước với Z2 lưu trong bài.
    da_chot = data.get("ta_da_chot_cu", bool(data.get("nguon_luot") and
                         not ((data.get("payload_v2") or {}).get("ta_reference") or {}).get("direction")))
    if required and not replay_before_g128(rule):
        # Lấy rổ so sánh để giải thích việc loại bội số ngành. Không phụ thuộc giá cũ của Z2.
        v = dict(method="SOTP", multiple_basis=dict(type="sotp"))
        if flag:
            v = scope_valuation(bundle, ticker, day, sector, fields, forecast, earn, market, dict(method="PB"))
    elif rule["dinh_gia"] == "cu_g87":
        mix = next((r.get("ket_hop_pb") for r in data["fields"] if r["code"] == "f2.rec.cach_tinh"), None)
        methods = fields.get("f2.val.methods") or []
        if flag and len(methods) == 1 and str(methods[0].get("id")).upper() == "PB_CONG_BO_P50":
            # Tính lại BVPS theo thị giá và P/B công bố, không cần chuỗi P/B lịch sử.
            v = dict(method="PB_CONG_BO_P50")
        else:
            bds = None
            if (dung_bvps_toi(sector, config) and len(methods) == 1
                    and methods[0].get("id") == "pb_cong_bo_p50" and num(methods[0].get("base"))):
                z = data.get("z2") or {}
                used = (z.get("value") or {}).get("bvps_dung") or {}
                prior = ((data.get("payload_v2") or {}).get("valuation") or {}).get("multiple_basis") or {}
                bds = used.get("bvps_bds") or (prior.get("params") or {}).get("bvps_bds")
                if bds and z.get("run_id_goc_f2") and bds.get("theo_nam"):
                    # F2 rà soát lại khoản một lần, giá vẫn theo lượt Định giá đã chốt.
                    bds = dict(bds, truoc_ra_soat=True)
                if not bds:
                    current = num(methods[0]["base"])
                    book, why = bvps_bds(day, current, bvps if has_two else {}, z.get("du_phong_tom_tat") or {}, config)
                    bds = dict(hien_tai=current, gia_tri=book, ly_do=why)
            v = valuation_g87(fields, market, bundle, day, forecast, earn, mix, da_chot=da_chot, bds=bds)
        if flag and v["method"] not in ("PB_ROE", "RESIDUAL_INCOME"):
            v = scope_valuation(bundle, ticker, day, sector, fields, forecast, earn, market, v)
    else:
        v = valuation(bundle, ticker, day, sector, fields, forecast, earn, market, scope_changed=flag)
    # G174G. Cùng cơ sở đã công bố ở bước chọn và ở bản in, kể cả khi dựng lại.
    published = data.get("co_so_cong_bo") or (((data.get("payload_v2") or {}).get("valuation") or {})
                                              .get("multiple_basis", {}).get("params", {}).get("co_so_cong_bo"))
    if published and not required and not flag:
        from lib import fa_du_phong
        k = published["id"]
        base = fa_du_phong.co_so(bundle, ticker, day).get(k)
        if not base or abs(base - num(published["base"])) > .0051 or k.upper() != v["method"]:
            raise ValueError("Cơ sở đã công bố không khớp với số liệu tại ngày chốt.")
        v.update(base_value=num(published["base"]), base_name="EPS bốn quý" if k == "pe" else "BVPS đã công bố",
                 fundamental_value=num(published["base"])*v["target_multiple"])
        v["multiple_basis"]["params"]["co_so_cong_bo"] = published
        v["multiple_basis"]["text"] = published["reason"]
    backup = data.get("can_cu_fa") or (((data.get("payload_v2") or {}).get("valuation") or {})
                                      .get("multiple_basis", {}).get("params", {}).get("can_cu_fa"))
    if backup and not required and not flag:
        from lib import fa_du_phong
        k = backup["method"]
        first, step = backup.get("thu_tu_dau") or (k, backup["fa_du_phong"])
        if backup != fa_du_phong.tinh(bundle, ticker, day, first, step):
            raise ValueError("Căn cứ FA dự phòng khác nguồn FIIN tại ngày chốt.")
        reason = fa_du_phong.thanh_gia(backup)["methods"][0]["reason"]
        v = dict(method=k.upper(), target_multiple=backup["multiple"], current_multiple=num(market.get(k)),
                 fundamental_value=backup["value"], base_value=backup["base"],
                 base_name="EPS theo bốn quý và tăng trưởng lịch sử" if k == "pe" else "BVPS đã công bố",
                 multiple_basis=dict(type="history", params=dict(method_id=k, can_cu_fa=backup), text=reason),
                 cross_check=dict(downgrade=True))
    guard = {}
    partial = None
    if not replay_before_g128(rule):
        guard = peer_guard(bundle, ticker, day, sector, market, v)
        if required or guard:
            v = sotp_valuation(bundle, ticker, day, market, stakes, guard)
            params = v["multiple_basis"]["params"]
            if rule["dinh_gia"] == "cu_g87" and approved_history(ticker, change, params, config):
                original = valuation_g87(fields, market, bundle, day, forecast, earn, None, da_chot=da_chot)
                if (original["method"] == "PB_CONG_BO_P50" and original["fundamental_value"]
                        and original["multiple_basis"]["params"].get("pb_date") == day):
                    partial, v = params, original
    if flag and scope.get("material") is None and not scope.get("uncertain"):
        scope = {**scope, **scope_evidence(bundle, change, day)}
    material = scope.get("material") if flag else False
    unknown = flag and (material is None or scope.get("uncertain", False) or
                        (material is False and not scope.get("impact_note") and scope.get("impact") is None))
    note = "Chưa tách được tác động của thay đổi phạm vi hợp nhất." if unknown else ""
    q = a3 if a3 is not None else data.get("qualitative")
    q = {"key_drivers": [], "market_debate": [], "events": [], **(qualitative(fields) if q is None else q)}
    legal = legal_flags(bundle, ticker, day, special=rule["che_do"] == "dac_biet")
    if data.get("legal_red_flag") or q.get("legal_red_flag") or any(
            r.get("severe") and r.get("kind") in ("legal", "audit", "trading") for r in q.get("events") or []):
        legal.append(dict(source="A3", event="Sự kiện pháp lý trọng yếu"))
    ta = num(fields.get("f2.scen.up.target_lo"))
    ta = ta if ta and ta > 0 else None
    p = dict(ticker=ticker, data_date=day, price=price, shares_out_m=shares, free_float_pct=free_float_pct(market),
             corporate_actions=events, earnings=earn, forecast=forecast, valuation=v, qualitative=q,
             scope_change={**scope, "flag": flag, "material": material, "since": change,
                                 "uncertain": unknown, "impact_note": scope.get("impact_note") or note},
             dy_fwd_pct=cash / price * 100 if price and cash is not None else None,
             real_estate=sector == "8633", requires_sotp=required or bool(guard),
             legal_flags=legal, legal_red_flag=bool(legal),
             technical=dict(target=ta, source="f2.scen.up.target_lo", status="đã xác định" if ta else "chưa xác định"),
             qa={"status": "pending", "rounds": 0, **(qa or data.get("qa") or {})},
             source_check={"status": "pending", "diffs": [], **(source_check or data.get("source_check") or {})},
             sources=dict(market="market_snapshot.json", forecast="f2.fin", roe="fundamentals_annual.csv: npat_parent, equity_total, minority_bs",
                          roe_forecast="f2.fin.is.npat_parent, f2.fin.bs.equity_parent, f2.fin.dps",
                          pb_history="valuation_history.csv, references/tham-so-v2.json: capm.pb_source",
                          peers="peers.csv", prices="prices_daily.csv:close (đã điều chỉnh)", params="references/tham-so-v2.json"))
    if partial:
        p["sotp_reference"] = partial
        p["sources"]["sotp"] = partial["source"]
    backup = v["multiple_basis"].get("params", {}).get("can_cu_fa") or {}
    p.update(fa_du_phong=backup.get("fa_du_phong", 0), ly_do_fa=backup.get("ly_do_fa", ""))
    if why := (v["multiple_basis"].get("params", {}).get("bvps_bds") or {}).get("ly_do"):
        p.update(fa_du_phong=1, ly_do_fa=why)
    p["rules"] = rule
    from lib import hai_chieu
    ref = (hai_chieu.doc(bundle, day, price)
           if rule["dinh_gia"] == "cu_g87" and not da_chot else None)
    if ref:
        ta, fair = ref["target_3m"], v["fundamental_value"]
        same = (ta > price) == (fair > price) if ta and fair and price not in (ta, fair) else None
        ref["dong_chieu_fa"] = same
        p["technical"].update(target=ta, source=ref["source"], status="đã xác định" if ta else "chưa xác định")
    p["ta_reference"] = ref or reference(fields, price, v["fundamental_value"])
    if rule["dinh_gia"] == "cu_g87":
        p["sources"].update(valuation="f2.rec.fa3, f2.val.methods", pb_history="valuation_history.csv")
        if flag:
            p["sources"]["valuation"] = v["multiple_basis"]["params"].get("source", "references/tham-so-v2.json")
        risk = technical_risk(p["ta_reference"], price)
        if risk:
            threshold = num((config or CFG).get("dinh_gia", {}).get("canh_bao_ta", .10))
            if threshold is None or not 0 <= threshold <= 1:
                raise ValueError("Ngưỡng cảnh báo kỹ thuật không hợp lệ.")
            risk["warn"] = risk["downside"] is not None and risk["downside"] >= threshold
            p["technical_risk"] = risk
    if v["method"] == "SOTP":
        p["sources"]["valuation"] = v["multiple_basis"]["params"]["source"]
    if p["rules"]["diem_muc_re"]:
        p["bonus_pp"] = num((data.get("diem_khuyen_nghi") or {}).get("phan_cong_muc_re"))
        if p["bonus_pp"] is None:
            p["bonus_missing"] = "Thiếu điểm mức rẻ, chỉ xét tổng lợi suất."
    rate(p)
    p["scenarios"], p["sensitivity"] = scenarios(p, fields.get("f2.bang5.rows"))
    history(p, fields, events)
    check_stability(p, bundle, fields)
    return bo_sung_hai_lop(p, data, bundle)


def giu_nhan_cho(p, decision, bundle, records):
    """Không ghi giá tham khảo vào cột giá mục tiêu của sổ khuyến nghị."""
    if not decision.get("chan_khuyen_nghi") or p.get("rating") == KDG:
        return p
    scenarios = {k: dict(s, rating=None) if s else s for k, s in p["scenarios"].items()}
    out = dict(p, rating=label.WATCH_LABEL, history_label=label.WATCH_LABEL,
               reference_price=p.get("reference_price") or p.get("tp"),
               tp=None, total_return_pct=None, upside_pct=None, scenarios=scenarios)
    if p.get("reasoning"):
        from lib import su_that
        out["reasoning"] = su_that.mach_suy_nghi(out)
        if p["reasoning"].get("evidence"):
            out["reasoning"]["moc_cung_mua"] = True
            out["reasoning"]["evidence"] = su_that.dan_chung(su_that.Bundle(bundle, dict(out, fields=records)), out)
    return out


def apply_records(records, payload):
    """Đồng bộ trường dùng bởi các bảng với A4, kể cả khi đọc lại ảnh chụp G87."""
    p, v, f = payload, payload["valuation"], payload["forecast"]
    params = v["multiple_basis"]["params"]
    method = params.get("method_id") or ("pe" if v["method"] == "PE" else "pb")
    names = {"sotp": "Định giá từng phần", "residual_income": "Thu nhập thặng dư", "pe": "P/E", "pb_cong_bo_p50": "P/B trung vị 5 năm", "pb_roe": "P/B theo ROE",
             "pb": "P/B" if v["method"] == "PB" else "P/B theo ROE"}
    multiple, fair = v["target_multiple"], v["fundamental_value"]
    method_row = dict(id=method, base=v["base_value"], multiple=multiple, value=fair, weight=100, period=params.get("period"))
    reason = v["multiple_basis"]["text"]
    detail = dict(id=method, boi_so=multiple, co_so=v["base_value"], gia_tri=fair, ty_trong_pct=100,
                  ten=names.get(method, method), co_so_ten=v["base_name"], ly_do=reason)
    weight = p["rules"]["trong_so_ta"] if (p["tp"] or p.get("reference_price")) and p["ta_reference"]["target_3m"] else 0
    formula = dict(gia_muc_tieu=p["tp"], gia_tri_co_ban=fair, ty_trong_co_ban_pct=100*(1-weight), ty_trong_ky_thuat_pct=weight*100,
                   muc_tieu_ky_thuat=p["ta_reference"]["target_3m"] if weight else None, muc_tieu_ky_thuat_ten=p["ta_reference"].get("basis", "Biên dưới vùng kháng cự") if weight else None,
                   phuong_phap=[detail] if fair else [],
                   so_co_phieu_chua_xac_nhan=None)
    scenarios = []
    for key, name in (("bear", "Xấu"), ("base", "Cơ sở"), ("bull", "Tốt")):
        s = p["scenarios"][key]
        if not s:
            continue
        desc = f"{v['base_name']} đạt {vn(s['base_value'], 0)} đồng"
        scenarios.append(dict(kich_ban=key, ten=name, gia_tri_co_ban=s["fundamental_value"], gia_12t=s["value"],
                              muc_tieu_ky_thuat=formula["muc_tieu_ky_thuat"], diem_pct=s["total_return_pct"] if p["tp"] else None,
                              upside_pct=s["upside_pct"], tong_loi_suat_pct=s["total_return_pct"], nhan=s["rating"],
                              gia_dinh=[desc], vi_sao=(f"Bội số {vn(s['multiple'])} lần nhân với {vn(s['base_value'], 0)} đồng"
                                                       if s["multiple"] is not None else desc),
                              tu_lech={"text": "Kiểm tra độ nhạy của định giá"}, ptkt=name, thieu=None, tan_suat=s.get("tan_suat"),
                              nam_tuong_tu=s.get("nam_tuong_tu"), lnst_ky=s.get("lnst_ky")))
    table = dict(an=not scenarios, dong=scenarios, co=[], nguon="F2 v2", cach_dung=CFG["policy"]["scenario"],
                 nguon_gia_muc_tieu="F2 v2", ly_do=None if scenarios else "Chưa đủ cơ sở định giá.")
    prev = p.get("last_published") or {}
    targets = {"f2.rec.label": p["rating"], "f2.rec.tp": p["tp"], "f2.rec.fa3": fair,
               "f2.rec.prev": prev.get("rating"), "f2.rec.prev_tp": prev.get("tp_adj"),
               "f2.rec.tp_change": 100*(p["tp"]/prev["tp_adj"]-1) if p["tp"] and prev.get("tp_adj") else None,
               "f2.rec.upside": p["upside_pct"], "f2.rec.dy": p["dy_fwd_pct"], "f2.rec.total": p["total_return_pct"],
               "f2.rec.dps_12m": f["dps_fwd12m"], "f2.rec.cach_tinh": formula, "f2.val.methods": [method_row] if fair else [],
               "f2.val.pe_target": multiple if method == "pe" else None, "f2.val.pb_target": multiple if method.startswith("pb") else None,
               "f2.fin.ratio.eps": f["eps"], "f2.fin.ratio.bvps": f["bvps"], "f2.fin.dps": f["dps"],
               "f2.fin.ratio.eps_core": p["earnings"]["eps_core"], "f2.bang5.rows": table,
               "f2.rec.range": dict(low=scenarios[0]["gia_12t"], high=scenarios[-1]["gia_12t"]) if scenarios else None}
    ref = p["ta_reference"]
    if ref.get("direction"):
        targets.update({"f2.scen.up.stop": ref["stop"], "f2.scen.up.reward_risk": None,
                        "f2.scen.tilt": ref["trend"]})
        # Giữ hành động của từng kịch bản, bỏ riêng câu dùng mức cắt lỗ cũ.
        actions = next((r["value"] for r in records if r["code"] == "f2.scen.actions" and r.get("value")), {})
        if actions:
            targets["f2.scen.actions"] = {k: v for k, v in actions.items()
                                          if "cắt lỗ" not in str(v).lower() and "stop" not in str(v)}
    for key, s in p["scenarios"].items():
        targets["f2.scen.val_" + key] = s.get("value")
    targets["f2.fin.bs.equity_parent"] = f["equity_parent"]
    amount = (f.get("von_gop_moi") or {}).get("amount_bn")
    if amount and any(r["code"] == "f2.fin.bs.equity_parent" and r.get("value") == f["equity_parent"] for r in records):
        amount = None  # Bản in lại đã nhận cả vốn chủ và dòng tiền phát hành.
    period = max(p["earnings"]["quarters"], default="")
    nim = p.get("nim_by_quarter", {}).get(period)
    targets["f2.val.tham_khao"] = None  # Chỉ dùng phép đối chiếu cùng cơ sở của A4.
    targets["f2.rec.revision"] = None
    for r in records:
        code = r["code"]
        series = r.get("value")
        if not isinstance(series, dict):
            continue
        if code == "f2.fin.ratio.roe":
            targets[code] = {**series, **f["roe_pct"]}
        if code in ("f2.fin.bs.total_assets", "f2.fin.bs.equity_total", "f2.fin.bs.cash",
                    "f2.fin.cf.cff", "f2.fin.cf.net_cash_flow"):
            delta_by_year = dict(f["dividend_adjustments_bn"])
            if amount:
                years = sorted(k for k in f["equity_parent"] if k.endswith("F"))
                for year in (years[:1] if code.startswith("f2.fin.cf.") else years):
                    delta_by_year[year] = delta_by_year.get(year, 0) + amount
            for year, delta in delta_by_year.items():
                if num(series.get(year)) is not None:
                    targets.setdefault(code, dict(series))[year] = series[year] + delta
        if code in ("f2.fin.mult.pe", "f2.fin.mult.pb"):
            unit = f["eps" if code.endswith("pe") else "bvps"]
            for year, base in unit.items():
                if year.endswith("A") or year in f["npat"]:
                    targets.setdefault(code, dict(series))[year] = p["price"] / base if p["price"] and base and base > 0 else None
    for row in records:
        code = row["code"]
        # Bảng 2 chia thị giá cho EPS/BVPS chưa làm tròn. Trang 1 dùng cùng mẫu số.
        if code in ("f2.info.pe_fwd", "f2.info.pb_fwd"):
            history = targets.get("f2.fin.mult." + code.split(".")[-1][:2]) or {}
            if row.get("period") in history:
                targets[code] = history[row["period"]]
        bank = p.get("bank_fiin") or {}
        if code in bank:
            entry = bank[code]
            row.update(**entry, period=period, state="ok" if entry["value"] is not None else "missing",
                       reason=None if entry["value"] is not None else "Thiếu dữ liệu FIIN đúng kỳ.")
        if code == "f2.peer.table" and (row.get("value") or {}).get("subject") and "roe_display" in p:
            row["value"]["subject"]["roe"] = p["roe_display"]
            if not p.get("same_scope_yoy", True):
                row["value"]["subject"].update(rev_g=None, npat_g=None)
        if (code == "f2.peer.table" and bank and (row.get("value") or {}).get("subject")
                and (row["value"].get("nhom") or {}).get("nguon_roa") != "roa_hop_nhat"):
            row["value"]["subject"]["roa"] = bank["f2.q.bank_roa"]["value"]
        if code == "f2.q.nim" and nim:
            row.update(value=nim["value"], source=nim["source"], period=period, state="ok", reason=None)
        if extra := p.get("annual_actuals", {}).get(code):
            targets[code] = {**(targets.get(code, row.get("value")) or {}), **extra}
        if code in targets:
            val = targets[code]
            row.update(value=val, state="ok" if val is not None else "missing",
                       reason=None if val is not None else "Không áp dụng hoặc thiếu dữ liệu.", source="tinh:F2 v2")
            if code == "f2.rec.dps_12m":
                row.update(period="12 tháng tới", label="Cổ tức tiền mặt dự phóng 12 tháng tới",
                           source=f"tinh:f2.fin.dps@{f['dps_source']}", reason=f.get("dps_reason"))
        if not p.get("same_scope_yoy", True) and code in ("f2.fin.ratio.revenue_growth", "f2.fin.ratio.npat_parent_growth"):
            since = p["scope_change"].get("since")
            if since and row.get("value"):
                year = int(since[-4:])
                for label in row["value"]:
                    if year <= int(label[:4]) <= year + int(since[:2] != "Q1"):
                        row["value"][label] = None
        if code == "f2.q.analysis" and row.get("value") and row["value"].get("tai_chinh"):
            row["value"]["tai_chinh"].update(p.get("liquidity", {}))
            row["value"]["tai_chinh"].update(co_tuc=p["dy_fwd_pct"], co_tuc_cp=f["dps_fwd12m"])
        if code == "f2.rec.history":
            for entry in row.get("value") or []:
                if entry.get("date") == p["data_date"] and entry.get("source") == "he-thong-ai":
                    entry.update(valuation_version="v2", method=v["method"], label=p["rating"], tp=p["tp"], total=p["total_return_pct"],
                                 upside=p["upside_pct"], change=p["history_label"])
                    for old in ("diem_khuyen_nghi_pct", "phan_ra_diem", "ly_do_doi"):
                        entry.pop(old, None)
    return table


def checked_payload(data, bundle, *, check=None, with_qa=False, a7=None, **inputs):
    """Dùng chung các bước A3, A4 và A6 cho bản lưu và bản dựng từ Resolver."""
    if a7:
        inputs.update(source_inputs(a7, data["ticker"], data["data_as_of"]))
        if inputs.get("verified_actions") and inputs["source_check"]["diffs"]:
            recheck_rights(Path(bundle), data["data_as_of"], inputs["source_check"])
    if with_qa:
        from lib import su_that
        facts = su_that.Bundle(bundle, data)
        inputs["a3"] = su_that.qualitative(facts, special=rules(inputs.get("config"))["che_do"] == "dac_biet")
        def check(p):
            return su_that.kiem_payload(p, facts)
    p = _review(data, bundle, check, **inputs)
    if with_qa:
        p["reasoning"] = su_that.mach_suy_nghi(p)
        p["review_notes"] = su_that.review_notes(facts)
        if p["rules"].get("dinh_gia") == "cu_g87":
            p["reasoning"]["moc_cung_mua"] = True
            p["reasoning"]["evidence"] = su_that.dan_chung(facts, p)
        p["quarter_ratios"] = su_that.quarter_ratios(facts)
        p["roe_display"] = facts.value("roe", facts.q)
        p["same_scope_yoy"] = facts.comparison() == su_that._truoc(facts.q)
        if not p["same_scope_yoy"]:
            p["quarter_result"] = dict(period=su_that._ky(facts.q), pbt=facts.value("pbt", facts.q),
                                       revenue=facts.value("revenue", facts.q))
        if facts.sector != "bank":
            from lib.f2_phan_tich import no_rong
            p["liquidity"] = no_rong(facts.raw, facts.q, facts.value("debt", facts.q),
                                     facts.sector == "securities")
        if facts.sector == "bank":
            p["nim_by_quarter"] = su_that.quarterly_nim(facts)
            p["bank_fiin"] = {
                "f2.q.casa": dict(label="CASA theo FIIN", value=facts.value("casa", facts.q),
                                  source="FIIN (NOB66 + NOB69 + NOB70) / BSB113"),
                "f2.q.bank_roa": dict(label="ROA theo FIIN", value=facts.value("roa", facts.q),
                                      source="FIIN RTQ14 · Tổng ISA22 / bình quân 4 số dư BSA53"),
            }
        p["annual_actuals"] = {}
        for field in data["fields"]:
            code = field["code"]
            if not code.startswith(("f2.fin.ratio.", "f2.fin.mult.")):
                continue
            key = code.rsplit(".", 1)[1]
            if key not in {"roe", "roa", "gross_margin", "net_margin", "npat_parent_growth", "revenue_growth",
                           "pe", "pb", "pbt_growth", "toi_growth", "non_interest_share", "nim", "cir", "credit_cost"}:
                continue
            for year in sorted(y for y in facts.raw if y.isdigit() and y + "A" in p["forecast"]["eps"]):
                recalc = key in ("roe", "roa", "net_margin") and facts.sector != "bank"
                if (recalc or (field.get("value") or {}).get(year+"A") is None) and (x := facts.value(key, year)) is not None:
                    p["annual_actuals"].setdefault(code, {})[year+"A"] = x
    return p


def _review(data, bundle, check, **inputs):
    """A6 độc lập trả lỗi. Thử lại từ đầu vào gốc, không điều chỉnh số để vượt cổng."""
    p = build_payload(data, bundle, **inputs)
    if check is None:
        return p
    attempts = []
    for _ in range(LIMIT["max_qa_rounds"] + 1):
        result = check(p)
        status = result["status"]
        if status == "pass":
            if "K6" not in p.get("warning_codes", []):
                p["qa"].update(status="pass", errors=[], attempts=attempts)
            return p
        if status not in ("fail", "force_kdg"):
            raise ValueError("Trạng thái kiểm tra chất lượng không hợp lệ.")
        attempts.append(result.get("errors") or [])
        count = p["qa"]["rounds"] + 1
        stop = status == "force_kdg" or count > LIMIT["max_qa_rounds"]
        final_status = "warning" if p["rules"]["che_do"] == "dac_biet" else "force_kdg"
        inputs["qa"] = dict(status=final_status if stop else "fail", rounds=count, attempts=attempts)
        p = build_payload(data, bundle, **inputs)
        if stop:
            return p
    raise RuntimeError("Không kết thúc được vòng kiểm tra định giá.")


def nim_nam(records, bundle):
    """Ghép NIM thực hiện theo FIIN, giữ nguyên các năm dự phóng."""
    if not bundle:
        return
    for rec in records:
        if rec["code"] != "f2.fin.ratio.nim" or not isinstance(rec.get("value"), dict):
            continue
        series = dict(rec["value"])
        for r in rows(Path(bundle) / "ratios_bank.csv"):
            year = r["period"] + "A"
            if r["field"] == "nim" and year in series and num(r["value"]) is not None:
                series[year] = num(r["value"])
        if series != rec["value"]:
            rec.update(value=series, source="FIIN ratios_bank.csv (năm thực hiện có số), Dự phóng (các năm còn lại)")


def enrich(data, bundle, **inputs):
    """Dựng bản dữ liệu độc lập với PDF, bỏ các kết luận cũ và giữ nguyên tệp nguồn."""
    from copy import deepcopy
    out = deepcopy(data)
    from lib.f2_data import refresh_peer_table
    from lib import co_dong
    co_dong.cap_nhat(out, bundle)
    refresh_peer_table(out, bundle)
    p = giu_nhan_cho(checked_payload(out, bundle, **inputs), out.get("quyet_dinh_phat_hanh") or {}, bundle, out["fields"])
    out["payload_v2"] = p
    table = apply_records(out["fields"], p)
    fields = {r["code"]: r for r in out["fields"]}
    plans = p["source_check"].get("plans", [])
    # Không chia doanh thu thuần cho kế hoạch tổng doanh thu, hoặc dùng kế hoạch đã bị thay thế.
    if plans and "f2.q.plan_pct" in fields:
        progress = fields["f2.q.plan_pct"]
        if any("điều chỉnh" in r["name"] or r["name"] == "Tổng doanh thu"
               and progress.get("chi_tieu_ke_hoach") == "Doanh thu" for r in plans):
            progress.update(state="missing", value=None, reason="Thiếu số thực hiện cùng phạm vi với kế hoạch.")
    nim_nam(out["fields"], bundle)
    if "roe_display" in p and out.get("mau_trang") is not None:
        out["mau_trang"]["roe_ttm"] = p["roe_display"]
    if "f2.peer.table" in fields and (tab := fields["f2.peer.table"].get("value")):
        if (out.get("mau_trang") or {}).get("roe_ttm") is None and tab.get("subject") and out.get("family") != "bank":
            tab["subject"]["roe"] = None
    for key in ("doi_khuyen_nghi", "diem_khuyen_nghi", "nhan_theo_diem", "do_tin_du_lieu", "bang5_file"):
        out.pop(key, None)
    out["trang_thai_phat_hanh"] = dict(nhan_hien_thi=p["rating"], duoc_phat_hanh=False, che_do="draft")
    out["provisional"] = ["PROVISIONAL · references/tham-so-v2.json"]
    if p["rating"] != label.WATCH_LABEL:
        out["quyet_dinh_phat_hanh"] = dict(chan_khuyen_nghi=p["rating"] == KDG, ly_do_chan=p["kdg_reasons"])
    review = out.get("ra_soat") or {}
    for key in ("truoc", "sau"):
        review.pop(key, None)
    # Giữ bằng chứng rà soát, bỏ câu kết luận định giá được tạo cho lượt G87.
    for key in ("hop", "luu_y"):
        if isinstance(review.get(key), list):
            review[key] = [line for line in review[key] if not re.search(
                r"giá mục tiêu|giá trị cơ bản|điểm (đạt|từ)|khuyến nghị", str(line), re.I)]
    charts = out.setdefault("bang_bieu", {})
    charts["bang5"] = table["dong"]
    for r in out["fields"]:
        if r["code"] == "f2.rec.history":
            r["value"] = [e for e in r.get("value") or [] if e.get("source") == "acbs-web" or
                          e.get("published") is True or e.get("date") == p["data_date"]]
            charts["bang7"] = r["value"]
        if r["code"] == "f2.rec.revision":
            r.update(value=None, state="missing", reason="Đối chiếu theo lịch sử công bố trong dữ liệu định giá.")
    # Bản phát lại không được mang điểm giá của lượt nháp cũ vào Hình 2.
    line = []
    for r in sorted(charts.get("bang7") or [], key=lambda e: e["date"]):
        tp = num(r.get("tp"))
        factor = factor_after(p["corporate_actions"], r["date"])
        if tp and factor:
            line.append(dict(date=r["date"], tp_original=tp, tp_adjusted=tp/factor, adjustment_factor=1/factor))
    for r in out["fields"]:
        if r["code"] == "f2.chart.px24m" and r.get("value"):
            r["value"]["targets"] = line
    for point in charts.get("hinh2") or []:
        point["tp"] = next((e["tp_adjusted"] for e in reversed(line) if e["date"] <= point["date"]), None)
        if point["date"] == p["data_date"]:
            point["tp"] = p["tp"]
    return out


def free_float_pct(market):
    """Bundle trước phiên bản 2 lưu RTD5/RTD3, chưa có trường phần trăm."""
    if "free_float_pct" in market:
        return num(market["free_float_pct"])
    ratio = num(market.get("free_float_ratio"))
    if ratio is not None and 0 <= ratio <= 1 and (market.get("ratio_date") or "") <= market.get("price_date", ""):
        return ratio * 100
