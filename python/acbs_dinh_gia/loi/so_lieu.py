"""Đọc dữ liệu đã công bố, quy đổi theo kỳ và trả chỉ tiêu trên mỗi cổ phiếu."""
import calendar
import math
import re
import csv
import json
import datetime as dt
from ..cau_hinh import CFG, P


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def rows(path):
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def num(v):
    try:
        x = float(v)
    except (ValueError, TypeError):
        return None
    return x if math.isfinite(x) and not isinstance(v, bool) else None


def horizon(day):
    return dt.date.fromisoformat(day) + dt.timedelta(days=365)


def weights(day):
    """Trọng số của hai năm trong cửa sổ bốn quý trọn."""
    end = horizon(day)
    q = (end.month - 1) // 3
    if end.month % 3 == 0 and end.day == calendar.monthrange(end.year, end.month)[1]:
        q += 1
    return {f"{y}F": w for y, w in ((end.year - 1, 1 - q / 4), (end.year, q / 4)) if w}


def forward(series, w):
    if all(num(series.get(k)) is not None for k in w):
        return sum(num(series[k]) * v for k, v in w.items())
    return None


def _bao_cao_cua_ky(available, q, date):
    # Kỳ 5 là báo cáo năm. Ưu tiên số năm nếu đã có, sau đó đến quý IV cùng ngày chốt.
    if q.endswith("Q5"):
        return available(q[:4], date) or available(q[:4] + "Q4", date)
    return available(q, date)


def _chenh_lech_hom_nay(available, q, date, value, capital, amount):
    """Chênh lệch vốn FIIN so với báo cáo tại ngày chốt. Coi là 0 khi FIIN vẫn dùng vốn của quý trước."""
    if amount >= 0:
        return amount
    # Khi chuyển kỳ, FIIN đôi lúc vẫn trả vốn chưa tăng của quý trước (SHB).
    y, quarter = int(q[:4]), min(4, int(q[-1]))
    prior = available(f"{y}Q{quarter - 1}" if quarter > 1 else f"{y - 1}Q4", date)
    total, minority = num(prior.get("equity_total")), num(prior.get("minority_bs"))
    if (num(prior.get("charter_capital")) == capital and None not in (total, minority)
            and round(total - minority - value, 6) == 0):
        return 0
    return amount


def von_gop_moi(market, reports, period):
    """Vốn góp mới (tỷ đồng) FIIN đã cộng vào vốn chủ nhưng báo cáo L1 chưa ghi nhận. None nếu không có.

    Đối chiếu từng phiên cùng số cổ phiếu (RTD3) với kỳ FIIN. Vốn điều lệ L1 quyết định khi nào dừng cộng.
    `reports` tính bằng tỷ đồng, số cổ phiếu tính bằng cổ phiếu, mệnh giá bằng đồng.
    """
    rule = CFG["von_gop_moi"]
    if not rule["bat"]:
        return None
    n, eq, price = (num(market.get(k)) for k in ("shares_outstanding", "equity_fiin_bn", "price"))
    day = market.get("ratio_date")
    if not re.fullmatch(r"\d{4}Q[1-4]", period or "") or market.get("price_date", day) != day:
        return None
    books = {r["period"]: r for r in reports}
    dates = market.get("bs_public_dates") or {}

    def available(key, date):
        row = books.get(key, {})
        start = row.get("available_date") or dates.get(key)
        return row if not start or start <= date else {}

    charter = num(available(period, day).get("charter_capital")) if day else None
    if None in (charter, n, eq, price) or min(charter, n, price) <= 0:
        return None
    # Số cổ phiếu theo vốn điều lệ đã khớp số lưu hành thì không có vốn mới.
    if charter * 1e9 / rule["menh_gia"] >= n * (1 - rule["dung_sai_co_phieu"]):
        return None
    return _tim_von_moi(market, available, day, n, eq, price, charter, rule)


def _tim_von_moi(market, available, day, n, eq, price, charter, rule):
    """Đi từ phiên mới nhất về trước, trả khoản vốn chênh đầu tiên đủ lớn và có giá phát hành hợp lý."""
    par = rule["menh_gia"]
    # Lịch sử trong bundle xếp mới nhất trước, dừng ngay khi RTD3 thay đổi.
    history = market.get("equity_fiin_history") or []
    current_gap = None
    for date, q, value, px in history:
        if not date or date > day or not re.fullmatch(r"\d{4}Q[1-5]", q or ""):
            continue
        if date == day:
            value, px = eq, price
        if value is None or not px or px <= 0:
            continue
        row = _bao_cao_cua_ky(available, q, date)
        gross, mi, capital = (num(row.get(k)) for k in ("equity_total", "minority_bs", "charter_capital"))
        if None in (gross, mi, capital) or capital <= 0:
            continue
        book = gross - mi
        extra = n - capital * 1e9 / par
        amount = round(value - book, 6)
        if date == day:
            current_gap = _chenh_lech_hom_nay(available, q, date, value, capital, amount)
        elif capital != charter or current_gap not in (None, 0, amount):
            # Không chuyển nguyên khoản cũ khi L1 đã ghi nhận một phần vốn.
            continue
        if book <= 0 or extra <= 0 or amount <= book * rule["nguong_von"]:
            continue
        if not rule["gia_toi_thieu"] <= amount * 1e9 / extra <= px * rule["gia_toi_da_tren_thi_gia"]:
            continue
        return amount


def bvps_bds(day, current, series, model):
    """Vốn cuối năm của L1 đã xét cổ tức và vốn mới. Làm tròn từng năm như công cụ định giá."""
    years = [f"{int(day[:4]) + i}F" for i in range(2)]
    values = [num(series.get(y)) for y in years]
    if not model["publishable"]:
        return None
    if None in values:
        return None
    book = round(forward({y: round(x, 2) for y, x in zip(years, values)}, weights(day)), 6)
    floor = CFG["bat_dong_san"]["san_so_voi_hien_tai"]
    if current / 3 <= book <= 3 * current and book >= round(current * floor, 6):
        return book


def tang_truong(so_nam):
    """CAGR trên tối đa 5 năm có lợi nhuận dương đã công bố trước ngày chốt."""
    pts = sorted((int(y), v) for y, v in so_nam.items() if v and v > 0)[-P["nam"]:]
    if len(pts) < 2:
        return P["thieu"]
    (a, x), (b, y) = pts[0], pts[-1]
    return max(P["san"], min(P["tran"], (y / x)**(1 / (b - a)) - 1))
