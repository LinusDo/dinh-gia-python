"""Đo giọng máy theo câu. Rút lại mô hình bằng dev/rut_giong_may.py."""
from base64 import b64decode, b64encode
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from heapq import nlargest
import json
from math import exp, fsum, log, sqrt
from pathlib import Path
import re
import unicodedata
from zlib import compress, decompress

from . import tu_dien

REPO = Path(__file__).resolve().parents[2]
THAM_SO = REPO / "references" / "giong-may.json"
KHO_KHUNG = REPO / "references" / "giong-may-khung.json"
PHIEN_BAN = 1
SEED = 19
_MARKER = re.compile(r"\[(?:S|N)\d+(?:\s*[,;]\s*(?:S|N)?\d+)*\]")
_BULLET = re.compile(r"^\s*(?:[•▪●◼➢✓►♦◆" + chr(0xF0A7) + r"*–+-]+\s+|\d+[.)]\s+)")
_PHAN_CHUNG = re.compile(r"\s*↳\s*(?:Phản chứng\s*:\s*)?", re.I)
_NHAN = re.compile(r"^\*\*[^*\n]+?:\*\*\s*")
_HET_CAU = re.compile(r"[.!?…]+[”’\"»)]*(?=\s|$)")
_VIET_TAT = re.compile(r"(?<!\w)(?:TP|Q|P|TS|ThS|Mr|Ms|Dr|vs|v\.v)\.$", re.I)
_BANG = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")
_CHU_THICH_HINH = re.compile(r"^(?:hình|bảng|biểu đồ|đồ thị|figure|table)\s*(?:\d+\s*)?[:.]", re.I)
_CHAN_TRANG = re.compile(
    r"^(?:trang\s+\d+|\d+\s*/\s*\d+|(?:nguồn|source)\s*:.*|trung tâm phân tích|"
    r"phòng phân tích|khối phân tích|báo cáo cập nhật|(?:https?://|www\.)\S+|\S+@\S+|"
    r"ngày dữ liệu\s*:.*|báo cáo do hệ thống tổng hợp từ dữ liệu.*|"
    r"vui lòng xem những công bố thông tin quan trọng ở phần cuối báo cáo này.*)$", re.I)
_PHAP_LY = re.compile(
    r"^(?:khuyến cáo(?:\s+(?:sử dụng|pháp lý|và cam kết|đầu tư)|\s*[:.]?\s*$)|"
    r"tuyên bố (?:miễn (?:trừ|trách nhiệm)|từ chối)|miễn trừ trách nhiệm|hệ thống khuyến nghị|nguyên tắc khuyến nghị|"
    r"xác nhận của chuyên viên|điều khoản sử dụng|các loại khuyến cáo|disclaimer\b|"
    r"(?:báo cáo (?:cập nhật (?:kết quả kinh doanh|kqkd|định giá)|công ty)\s+)?"
    r"(?:bản )?báo cáo này đư\s*ợc (?:lập nhằm mục đích|chu\s*ẩn bị cho m\s*ục đích)|"
    r"chúng tôi đã cố gắng chuyển tải đầy đủ những đánh giá và quan điểm của người phân tích|"
    r"(?:mua|khả quan|trung lập|kém khả quan|bán)\s*:\s*nếu giá mục tiêu)", re.I)
_AM = re.compile(r"<(?:SO|PT|KY|MA)>|[^\W\d_]+")
_SO = r"(?<!\w)[+−-]?\d+(?:[.,]\d+)*"
_KY = re.compile(
    r"(?<!\w)(?:(?:Q[1-4]|[1-4]Q|(?:[1-9]|1[0-2])[TM]|H[12]|[12]H|FY)\s*[/.-]?\s*\d{2,4}[FAE]?"
    r"|(?:19|20)\d{2}\s*Q[1-4]|(?:19|20)\d{2}-\d{1,2}-\d{1,2}"
    r"|(?:19|20)\d{2}[FAE]?(?:[-–](?:19|20)\d{2}[FAE]?)?|\d{1,2}([/.-])\d{1,2}\1\d{2,4}"
    r"|\d{1,2}/(?:19|20)\d{2}|\d{1,2}-Thg\d{1,2}-\d{2,4}"
    r"|quý\s+(?:IV|I{1,3}|[1-4])(?:\s*[/.-]?\s*(?:19|20)\d{2})?"
    r"|(?:tháng|năm)\s+(?:\d{1,2}/(?:19|20)\d{2}|(?:19|20)\d{2}[FAE]?|\d{1,2})"
    r"|\d{1,2}\s+tháng\s+(?:đầu năm|cuối năm)|Q[1-4]|H[12])(?!\w)", re.I)
_PT = re.compile(_SO + r"[ \t]*%")
_SO_THUONG = re.compile(_SO)
_MA = re.compile(r"(?<![\w/])(?:[A-Z][A-Z0-9]{2,4})(?![\w/])")
# Viết tắt chỉ tiêu có thể trùng mã giao dịch. Giữ các chữ này trừ khi là mã chủ thể.
_CHI_TIEU = frozenset("BCTC BVPS CFO CHR CIR CPI DCF DPS EBITDA EBIT EPS ETF GDP ICB LNST LNTT NAV NIM NPL ROA ROE ROIC SSSG USD VND YTD".split())
_NOI = ("chủ yếu nhờ", "trong khi", "do đó", "tuy nhiên", "mặc dù", "đồng thời", "bên cạnh đó",
        "góp phần", "cho thấy", "qua đó", "từ đó", "nhờ", "do", "vì", "nếu", "khi", "nhưng")
_TU_NOI = re.compile(r"\b(?:" + "|".join(_NOI) + r")\b")
_CA_TU = {
    "rủi ro": re.compile(r"\b(?:(?<!phi )rủi ro|phản chứng|bất lợi|sai nếu|dừng lỗ|kết luận [^.]*?\bsai|"
                         r"nếu .+?\b(?:vượt|giảm|tăng|chậm|không|suy yếu|cao hơn|thấp hơn)|có thể .+?\b(?:suy yếu|thua lỗ|trì hoãn))\b"),
    "định giá": re.compile(r"(?<!\w)(?:giá mục tiêu|giá trị (?:cơ bản|hợp lý|nội tại)|định giá|p/[bes]|ev/ebitda|dcf|chiết khấu|tiềm năng tăng giá)(?!\w)"),
    "nguyên nhân": re.compile(r"\b(?:nhờ|do|vì|bởi|nên|xuất phát từ|đến từ|dẫn đến|khiến|giúp|thúc đẩy|kéo (?:tăng|giảm|theo))\b"),
    "kết quả": re.compile(r"\b(?:ghi nhận|đạt|tăng|giảm|hoàn thành|lũy kế|đi ngang|sản lượng|doanh thu|lnst|lntt)\b"),
}
_CACH_SUA = {
    "kết quả": "Đặt chỉ tiêu cạnh kỳ báo cáo, mức thay đổi và mốc so sánh đã có.",
    "nguyên nhân": "Nêu biến thay đổi trước, rồi chỉ rõ biến đó tác động đến chỉ tiêu nào.",
    "đánh giá": "Nêu nhận định cụ thể và đặt căn cứ có sẵn ngay sau nhận định.",
    "rủi ro": "Nêu điều kiện phát sinh và chỉ tiêu chịu ảnh hưởng.",
    "định giá": "Nêu kết quả định giá và căn cứ chọn phương pháp hoặc bội số.",
}
_TEN_CTCK = {"acbs": "ACBS", "agriseco": "Agriseco", "cts": "CTS", "kbsv": "KBSV", "vdsc": "VDSC"}
_TEN_CAU_TRUC = {
    "dai": "độ dài câu", "menh_de": "cách ghép mệnh đề", "so_dau": "số nằm đầu câu",
    "so_giua": "số nằm giữa câu", "so_cuoi": "số nằm cuối câu", "khong_so": "câu không có số",
    "hai_cham": "dấu hai chấm", "cham_phay": "dấu chấm phẩy",
}


def _trong_bang(lines):
    """Nhận cả bảng Markdown không có dấu | ở lề trái."""
    bo = set()
    for i, line in enumerate(lines):
        if _BANG.fullmatch(line):
            bo.update((i - 1, i))
            for j in range(i + 1, len(lines)):
                if "|" not in lines[j]:
                    break
                bo.add(j)
    return bo


def _tach_loi(text):
    """Tách câu và giữ ngữ cảnh của dòng phản chứng."""
    lines = tu_dien.loi_van(text).splitlines()
    bo = _trong_bang(lines)
    for i, line in enumerate(lines):
        if i in bo:
            continue
        s = _NHAN.sub("", _BULLET.sub("", line.strip())).strip()
        if _PHAP_LY.match(s):
            break
        if not s or _CHAN_TRANG.fullmatch(s) or _CHU_THICH_HINH.match(s):
            continue
        for i, part in enumerate(_PHAN_CHUNG.split(s)):
            loai = "rủi ro" if i else None
            dau = 0
            for m in _HET_CAU.finditer(part):
                cuoi = m.end()
                if not _VIET_TAT.search(part[dau:cuoi]):
                    # Dấu nguồn sau dấu chấm vẫn thuộc câu trước.
                    after = part[cuoi:].lstrip()
                    if source := _MARKER.match(after):
                        cuoi = len(part) - len(after) + source.end()
                    if cuoi > dau:
                        cau = part[dau:cuoi].strip()
                        if _PHAP_LY.match(cau):
                            return
                        yield cau, loai
                    dau = cuoi
            if rest := part[dau:].strip():
                if _PHAP_LY.match(rest):
                    return
                yield rest, loai


def tach_cau(text):
    """Tách câu của văn bản đã thành dòng lời. Giữ số và dấu nguồn trong phần trích."""
    return (cau for cau, _ in _tach_loi(text))


def chuan_hoa(cau, cac_ma=(), ma=None):
    """Chuẩn hoá cho phép đo, giữ dấu câu và các chỗ điền có kiểu."""
    s = unicodedata.normalize("NFC", cau)
    s = _MARKER.sub("", s).replace("**", "").replace("__", "")
    s = _MA.sub(lambda m: "<MA>" if m[0] == ma or m[0] in cac_ma and m[0] not in _CHI_TIEU else m[0], s)
    s = _KY.sub("<KY>", s)
    s = _PT.sub("<PT>", s)
    s = _SO_THUONG.sub("<SO>", s)
    s = re.sub(r"\s+([,.;:!?…)])", r"\1", " ".join(s.split()))
    return re.sub(r"<(?:so|pt|ky|ma)>", lambda m: m[0].upper(), s.casefold())


def chuc_nang(chu):
    """Gán chức năng theo ý nổi trội để so câu trong cùng ngữ cảnh."""
    if re.search(r"\b(?:dự (?:kiến|báo|phóng)|chúng tôi (?:kỳ vọng|đánh giá|cho rằng)|triển vọng)\b", chu):
        if not any(mau.search(chu) for nhom, mau in _CA_TU.items() if nhom in ("rủi ro", "định giá", "nguyên nhân")):
            return "đánh giá"
    return next((loai for loai, rx in _CA_TU.items() if rx.search(chu)), "đánh giá")


def _am(chu):
    return _AM.findall(chu)


def _van_xuoi(chu):
    return sum(not w.startswith("<") for w in _am(chu)) >= 3


def _ky_tu(chu):
    return Counter(chu[i:i+n] for n in (3, 4, 5) for i in range(len(chu) - n + 1))


def _dac_trung(chu):
    am = _am(chu)
    noi = Counter(_TU_NOI.findall(chu))
    vi_tri = {min(2, (i * 3) // len(am)) for i, w in enumerate(am) if w in {"<SO>", "<PT>"}}
    cau_truc = {
        "dai": min(len(am), 120) / 40,
        "menh_de": min(12, 1 + len(re.findall(r"[,;:]", chu)) + sum(noi.values())) / 4,
        "so_dau": float(0 in vi_tri), "so_giua": float(1 in vi_tri), "so_cuoi": float(2 in vi_tri),
        "khong_so": float(not vi_tri), "hai_cham": float(":" in chu), "cham_phay": float(";" in chu),
    }
    for k, v in cau_truc.items():
        if v:
            yield "s:" + k, v
    for k in noi:
        yield "n:" + k, 1.0
    cum = Counter(" ".join(am[i:i+n]) for n in (1, 2, 3) for i in range(len(am) - n + 1))
    for dau, dem in (("c:", _ky_tu(chu)), ("a:", cum)):
        norm = sqrt(sum(v * v for v in dem.values()))
        for k, v in dem.items():
            yield dau + k, v / norm


@dataclass(frozen=True, slots=True)
class Cau:
    goc: str
    chuan: str
    nganh: str | None
    loai: str


def cac_cau(text, ma, nganh=None, ma_chu_the=None):
    for goc, loai in _tach_loi(text):
        chuan = chuan_hoa(goc, ma, ma_chu_the)
        if _van_xuoi(chuan):
            yield Cau(goc, chuan, nganh, loai or chuc_nang(chuan))


@dataclass(frozen=True, slots=True)
class MoHinh:
    he_so: dict
    hang_so: float
    nguong: float
    ma: frozenset
    nhom: dict


def _doc(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def nap(path=None):
    return _nap(Path(path) if path is not None else tu_dien.duong_dan_du_lieu(THAM_SO))


@lru_cache(maxsize=1)
def _nap(path):
    d = _doc(path)
    if d is None:
        return None
    if d["phien_ban"] != PHIEN_BAN:
        raise ValueError("Tham số kiểm giọng máy sai phiên bản.")
    return MoHinh(d["he_so"], d["hang_so"], d["nguong"], frozenset(d["ma"]), d["nhom"])


def _tich_chap(chu, mo_hinh):
    return {k: v * mo_hinh.he_so[k] for k, v in _dac_trung(chu) if k in mo_hinh.he_so}


def diem(chu, mo_hinh):
    """Logit của câu đã chuẩn hoá. So ngưỡng trên logit để giữ độ chính xác."""
    return mo_hinh.hang_so + fsum(_tich_chap(chu, mo_hinh).values())


def xac_suat(logit):
    return 1 / (1 + exp(-logit)) if logit >= 0 else exp(logit) / (1 + exp(logit))


@lru_cache(maxsize=1)
def _kho(path):
    return _doc(path) or {}


@dataclass
class ChiMuc:
    cau: list
    idf: dict
    vi_tri: dict

    @classmethod
    def dung(cls, rows):
        dem = [_ky_tu(chu) for _, chu in rows]
        df = Counter(k for v in dem for k in v)
        idf = {k: 1 + log((1 + len(rows)) / (1 + n)) for k, n in df.items()}
        vi_tri = defaultdict(list)
        for i, v in enumerate(dem):
            w = {k: n * idf[k] for k, n in v.items()}
            do_dai = sqrt(fsum(x * x for x in w.values()))
            for k, x in w.items():
                vi_tri[k].append((i, x / do_dai))
        return cls(rows, idf, vi_tri)

    def gan(self, chu, so_luong):
        """TF-IDF 3–5 ký tự trên nhóm ứng viên, cosine của hai véc-tơ chuẩn hoá L2."""
        w = {k: n * self.idf[k] for k, n in _ky_tu(chu).items() if k in self.idf}
        do_dai = sqrt(fsum(x * x for x in w.values()))
        diem = defaultdict(float)
        for k, x in w.items():
            he_so = x / do_dai
            for i, y in self.vi_tri[k]:
                diem[i] += he_so * y
        vi_tri = nlargest(so_luong, diem, key=lambda i: (diem[i], -i))
        if len(vi_tri) < so_luong:
            vi_tri.extend(i for i in range(len(self.cau)) if i not in diem and len(vi_tri) < so_luong)
        return [{"ctck": _TEN_CTCK.get(self.cau[i][0], self.cau[i][0]), "cau": _trich_khung(self.cau[i][1]),
                 "cosine": min(1.0, diem[i])} for i in vi_tri]


def _trich_khung(chu):
    tu = [m for m in re.finditer(r"\S+", chu) if _AM.search(m[0])]
    if len(tu) > 25:
        return chu[:tu[24].end()] + "…"
    return chu


@lru_cache(maxsize=12)
def _chi_muc(path, nganh, loai):
    nen = _kho(path).get(nganh, {}).get(loai)
    if nen:
        return ChiMuc.dung(json.loads(decompress(b64decode(nen))))
    return None


def cau_gan(cau, path=None, so_luong=2):
    """Chỉ tìm trong nhóm ngành và chức năng của câu, trả đoạn trích tối đa 25 chữ."""
    path = Path(path) if path is not None else tu_dien.duong_dan_du_lieu(KHO_KHUNG)
    chi_muc = _chi_muc(path, cau.nganh, cau.loai) if cau.nganh else None
    return chi_muc.gan(cau.chuan, so_luong) if chi_muc else []


def _ly_do(chu, mo_hinh):
    tich = _tich_chap(chu, mo_hinh)
    ket_qua, cum = [], []
    for k in sorted(tich, key=lambda k: (-tich[k], k)):
        if tich[k] <= 0 or len(ket_qua) == 3:
            break
        loai, ten = k.split(":", 1)
        if loai == "s":
            ket_qua.append(_TEN_CAU_TRUC[ten])
        elif not any(ten.strip() in c or c in ten.strip() for c in cum):
            cum.append(ten.strip())
            nhan = {"a": "cụm", "n": "từ nối", "c": "mảnh chữ"}[loai]
            ket_qua.append(f'{nhan} “{ten.strip()}”')
    return ket_qua


def kiem(text, sector_key):
    """Trả riêng từng câu vượt ngưỡng. Văn bản và số gốc chỉ được đọc."""
    if not tu_dien.duong_dan_du_lieu(KHO_KHUNG).is_file():
        return
    mo_hinh = nap()
    if mo_hinh is None:
        return
    nhom = mo_hinh.nhom.get(sector_key, sector_key)
    for cau in cac_cau(text, mo_hinh.ma, nhom):
        if not _cau_pdf(_MARKER.sub("", cau.goc).strip()) and not (
                cau.loai == "rủi ro" and cau.chuan.endswith((".", "!", "?"))):
            continue
        logit = diem(cau.chuan, mo_hinh)
        if logit > mo_hinh.nguong:
            yield {"trich": cau.goc, "diem": xac_suat(logit), "chuc_nang": cau.loai, "khung": cau_gan(cau),
                   "ly_do": _ly_do(cau.chuan, mo_hinh),
                   "goi_y": f"{_CACH_SUA[cau.loai]} Chỉ viết lại câu này, giữ nguyên số và dấu nguồn."}


def mo_ta(m):
    # G18 dùng đầu câu “Cụm” để bộ dựng lời nhắc không trích lại cả ô.
    text = f'Cụm “{m["trich"]}”. văn phong: dấu hiệu giọng máy (VP-GIONG-MAY, G28).'
    if m["ly_do"]:
        text += f' Dấu hiệu gồm {", ".join(m["ly_do"])}.'
    if m["khung"]:
        khung = " / ".join(f'{k["ctck"]} “{k["cau"]}”' for k in m["khung"])
        text += f" Khung tham khảo từ {khung}."
    else:
        text += " Thiếu câu đối chiếu cùng ngành và cùng chức năng."
    return f'{text} {m["goi_y"]}'


# Các bước dưới đây chỉ dùng khi rút lại mô hình và đo trên hai kho.
@dataclass
class Bai:
    nguon: str
    tep: str
    ma: str
    vai: str
    cau: list[Cau]


def _bai_chuyen_vien(ds, ma):
    out = []
    for b in ds:
        cau = [c for c in cac_cau("\n".join(b.cau), ma, b.nhom, b.ma)
               if _cau_pdf(c.goc)]
        out.append(Bai(b.nguon, b.tep, b.ma, "", cau))
    return out


def _cau_pdf(chu):
    """Bỏ nhãn bảng và mảnh bị đứt ở đầu/cuối cột PDF sau bước lọc của G19."""
    s = chu.strip("“\"'(")
    return bool(s and (s[0].isupper() or s[0].isdigit())
                and s.rstrip("”’\"»)").endswith((".", "!", "?", "…"))
                and not re.match(r"^(?:\d+(?:[.,]\d+)*%?\s+){2}", s))


def _loi_f2(path, nhan_vai):
    """Giữ lời ngoài bảng ở từng mục F2, kể cả mục không quy về một vai."""
    chu = path.read_text(encoding="utf-8")
    rows = defaultdict(list)
    vai = "khung-f2"
    # Che bảng và khối mã trước khi gom phần lời theo vai.
    sach = tu_dien.loi_van(chu).splitlines()
    bo = _trong_bang(sach)
    for i, (goc, dong) in enumerate(zip(chu.splitlines(), sach)):
        if goc.startswith("## ") and " · " in goc:
            nhan = goc.partition(" · ")[2].casefold()
            vai = next((v for n, v in nhan_vai.items() if v and nhan.startswith(n)), "khung-f2")
        if i not in bo and dong.strip():
            rows[vai].append(dong)
    return {vai: "\n".join(rows) for vai, rows in rows.items()}


def _bai_ai(root, nam_nhom, ma, rut):
    ds, f2, _, dau_vao = rut.bai_ai(root, nam_nhom)
    out, da_co = [], set()
    for b in ds:
        path = root / b.tep
        if path.name != "answers.json":
            continue
        vai = path.parts[-4]
        values = rut.doc_json(path)
        values = values.get("answers", values)
        # Loại ô lựa chọn như lúc kiểm bài thật, nếu gói tương ứng còn được lưu.
        packs = sorted(path.parents[2].glob("pack/*/stage/sa_pack.json"))
        slots = rut.doc_json(packs[-1]).get("slots") if packs else None
        bo = {s["id"] for s in slots or [] if s.get("choices") is not None}
        cac_loi = [s for k, s in values.items() if k not in bo and isinstance(s, str)]
        cau = [c for s in cac_loi for c in cac_cau(s, ma, b.nhom, b.ma)]
        if cau:
            out.append(Bai(b.nguon, b.tep, b.ma, vai, cau))
            da_co.add((b.nguon, b.ma, vai))

    # F2 bổ sung cho cặp mã–vai còn thiếu, theo cách lấy mẫu G19. Tập đo F2 giữ riêng.
    day_du = []
    for b in f2:
        tat_ca = []
        for vai, chu in _loi_f2(root / b.tep, rut.VAI_F2).items():
            cau = list(cac_cau(chu, ma, b.nhom, b.ma))
            tat_ca.extend(cau)
            if vai != "khung-f2" and (b.nguon, b.ma, vai) not in da_co and cau:
                out.append(Bai(b.nguon, b.tep, b.ma, vai, cau))
        if tat_ca:
            day_du.append(Bai(b.nguon, b.tep, b.ma, "f2", tat_ca))
    return out, day_du, dau_vao


def _chia_ai(ds):
    """Cùng mã ở các nguồn, vai và bản F2 đi cùng một tập. Giữ mẫu kiểm ở từng nguồn."""
    import random

    theo_ma = defaultdict(list)
    for b in ds:
        theo_ma[b.ma].append(b)
    nguon_ma = {k: {b.nguon for b in v} for k, v in theo_ma.items()}
    tong = Counter(k for nguon in nguon_ma.values() for k in nguon)
    muc_tieu = {k: min(n - 1, max(1, round(n / 5))) for k, n in tong.items()}
    ma = sorted(theo_ma)
    random.Random(SEED).shuffle(ma)
    dem = Counter()
    ma_kiem = set()
    for nguon in sorted(tong, key=lambda k: (tong[k], k)):
        for k in ma:
            if dem[nguon] >= muc_tieu[nguon]:
                break
            if k not in ma_kiem and nguon in nguon_ma[k] and all(dem[n] < tong[n] - 1 for n in nguon_ma[k]):
                ma_kiem.add(k)
                dem.update(nguon_ma[k])
    return ([b for k in ma if k not in ma_kiem for b in theo_ma[k]],
            [b for k in ma if k in ma_kiem for b in theo_ma[k]])


def _hoc(cv, ai):
    """Hồi quy logistic L1 dùng thư viện có sẵn trong môi trường rút. Runtime dùng tham số JSON."""
    from itertools import chain
    from sklearn.feature_extraction import DictVectorizer
    from sklearn.linear_model import LogisticRegression

    vec = DictVectorizer()
    cau_cv = [c for b in cv for c in b.cau]
    cau_ai = [c for b in ai for c in b.cau]
    x = vec.fit_transform(dict(_dac_trung(c.chuan)) for c in chain(cau_cv, cau_ai))
    y = [0] * len(cau_cv) + [1] * len(cau_ai)
    fit = LogisticRegression(penalty="l1", solver="liblinear", class_weight="balanced",
                             C=8, random_state=SEED, max_iter=1000, tol=1e-6)
    fit.fit(x, y)
    if max(fit.n_iter_) >= fit.max_iter:
        raise RuntimeError("Hồi quy logistic chưa hội tụ.")
    he_so = {k: round(float(v), 8) for k, v in zip(vec.feature_names_, fit.coef_[0])}
    return {k: v for k, v in he_so.items() if v}, round(float(fit.intercept_[0]), 8)


def chon_nguong(diem_bai):
    """Lấy ngưỡng thấp nhất thoả tỷ lệ qua 98% câu và 99% tài liệu. Điểm bằng ngưỡng được qua."""
    if not diem_bai or not any(diem_bai):
        raise ValueError("Tập kiểm chuyên viên không có câu.")
    diem_cau = sorted((x for bai in diem_bai for x in bai), reverse=True)
    diem_max = sorted((max(bai, default=float("-inf")) for bai in diem_bai), reverse=True)
    return max(diem_cau[len(diem_cau) // 50], diem_max[len(diem_max) // 100])


def _nen_khung(cv):
    by = defaultdict(set)
    for b in cv:
        for c in b.cau:
            if c.nganh and c.nganh != tu_dien.RONG:
                by[c.nganh, c.loai].add((b.nguon, c.chuan))
    kho = defaultdict(dict)
    for (nganh, loai), rows in sorted(by.items()):
        kho[nganh][loai] = b64encode(compress(_json(sorted(rows)).encode("utf-8"), 9)).decode("ascii")
    return kho, sum(map(len, by.values()))


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _ghi_model(path, value):
    # Mỗi mục lớn một dòng để có thể đối chiếu các lần rút mà vẫn giữ tệp nhỏ.
    rows = (f'  {_json(k)}: {_json(v)}' for k, v in value.items())
    path.write_text("{\n" + ",\n".join(rows) + "\n}\n", encoding="utf-8")


def _tom_tat(ds, model, path=None):
    from statistics import median

    thong_ke = defaultdict(Counter)
    mau = []
    for b in ds:
        diem_bai = [(diem(c.chuan, model), c) for c in b.cau]
        for k in (b.nguon, (b.nguon, b.vai)):
            thong_ke[k].update(bai=1, cau=len(diem_bai), gan=sum(d > model.nguong for d, _ in diem_bai),
                                bai_bi_gan=any(d > model.nguong for d, _ in diem_bai))
        mau.extend((d, c, b) for d, c in diem_bai)

    def trich(row):
        d, c, b = row
        return {"nguon": b.nguon, "tep": b.tep, "vai": b.vai, "nganh": c.nganh, "loai": c.loai,
                "cau": c.goc, "diem": xac_suat(d), "logit": d, "ly_do": _ly_do(c.chuan, model),
                "khung": cau_gan(c, path) if path else [], "cach_sua": _CACH_SUA[c.loai]}

    da_gan = nlargest(10, (r for r in mau if r[0] > model.nguong), key=lambda r: r[0])
    da_qua = nlargest(10, (r for r in mau if r[0] <= model.nguong), key=lambda r: r[0])
    kq = {"theo_nguon": {k: thong_ke[k] for k in sorted({b.nguon for b in ds})},
          "theo_vai": {"/".join(k): thong_ke[k] for k in sorted(k for k in thong_ke if isinstance(k, tuple))},
          "gan_diem_cao": [trich(r) for r in da_gan], "qua_diem_cao": [trich(r) for r in da_qua]}
    if path:
        kq["gan_theo_nguon"] = {k: [trich(r) for r in nlargest(10, (r for r in mau if r[2].nguon == k and
                                                                 r[0] > model.nguong), key=lambda r: r[0])]
                                for k in kq["theo_nguon"]}
        cosine, doi_chieu = defaultdict(list), []
        for d, c, b in sorted(mau, key=lambda row: (row[1].nganh or "", row[1].loai)):
            gan = cau_gan(c, path, so_luong=1)
            if gan:
                cosine[b.nguon].append(gan[0]["cosine"])
            doi_chieu.append({"nguon": b.nguon, "tep": b.tep, "vai": b.vai, "nganh": c.nganh, "loai": c.loai,
                              "cau": c.goc, "logit": d, "bi_gan": d > model.nguong, "gan_nhat": gan[0] if gan else None})
        kq["cosine"] = {k: {"co_khung": len(v), "trung_vi": median(v)} for k, v in sorted(cosine.items())}
        kq["doi_chieu"] = doi_chieu
    return kq
