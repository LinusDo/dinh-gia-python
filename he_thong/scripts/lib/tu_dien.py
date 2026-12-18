"""Đọc từ điển theo ngành, kiểm và thay cụm ngay trong ô chữ."""
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import unicodedata

REFERENCES = Path(__file__).resolve().parents[2] / "references"
SAC_THAI = REFERENCES / "sac-thai.json"
RONG = "chua_phan_nhom"
CHO_TRONG = {"<SO>", "<PT>", "<KY>", "<MA>"}
NGAT = {"và", "hoặc", "của", "trong", "tại", "với", "theo", "từ", "cho", "đến", "là", "có",
        "đã", "sẽ", "đang", "không", "được", "do", "khi", "nhờ", "này", "năm", "quý",
        "tăng", "giảm", "đạt", "lên", "xuống", "vẫn", "còn", "tiếp", "ghi"}
_MARK = r"\[(?:S|N)\d+(?:\s*,\s*(?:S|N)?\d+)*\]"
_KY = (r"(?<!\w)(?:Q[1-4]\s*[/.-]?\s*(?:20)?\d{2}|[1-4]Q\s*[/.-]?\s*(?:20)?\d{2}"
       r"|20\d\d\s*Q[1-4]|\d{1,2}T\s*[/.-]?\s*20\d\d|20\d\d[FAE]"
       r"|\d{1,2}/\d{1,2}/20\d\d|\d{1,2}/20\d\d)(?!\w)")
_SO = r"[+−-]?\d+(?:[.,]\d+)*"
_CHU = rf"(?:[^\W\d_][{chr(0x300)}-{chr(0x36F)}]*)+"
_TACH = re.compile(rf"(?P<dau_nguon>{_MARK})|(?P<cho><(?:SO|PT|KY|MA)>)|(?P<ky>{_KY})"
                   rf"|(?P<pt>{_SO}\s*%)|(?P<so>{_SO})"
                   rf"|(?P<chu>(?i:P/[BES]|EV/EBITDA|[A-Z]{{2}}\d(?=\b))\b|{_CHU})"
                   r"|(?P<ngat>[\r\n]|[^\s])", re.IGNORECASE)
_DONG_KHUNG = re.compile(r"^(?:\||#{1,6}(?:\s|$)|\*{0,2}(?:nguồn|source)\s*:)", re.I)
_BE = 31_500
_NHAC = 1_500
TIEU_DE = "TỪ ĐIỂN VIẾT"


def duong_dan_du_lieu(path, *, can_co=None):
    """Ưu tiên dữ liệu đi kèm. Máy kiểm có thể trỏ tới kho chờ duyệt."""
    moc = path / can_co if can_co else path
    kho = os.environ.get("RT_DU_LIEU_CHO_DUYET")
    if kho and not moc.is_file():
        return Path(kho) / path.name
    return path


THU_MUC = duong_dan_du_lieu(REFERENCES / "tu-dien", can_co="chung.json")


def chuan(text):
    return unicodedata.normalize("NFC", text).casefold()


@dataclass(frozen=True, slots=True)
class Tu:
    chu: str
    dang: str
    dau: int
    cuoi: int


def tach(text, ma=(), cat_so=False):
    """Từng dãy âm tiết, giữ vị trí trong chữ gốc. Dấu câu và dấu nguồn ngắt dãy."""
    day = []
    for m in _TACH.finditer(text):
        loai = m.lastgroup
        dang = {"ky": "<KY>", "pt": "<PT>", "so": "<SO>"}.get(loai)
        if loai in {"dau_nguon", "ngat"} or (cat_so and dang):
            if day:
                yield day
                day = []
            continue
        goc = m[0]
        chu = goc if loai == "cho" else chuan(" ".join(goc.split()))
        if loai == "chu" and goc in ma and goc.isupper():
            dang = "<MA>"
        day.append(Tu(chu, dang or chu, m.start(), m.end()))
    if day:
        yield day


def khoa(text):
    return tuple(t.chu for day in tach(text) for t in day)


def loi_van(text):
    """Che bảng Markdown, tiêu đề, nguồn và khối mã. Giữ chỗ để trích cụm gốc."""
    out, rao = [], None
    for line in text.splitlines(keepends=True):
        s = line.lstrip()
        if m := re.match(r"^(`{3,}|~{3,})", s):
            mark = m[0]
            if rao is None:
                rao = mark
            elif mark[0] == rao[0] and len(mark) >= len(rao) and not s[len(mark):].strip():
                rao = None
        elif rao is None and not _DONG_KHUNG.match(s):
            out.append(line)
            continue
        out.append(re.sub(r"[^\r\n]", " ", line))
    return "".join(out)


@lru_cache(maxsize=None)
def _doc(path):
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def nganh_cua_snap(snap):
    return snap.get("sector_key") or snap.get("forecast_sector_key") or snap.get("runtime_sector_key")


def _nhom(directory, sector_key):
    chung = _doc(directory / "chung.json")
    sector_key = sector_key or RONG
    return chung, chung.get("anh_xa_nhom", {}).get(sector_key, sector_key)


def _nap(directory, sector_key):
    chung, nhom = _nhom(directory, sector_key)
    an_toan = Path(nhom).name == nhom and nhom not in {".", ".."}
    nganh = _doc(directory / "nganh" / f"{nhom}.json") if an_toan else {}
    return chung, nganh


def nap(sector_key):
    """Các mục chung và mục của nhóm ngành tương ứng."""
    chung, nganh = _nap(THU_MUC, sector_key)
    return chung.get("muc", []) + nganh.get("muc", [])


def tu_noi():
    return tuple(w for nhom in _doc(SAC_THAI).get("tu_noi", {}).get("nhom", {}).values() for w in nhom)


def bien_the_bien_dong(cum):
    return _doc(SAC_THAI).get("bien_the_bien_dong", {}).get(cum, cum)


def _them(cay, chu, muc, loai=None, da_duyet=False):
    day = list(tach(chu))
    if len(day) != 1:
        return
    nut = cay
    for tu in day[0]:
        nut = nut.setdefault(tu.chu, {})
    nut.setdefault(None, []).append((muc, loai, da_duyet))


@lru_cache(maxsize=None)
def _chi_muc(directory, sector_key):
    chung, nganh = _nap(directory, sector_key)
    cay, mau = {}, defaultdict(list)
    dau = {tuple(x.split()) for x in chung.get("tu_dau", []) + nganh.get("tu_dau", [])}
    dai_nhat = max(map(len, dau), default=0)
    entries = chung.get("muc", []) + nganh.get("muc", [])
    cam = {khoa(cum) for muc in entries if muc["trang_thai"] == "duyet" for cum in muc.get("bien_the_cam", [])}
    for muc in entries:
        lop = muc["lop"]
        _them(cay, muc["cum"], muc, "cam" if lop == "C" else None)
        if lop == "A":
            tu = khoa(muc["cum"])
            for n in range(1, min(len(tu), dai_nhat) + 1):
                if tu[:n] in dau and tu not in cam:
                    mau[tu[:n]].append(muc["cum"])
            for alt in muc.get("bien_the_cam", []):
                _them(cay, alt, muc, "bien_the", muc["trang_thai"] == "duyet")
            for alt in muc.get("bien_the_canh_bao", []):
                _them(cay, alt, muc, "bien_the")
    return cay, dau, dai_nhat, mau, frozenset(chung.get("ma", []))


def _khop(cay, day, i):
    """Khớp dài nhất. Khi bằng nhau, ưu tiên biến thể cấm đã duyệt rồi đến tên chuẩn."""
    nut = [cay]
    tim = None
    for j in range(i, len(day)):
        tu = day[j]
        nut = [n[k] for n in nut for k in dict.fromkeys((tu.chu, tu.dang)) if k in n]
        if not nut:
            break
        muc = [x for n in nut for x in n.get(None, ())]
        if muc:
            tim = j + 1, max(muc, key=lambda x: (x[2], x[1] is None, x[0]["trang_thai"] == "duyet", x[0]["lop"] == "A"))
    return tim


def _dau(day, i, dau, n):
    for j in range(min(n, len(day) - i), 0, -1):
        key = tuple(t.chu for t in day[i:i+j])
        if key in dau:
            return key
    return ()


@lru_cache(maxsize=4096)
def _gan(chu, ds):
    xep = sorted(set(ds), key=lambda x: (-SequenceMatcher(None, chuan(x), chu).ratio(), x))
    return xep[:3]


def _muc(text, day, i, j, lop, loai, goi_y, tu_sua=False):
    a, b = day[i].dau, day[j - 1].cuoi
    return {"cum": text[a:b], "lop": lop, "loai": loai, "goi_y": goi_y[:3], "tu_sua": tu_sua}, a, b


def _phat_hien(text, sector_key, cfg, directory, *, ngoai=True):
    cay, dau, n, mau, ma = _chi_muc(directory, sector_key)
    for day in tach(loi_van(text), ma):
        i = 0
        while i < len(day):
            if tim := _khop(cay, day, i):
                j, (muc, loai, da_duyet) = tim
                if loai:
                    goi = [muc["cum"]] if loai == "bien_the" else muc.get("thay_the", [])
                    if canh := muc.get("ngu_canh_thay_the"):
                        trai = day[i - 1].dang if i else "<DAU>"
                        phai = day[j].dang if j < len(day) else "<CUOI>"
                        if [trai, phai] not in canh:
                            goi = []
                    # Chỉ thay chữ. Giữ nguyên mọi số, kỳ, mã và dấu nguồn của ô.
                    phep = (da_duyet if loai == "bien_the" else muc["trang_thai"] == "duyet" or cfg.get("tu_sua_ung_vien"))
                    phep = phep and muc.get("cho_tu_sua", True)
                    giu_so = (len(goi) == 1 and not any(c in goi[0] for c in CHO_TRONG) and
                              all(t.dang not in CHO_TRONG or
                                  (loai == "bien_the" and muc["trang_thai"] == "duyet" and t.dang == "<SO>")
                                  for t in day[i:j]) and
                              (loai == "bien_the" and muc["trang_thai"] == "duyet" or not re.search(r"\d", goi[0])))
                    found, a, b = _muc(text, day, i, j, muc["lop"], loai, goi, bool(phep and giu_so))
                    if loai == "bien_the":
                        found["da_duyet"] = da_duyet
                    yield found, a, b
                i = j
                continue
            head = _dau(day, i, dau, n) if ngoai else ()
            if head:
                j = i + len(head)
                while (j < min(len(day), i + 6) and day[j].chu not in NGAT and day[j].dang not in CHO_TRONG
                       and not _dau(day, j, dau, n) and not _khop(cay, day, j)):
                    j += 1
                if j - i >= 2:
                    cum = " ".join(t.chu for t in day[i:j])
                    yield _muc(text, day, i, j, "A", "ngoai_tu_dien", _gan(cum, tuple(mau[head])))
                    i = j
                    continue
            i += 1


def _cau_hinh(cfg):
    if cfg is None:
        from .van_phong import cau_hinh
        cfg = cau_hinh().get("tu_dien", {})
    return cfg


def kiem(text, sector_key, *, cfg=None, thu_muc=None):
    """Các phát hiện theo thứ tự xuất hiện, với cụm trích nguyên văn."""
    cfg = _cau_hinh(cfg)
    if not cfg.get("bat"):
        return []
    return [m for m, _, _ in _phat_hien(text, sector_key, cfg, thu_muc or THU_MUC)]


def chan(muc):
    return (muc["lop"] == "C" and muc["loai"] == "cam"
            or muc["lop"] == "A" and muc["loai"] == "bien_the" and muc.get("da_duyet", False))


def sua(text, sector_key, *, cfg=None):
    """Thay một lượt các cụm có ánh xạ một-một được phép. Giữ nguyên chữ ngoài cụm."""
    cfg = _cau_hinh(cfg)
    if not cfg.get("bat"):
        return text
    out, vi_tri = [], 0
    for muc, a, b in _phat_hien(text, sector_key, cfg, THU_MUC, ngoai=False):
        if muc["tu_sua"]:
            moi = muc["goi_y"][0]
            if text[a].isupper():
                moi = moi[:1].upper() + moi[1:]
            out.extend((text[vi_tri:a], moi))
            vi_tri = b
    return "".join(out) + text[vi_tri:]


def _xep(muc, lop):
    # Tuần tự ưu tiên mục ngành, rồi lấy các mục chung có nhiều dẫn chứng.
    return sorted((m for m in muc if m["lop"] == lop),
                  key=lambda m: (not m.get("thay_the") if lop == "C" else m["trang_thai"] != "duyet",
                                 -m["so_tai_lieu"], -m["so_ctck"], m["cum"]))


def loi_nhac(sector_key, toi_da=_NHAC):
    """Chọn thuật ngữ, tối đa 15 khung và các cách thay đã có cho đúng ngành."""
    chung, nganh = _nap(THU_MUC, sector_key)
    a, b, c = [], [], []
    for lop, (ds, gioi_han) in zip("ABC", ((a, 8), (b, 15), (c, 12))):
        for muc in _xep(nganh.get("muc", []), lop) + _xep(chung.get("muc", []), lop):
            cum = muc["cum"]
            if lop == "C" and muc.get("thay_the") and not muc.get("ngu_canh_thay_the"):
                cum += " → " + " / ".join(muc["thay_the"])
            if cum not in ds:
                ds.append(cum)
                if len(ds) == gioi_han:
                    break

    tu_noi_goi = "Từ nối " + " · ".join(", ".join(ds) for ds in chung.get("tu_noi", {}).get("nhom", {}).values())

    def dong():
        return "\n".join([TIEU_DE] + [nhan + " " + " · ".join(ds) for nhan, ds in
                         (("Thuật ngữ", a), ("Cách viết", b), ("Cụm cần tránh", c)) if ds]
                         + ([tu_noi_goi] if chung.get("tu_noi") else []))

    while a or b or c:
        text = dong()
        if len(text.encode()) <= toi_da:
            return text
        # Giữ đủ 10 khung nếu còn chỗ, chia dung lượng còn lại cho A và C.
        lon = max((ds for ds in (a, c, b) if ds and (ds is not b or len(b) > 10)),
                  key=lambda ds: sum(len(x.encode()) for x in ds), default=b)
        lon.pop()
    return ""


def goi(pack, sector_key):
    if not _cau_hinh(None).get("bat") or not pack.get("slots"):
        return []
    block = pack.get("prompt_block") or {}
    text = block.get("variable")
    if isinstance(text, str) and (nhac := loi_nhac(sector_key)):
        block["variable"] = text + "\n\n" + nhac
        return [{"rule": "tu_dien_loi_nhac"}]
    return []


def vua_goi(data, do_lon, sector_key):
    """Thu ngắn riêng phần từ điển theo dung lượng còn lại của kết quả role_pack."""
    text = data.get("prompt_variable")
    if not isinstance(text, str):
        return
    goc, dau, _ = text.rpartition("\n\n" + TIEU_DE)
    if not dau or do_lon(data) < _BE:
        return
    data["prompt_variable"] = goc
    du = _BE - 1 - do_lon(data)
    # JSON mã hoá thêm ký tự xuống dòng và có thể có dấu ngoặc kép trong cụm trích.
    while du > 0 and (nhac := loi_nhac(sector_key, min(_NHAC, du))):
        data["prompt_variable"] = goc + "\n\n" + nhac
        thua = do_lon(data) - _BE + 1
        if thua <= 0:
            return
        du -= thua
    data["prompt_variable"] = goc
