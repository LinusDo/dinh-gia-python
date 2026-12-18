"""Suy ra quý riêng lẻ còn thiếu của IS/CF từ số lũy kế (6T, 9T, cả năm).

Lỗi dữ liệu nguồn (owner 2026-12-01, ví dụ BID 2025): nguồn có Q1, Q2, Q4 nhưng quý 3 chỉ có số lũy kế 9 tháng
(LENGTH_REPORT = 9), không có LENGTH_REPORT = 3. Chuỗi quý thiếu 2025Q3 nên mô hình không dự phóng được các quý sau đó.

Quy tắc: số lũy kế = tổng các quý cấu thành (6T = Q1+Q2; 9T = Q1+Q2+Q3; cả năm = Q1+Q2+Q3+Q4). Một quý thiếu được
suy ra khi một phương trình lũy kế chỉ còn đúng MỘT ẩn số; lặp đến khi hết suy ra được (ví dụ có 6T thiếu Q1 và Q2: không suy ra).
- Chỉ áp cho dòng (flow) IS và CF; số dư BS không suy ra được bằng hiệu.
- Mã theo cổ phiếu (EPS...) không cộng được: để trống (trống khác 0). Ô nguồn trống: kết quả trống.
- Không bao giờ ghi đè quý đã công bố; dòng suy ra gắn `derived = True` và có ghi chú nguồn để công bố.
- Chỉ dùng kỳ đã kết thúc trong chính dữ liệu truyền vào (không đoán kỳ chưa có số lũy kế).
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd

from quick_model.data.raw_loader import RawStatement
from quick_model.periods import quarter_bounds

# số lũy kế -> các quý cấu thành
CUMULATIVE = {6: (1, 2), 9: (1, 2, 3), 5: (1, 2, 3, 4)}
CUM_NAME = {6: "lũy kế 6T", 9: "lũy kế 9T", 5: "cả năm"}
FLOW_STATEMENTS = ("IS", "CF")
# quý = hiệu hai số lũy kế liên tiếp: (số lũy kế dài, số lũy kế ngắn)
DIFFERENCE = {3: (9, 6), 4: (5, 9)}


def derive_missing_quarters(r: RawStatement, per_share_codes: set[str] | frozenset[str] = frozenset()) -> tuple[RawStatement, list[dict]]:
    """Trả (RawStatement đã thêm dòng quý suy ra, danh sách ghi chú). Không đổi gì khi không thiếu quý hoặc không đủ dữ kiện."""
    if r.statement not in FLOW_STATEMENTS or r.frame.empty:
        return r, []
    frame, notes, new_rows = r.frame, [], []
    codes = list(r.codes)
    blank = [c for c in codes if c in per_share_codes]
    for (ticker, year), grp in frame.groupby(["ticker", "fiscal_year"], sort=False):
        by_len = {int(row["length_report"]): row for _, row in grp.iterrows()}
        have_q = {q for q in (1, 2, 3, 4) if q in by_len}
        if have_q == {1, 2, 3, 4}:
            continue
        vals = {q: by_len[q][codes].to_numpy(dtype=float) for q in have_q}
        source = {q: "công bố" for q in have_q}
        def add(q: int, value: np.ndarray, src: str, used: list) -> None:
            if blank:
                value = value.copy()
                value[[codes.index(c) for c in blank]] = np.nan
            vals[q], source[q] = value, src
            row = used[0].copy()
            row["length_report"], row["length_series"] = q, 3
            start, end, _ = quarter_bounds(f"{int(year)}Q{q}")
            row["start_date"], row["end_date"] = pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC")
            row["public_date"] = max(u["public_date"] for u in used)
            row["update_date"] = max(u["update_date"] for u in used)
            row["is_audit"] = bool(all(bool(u["is_audit"]) for u in used))
            for c, v in zip(codes, value):
                row[c] = v
            row["derived"] = True
            new_rows.append(row)
            notes.append({"ticker": ticker, "period": f"{int(year)}Q{q}", "from": src, "statement": r.statement,
                          "audited": bool(row["is_audit"]), "blank_codes": len(blank)})

        progress = True
        while progress:
            progress = False
            # (a) hiệu hai số lũy kế liên tiếp: Q3 = 9T − 6T, Q4 = cả năm − 9T (không cần Q1, Q2 riêng lẻ)
            for q, (hi, lo) in DIFFERENCE.items():
                if q not in vals and hi in by_len and lo in by_len:
                    add(q, by_len[hi][codes].to_numpy(dtype=float) - by_len[lo][codes].to_numpy(dtype=float),
                        f"{CUM_NAME[hi]} − {CUM_NAME[lo]}", [by_len[hi], by_len[lo]])
                    progress = True
            # (b) số lũy kế = tổng các quý cấu thành, còn đúng một quý chưa biết
            for cum in (6, 9, 5):
                if cum not in by_len:
                    continue
                comps = CUMULATIVE[cum]
                unknown = [q for q in comps if q not in vals]
                if len(unknown) != 1:
                    continue
                q = unknown[0]
                known = sum(vals[k] for k in comps if k != q)  # NaN lan truyền: ô trống không thành 0
                parts = " − ".join(("Q%d" % k) if source[k] == "công bố" else ("Q%d suy ra" % k) for k in comps if k != q)
                add(q, by_len[cum][codes].to_numpy(dtype=float) - known, f"{CUM_NAME[cum]} − {parts}" if parts else CUM_NAME[cum],
                    [by_len[cum]] + [by_len[k] for k in comps if k != q and k in by_len])
                progress = True
    if not new_rows:
        return r, []
    out = frame.assign(derived=False)
    add = pd.DataFrame(new_rows)[list(out.columns)]
    for c in ("record_id", "fiscal_year", "length_report", "length_series", "status"):
        add[c] = add[c].astype(out[c].dtype)
    for c in ("start_date", "end_date", "public_date", "create_date", "update_date"):
        add[c] = pd.to_datetime(add[c], utc=True)
    add["is_audit"] = add["is_audit"].astype(object)
    out = pd.concat([out, add], ignore_index=True)
    out = out.sort_values(["fiscal_year", "length_report"]).reset_index(drop=True)
    return replace(r, frame=out), notes
