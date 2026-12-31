"""Đọc CSV FIIN đã chốt ngày, ghép quý còn thiếu và trả lịch sử năm, quý cùng số dư đầu kỳ.

Nhận `<mã>_is.csv`, `<mã>_bs.csv`, `<mã>_cf.csv` (đồng). `History` trả bảng theo kỳ ("2025", "2026Q3") và số dư
theo dòng chỉ tiêu trong `cau_hinh/*_lines.json`. Nhãn kỳ: bốn ký tự là năm, có "Q" là quý.
"""

from datetime import date
from functools import lru_cache
from pathlib import Path
import json
import logging
import re
import pandas as pd

LOG = logging.getLogger("acbs_dinh_gia")
SUFFIX = {"INCOME_STATEMENT": "is", "BALANCE_SHEET": "bs", "CASH_FLOW": "cf", "STX_FSC_NOTEBANK": "notes"}
NO_NHOM_2_DEN_5 = ["NOB41", "NOB42", "NOB43", "NOB44"]
MONTHS = {1: 3, 2: 3, 3: 3, 4: 3, 5: 12, 6: 6, 9: 9}
TOL = 1e6  # Dung sai lệch cân đối và số âm, đồng.
# Bù dòng con duy nhất bị trống bằng phần chênh so với dòng tổng, nếu phần chênh không quá 30% dòng tham chiếu.
BU_DONG_TRONG_TOI_DA = 0.30
# Phần lệch tổng tài sản hoặc nguồn vốn dồn vào dòng "chưa phân loại" nếu không quá 10% tổng.
BU_CHUA_PHAN_LOAI_TOI_DA = 0.10


class ThieuDuLieu(ValueError):
    """Thiếu căn cứ để tính L1 cho mã này."""


class ThieuSoLieu(ThieuDuLieu):
    """Thiếu đầu vào dự phóng. Các lỗi kiểm tra số liệu vẫn dùng ThieuDuLieu."""


@lru_cache
def config(name):
    return json.loads(Path(__file__).with_name("cau_hinh").joinpath(name + ".json").read_bytes())


def data_contract(family):
    """Bảng và cột FIIN cần lấy. Bảng có `optional` thiếu thì mô hình vẫn chạy."""
    return config("bank_data" if family == "bank" else "nonfinancial_data")


def fiscal_year(label):
    return int(label[:4])


def shift_label(label, n):
    if len(label) == 4:
        return str(int(label) + n)
    y, q = divmod(int(label[-1]) - 1 + n, 4)
    return f"{fiscal_year(label) + y}Q{q + 1}"


def matching_prior(label):
    return shift_label(label, -1 if len(label) == 4 else -4)


def period_days(label):
    if len(label) == 4:
        return 365
    y, q = fiscal_year(label), int(label[-1])
    return (date(y + q // 4, 3 * (q % 4) + 1, 1) - date(y, 3 * q - 2, 1)).days


def year_quarters(year):
    return [f"{year}Q{i}" for i in range(1, 5)]


def ngay_cuoi_quy(label):
    """"2026Q2" -> "2026-06-30"."""
    return f"{label[:4]}-{('03-31', '06-30', '09-30', '12-31')[int(label[-1]) - 1]}"


def year_days(year):
    return sum(map(period_days, year_quarters(year)))


def ten_cot(ten):
    """Bảng thuyết minh đặt tên cột kiểu "YearReport", đổi về "YEAR_REPORT" như các bảng khác."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])", "_", ten).upper()


def read(path, ma, spec):
    codes = spec["item_columns"]
    cols = [spec["id_column"], *spec["metadata_columns"], *codes]
    frame = pd.read_csv(path)
    if not set(cols) <= set(frame):
        raise ThieuSoLieu(f"Thiếu cột trong {path.name}")
    df = frame[cols].rename(columns=ten_cot)
    cols = list(df.columns)
    df["LENGTH_SERIES"] = df.LENGTH_SERIES.fillna(df.LENGTH_REPORT.map(MONTHS))
    keys = ["YEAR_REPORT", "LENGTH_REPORT"]
    df = df.dropna(subset=keys + ["STATUS", "END_DATE", "LENGTH_SERIES"])
    for k in keys + ["STATUS", "LENGTH_SERIES"]:
        df[k] = df[k].astype(int)
    df = df[df.LENGTH_REPORT.map(MONTHS) == df.LENGTH_SERIES].copy()
    if not df.TICKER.eq(ma).all():
        raise ThieuDuLieu(f"Sai mã trong {path.name}")
    for k in ["UPDATE_DATE", "START_DATE", "END_DATE"]:
        df[k] = pd.to_datetime(df[k], utc=True, format="mixed")
    df = (
        df[df.STATUS == 1]
        .sort_values(["UPDATE_DATE", cols[0]], ascending=False)
        .drop_duplicates(keys)
        .sort_values(keys)
    )
    return df.set_index(keys)[codes].apply(pd.to_numeric).astype(float), (
        df.END_DATE - df.START_DATE
    ).dt.days.add(1).to_numpy()


def flows(frame):
    # Ưu tiên hiệu hai kỳ luỹ kế, sau đó trừ các quý đã biết. EPS không cộng dồn.
    out = {}
    for year, group in frame.groupby(level=0):
        rows = {n: r for (_, n), r in group.iterrows()}

        def add(q, x):
            x.loc[x.index.intersection(["ISA23", "ISA24"])] = float("nan")
            rows[q] = x

        for q, hi, lo in [(3, 9, 6), (4, 5, 9)]:
            if q not in rows and hi in rows and lo in rows:
                add(q, rows[hi] - rows[lo])
        size = 0
        while size != len(rows):
            size = len(rows)
            for total, last in [(6, 2), (9, 3), (5, 4)]:
                qs = range(1, last + 1)
                missing = set(qs) - rows.keys()
                if total in rows and len(missing) == 1:
                    (q,) = missing
                    add(q, rows[total] - sum(rows[k] for k in qs if k != q))
        out.update({f"{year}Q{q}": x for q, x in rows.items() if q <= 4})
    return pd.DataFrame(out, index=frame.columns).T.sort_index()


def _doc_thuyet_minh(folder, ma, table, spec):
    """Bảng thuyết minh theo (năm, kỳ), None khi không có tệp hoặc tệp sai. Không dừng mã vì bảng này."""
    path = Path(folder) / f"{ma.lower()}_{SUFFIX[table]}.csv"
    if not path.exists():
        return None
    try:
        return read(path, ma, spec)[0]
    except (ValueError, KeyError, TypeError) as loi:
        LOG.warning("Bỏ thuyết minh %s: %s: %s", path.name, type(loi).__name__, loi)
        return None


class History:
    def __init__(self, folder, ma, family):
        base = "bank" if family == "bank" else "nonfinancial"
        self.bs = config(base + "_bs")
        self.lines = config(base + "_lines")
        self.tables = {}
        self.thuyet_minh = None
        for table, spec in data_contract(family).items():
            if spec.get("optional"):
                self.thuyet_minh = _doc_thuyet_minh(folder, ma, table, spec)
                continue
            key = SUFFIX[table].upper()
            path = Path(folder) / f"{ma.lower()}_{key.lower()}.csv"
            if not path.exists():
                raise ThieuSoLieu(path.name)
            frame, days = read(path, ma, spec)
            annual = frame.loc[frame.index.get_level_values(1) == 5].droplevel(1).rename(index=str)
            if key == "BS":
                quarter = frame.loc[[n in (1, 2, 3, 5) for y, n in frame.index]].copy()
                quarter.index = [f"{y}Q{min(n, 4)}" for y, n in quarter.index]
            else:
                quarter = flows(frame)
            self.tables[key] = {"Q": quarter, "Y": annual}
            if key == "IS":
                reported = {f"{y}Q{n}": v for (y, n), v in zip(frame.index, days)}
                self.days = pd.Series({q: reported.get(q, period_days(q)) for q in quarter.index})
        if not self.periods_by("Y") or not self.periods_by("Q"):
            raise ThieuSoLieu("Thiếu năm gốc hoặc quý đã công bố")
        self.origin = self.periods_by("Y")[-1]
        self.ytd = [q for q in self.periods_by("Q") if fiscal_year(q) == int(self.origin) + 1]

    def flows(self, key="IS", freq="Q"):
        if key not in self.tables:
            return pd.DataFrame(index=self.tables["IS"][freq].index)
        return self.tables[key][freq]

    def periods_by(self, freq):
        return list(self.flows("IS", freq).index)

    def no_nhom_2_den_5(self, quy):
        """Nợ nhóm 2 đến 5 cuối quý (đồng) theo thuyết minh, None khi thiếu. Số cuối quý có thể nằm ở báo cáo quý,
        báo cáo lũy kế 6, 9 tháng hoặc báo cáo năm. Mỗi nhóm nợ lấy số có ở kỳ dài nhất."""
        tm = self.thuyet_minh
        if tm is None:
            return None
        ky = [(fiscal_year(quy), n) for n in {1: (1,), 2: (2, 6), 3: (3, 9), 4: (4, 5)}[int(quy[-1])]]
        bang = tm.loc[[k for k in ky if k in tm.index], NO_NHOM_2_DEN_5]
        tong = float(bang.ffill().iloc[-1].sum()) if len(bang) else 0.0
        return tong if tong > 0 else None

    def totals(self, bal):
        return tuple(
            sum(bal[k] for k, v in self.bs.items() if (v["side"] == "asset") == a) for a in (True, False)
        )

    def opening(self, period, strict=True):
        row = self.flows("BS", "Y" if len(period) == 4 else "Q")
        if period not in row.index:
            raise ThieuSoLieu(period)
        row = row.loc[period]
        out, blank = {}, set()
        for k in self.bs:
            terms = self.lines[k][-1]
            vals = [s * float(row[c]) for s, c in terms if pd.notna(row.get(c))]
            out[k] = sum(vals)
            if terms and not vals:
                blank.add(k)
        for parent in sorted({v["parent"] for v in self.bs.values() if v.get("parent")}):
            members = [k for k, v in self.bs.items() if v.get("parent") == parent]
            missing = blank.intersection(members)
            gap = row.get(parent, float("nan")) - sum(out[k] for k in members)
            ref = row.get("BSA53" if parent in ("BSA1", "BSA23") else parent)
            if len(missing) == 1 and pd.notna(ref) and TOL < gap <= BU_DONG_TRONG_TOI_DA * abs(ref):
                out[missing.pop()] = float(gap)
        for side, code, value in zip(("assets", "resources"), ("BSA53", "BSA96"), self.totals(out)):
            gap = row[code] - value
            k = "unclassified_" + side
            if k in out and TOL < abs(gap) <= BU_CHUA_PHAN_LOAI_TOI_DA * abs(row[code]):
                out[k] = float(gap)
            elif strict and (pd.isna(gap) or abs(gap) > TOL):
                raise ThieuDuLieu(f"Lệch {code} kỳ {period}")
        return out

    def history(self, freq, periods, lines):
        src = pd.concat([self.flows(k, freq) for k in ("IS", "CF", "BS")], axis=1).reindex(periods)
        data = {}
        for k in lines:
            terms = self.lines.get(k, [[]])[-1]
            parts = [src[c] * s for s, c in terms if c in src]
            data[k] = pd.concat(parts, axis=1).sum(axis=1, min_count=1) if parts else float("nan")
        return pd.DataFrame(data, index=periods).T
