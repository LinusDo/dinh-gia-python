"""Giá mục tiêu theo bài CTCK. Chỉ đọc các mẫu có nhãn rõ trên trang đầu."""
import calendar
import csv
import datetime as dt
import json
from pathlib import Path
import re
from statistics import median
import unicodedata

from lib import config

COT = ("ma", "ngay", "cong_ty", "gia_muc_tieu", "khuyen_nghi")
TEP = "dong-thuan-ctck.csv"
GIA = r"([1-9]\d{0,2}[.,]\d{3})(?![\d.,]\d|\d|%)"
NHAN = r"(mua|bán|trung lập|khả quan|kém khả quan|tích lũy|nắm giữ|tăng tỷ trọng|giảm tỷ trọng)\b"


def lui(ngay, so_thang):
    nam, thang = divmod(ngay.year * 12 + ngay.month - 1 - so_thang, 12)
    return dt.date(nam, thang + 1, min(ngay.day, calendar.monthrange(nam, thang + 1)[1]))


def trich(tep, ma, ngay):
    ct = tep.parent.name.upper()
    try:
        chu = unicodedata.normalize("NFC", " ".join(tep.read_text(encoding="utf-8-sig")[:18000].split()))[:4800]
    except (OSError, UnicodeError):
        return None
    if not re.search(rf"\b{ma}\b", chu[:260]):
        return None
    # Ngày trên tiêu đề khác ngày của kho thì bỏ. Ngày đóng cửa không phải ngày bài.
    moc = re.search(r"Ngày (\d{1,2})(?:/| tháng )(\d{1,2})(?:/| năm )(20\d\d)", chu[:100], re.I)
    if ct == "KBSV":
        moc = re.search(r"\b(\d{1,2})/(\d{1,2})/(20\d\d)\b", chu[:350])
    if moc and tuple(map(int, moc.groups())) != (ngay.day, ngay.month, ngay.year):
        return None
    mau_gia = r"giá mục tiêu \((?:VND|đồng)\) " + GIA
    mau_nhan = r"khuyến nghị:? " + NHAN
    if ct == "VDSC":
        mau_nhan = rf"\(H(?:SX|OSE|NX): {ma}\) " + NHAN
    elif ct == "KBSV":
        mau_gia = r"giá mục tiêu VN[ĐD] *" + GIA
    elif ct == "AGRISECO":
        mau_gia = r"giá mục tiêu:? " + GIA + r" *(?:đồng|đ/cp)"
        mau_nhan = r"khuyến nghị (?:nhà đầu tư )?" + NHAN
    elif ct == "CTS":
        mau_gia = r"giá mục tiêu " + GIA
        mau_nhan = mau_gia + " " + NHAN
    elif ct != "ACBS":
        return None
    gia = {int(re.sub("[.,]", "", m[1])) for m in re.finditer(mau_gia, chu[:3200], re.I)}
    nhan = {m.groups()[-1].capitalize() for m in re.finditer(mau_nhan, chu, re.I)}
    if len(gia) == len(nhan) == 1:
        return ma, ngay.isoformat(), ct, gia.pop(), nhan.pop()


def tong_hop(kho, den_ngay, dich, ma_chon=None):
    """Tên thư mục là CTCK, tên tệp có mã và ngày theo danh mục kho."""
    ket_qua, so_bai = set(), 0
    for tep in sorted(Path(kho).glob("*/*.txt")):
        ten = re.fullmatch(r"([A-Z][A-Z0-9]{2,5})_(\d{8})_.+\.txt", tep.name)
        if not ten or ma_chon and ten[1] not in ma_chon:
            continue
        try:
            ngay = dt.datetime.strptime(ten[2], "%Y%m%d").date()
        except ValueError:
            continue
        if lui(den_ngay, 6) <= ngay <= den_ngay:
            so_bai += 1
            if dong := trich(tep, ten[1], ngay):
                ket_qua.add(dong)
    with open(dich, "w", encoding="utf-8", newline="") as f:
        ghi = csv.writer(f, lineterminator="\n")
        ghi.writerow(COT)
        ghi.writerows(sorted(ket_qua))
    return len(ket_qua), so_bai


def bai(ma, den_ngay):
    rows = []
    tu = lui(den_ngay, 6)
    try:
        with (Path(config.REFERENCES) / TEP).open(encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                if r.get("ma") != ma or not r.get("cong_ty") or not r.get("khuyen_nghi"):
                    continue
                try:
                    ngay = dt.date.fromisoformat(r["ngay"])
                    muc = int(r["gia_muc_tieu"])
                except (KeyError, ValueError, TypeError):
                    continue
                if tu <= ngay <= den_ngay and muc > 0:
                    rows.append(dict(r, gia_muc_tieu=muc))
    except (OSError, UnicodeError, csv.Error):
        return None
    return rows


def doc(ma, den_ngay, folder=None):
    """F2 dùng bản chụp theo mã và ngày, không trộn các phiên bản CSV."""
    if folder is None:
        rows = bai(ma, den_ngay)
    else:
        try:
            data = json.loads((Path(folder) / "dong_thuan_gia.json").read_text(encoding="utf-8"))
            if data["ticker"] != ma or data["data_as_of"] != den_ngay.isoformat():
                return None
            rows = data["rows"]
        except (OSError, KeyError, TypeError, ValueError):
            return None
    tu = lui(den_ngay, 6)
    gia, cong_ty = [], set()
    for r in rows or []:
        if (isinstance(r, dict) and r.get("ma") == ma and tu.isoformat() <= (r.get("ngay") or "") <= den_ngay.isoformat()
                and isinstance(r.get("gia_muc_tieu"), int) and r["gia_muc_tieu"] > 0 and r.get("cong_ty") and r.get("khuyen_nghi")):
            gia.append(r["gia_muc_tieu"])
            cong_ty.add(r["cong_ty"])
    if gia:
        return {"trung_vi": median(gia), "so_bai": len(gia), "so_cong_ty": len(cong_ty),
                "min": min(gia), "max": max(gia), "tu": tu.isoformat(), "den": den_ngay.isoformat()}
