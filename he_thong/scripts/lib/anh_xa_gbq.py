"""anh_xa_gbq — đọc và kiểm bảng ánh xạ biến bối cảnh → bảng/cột GBQ (G2 của kế hoạch nối GBQ, 09/12/2026, PROVISIONAL).

Tệp references/boi-canh/anh-xa-gbq.json là chỗ duy nhất ghi biến của danh mục (bien-so.json) lấy số từ bảng nào: mỗi biến một dòng
{id, kieu, bang, cot, loc, ma, khoa, trong_so, ten, don_vi, don_vi_chu, he_so, tan_suat, nguon_in, lan, ...} (nghĩa từng trường: khoá
"truong" của tệp). lib/the_gbq.py (kiểu bundle: VN-Index, dầu, vàng, tỷ giá đọc từ tệp bundle) và lib/boi_canh_gbq_mo_rong.py (các kiểu
truy vấn GBQ ngoài bundle) lấy bảng, cột, khoá lọc, đơn vị, nguồn in ra, làn từ tệp; code chỉ giữ cách tính của từng kiểu.

Cách thêm một bảng mới của team Data: thêm MỘT dòng kiểu "chuoi" vào "bien" của tệp, ví dụ
  {"id": "vm.cpi", "kieu": "chuoi", "bang": "data-prod-cura.MACRO.CPI", "cot": "CPI_YOY", "cot_ngay": "KY", "loc": "KHU_VUC = 'VN'",
   "tre_ngay": 10, "ten": "CPI so với cùng kỳ", "don_vi": "%", "don_vi_chu": "%", "he_so": 1, "tan_suat": "tháng",
   "nguon_in": "GBQ MACRO.CPI (GSO)", "lan": "ban_quyen"}
`id` phải là biến của danh mục; biến đã có dòng kiểu khác (ví dụ số đại diện từ ngân hàng niêm yết) thì sửa chính dòng đó (một biến một
kiểu). Kiểu "chuoi": một giá trị mỗi kỳ (`cot` × `he_so`, ngày ở `cot_ngay`); code lấy kỳ gần nhất có trên GBQ trước ngày dữ liệu (ngày
của kỳ cộng `tre_ngay` không sau ngày dữ liệu), so cùng kỳ năm trước (đơn vị % thì chênh điểm %), xu hướng 12 tháng. Làn "noi_bo": số chỉ
vào bản ghi lập luận (noi:<id>), không in ra bài. Mã đơn vị mới (chưa có ở lib/lap_luan_pack.UNIT, khoá "don_vi" của tệp) lấy chữ ở
`don_vi_chu`, số lẻ ở `so_le` (mặc định 2). Biến cùng nguồn với một biến đã có: {"id": "<biến>", "giong": "<id dòng gốc>"}.
Sau khi sửa tệp: chạy tests/test_anh_xa_gbq.py (kiem: tệp sai thì doc() ném ValueError kèm lỗi).

Lô 6 (09/12/2026, biến bên ngoài theo ngành, PROVISIONAL): thêm kiểu bctc_tong (tổng một dòng BCTC của các mã có số, cùng mẫu với cùng quý
năm trước, chọn quý gần nhất có ít nhất `so_ma_toi_thieu` mã), hq_chenh (hiệu hai giá bình quân cùng tháng của Hải quan TQ; `bang`, `khoa`,
`ma`, `ten_phan` hai phần cách nhau "|": bị trừ | trừ), khoá t15 của hq_vn (TQ xuất sang VN); hq_vn được nhiều dòng một biến (cộng các
dòng: hai chiều, nhiều chương HS). Dòng có `chua_so_cung_ky` (lý do) ghi "chưa so cùng kỳ" khi không so được (gacc_t13 năm 2025 ghi RMB:
không tự quy đổi tiền tệ). Kiểu chuoi có `so_cung_ky` = "chenh" thì so cùng kỳ bằng hiệu cùng đơn vị (chỉ số dị thường như ONI).
"""
import copy
import json
import math
import os

from lib import config

TEP = os.path.join(config.REFERENCES, "boi-canh", "anh-xa-gbq.json")
# Kiểu → khối truy vấn của lib/boi_canh_gbq_mo_rong (None: chuỗi của bundle, lib/the_gbq đọc tệp bundle).
KHOI = {"bundle": None, "ngan_hang": "ngan_hang", "hq_gia": "hai_quan", "hq_vn": "hai_quan", "hq_chenh": "hai_quan",
        "thanh_khoan": "thanh_khoan", "khoi_ngoai": "khoi_ngoai", "boi_thuong": "boi_thuong", "chuoi": "chuoi", "bctc_tong": "bctc_tong"}
LAN = ("ban_quyen", "noi_bo")
TAN_SUAT = ("ngày", "tuần", "tháng", "quý", "năm")
KHOA_NH = ("tin_dung", "cof", "yoea", "npl", "bds")
# Nhãn bảng Hải quan TQ theo kiểu (cột lọc khác nhau: commodity ở t13, t14; hs_section_division ở t15, t16).
KHOA_HQ = {"hq_gia": ("t13", "t14"), "hq_chenh": ("t13", "t14"), "hq_vn": ("t15", "t16")}
NHIEU_DONG = ("hq_gia", "hq_vn")   # kiểu được nhiều dòng một biến (nhiều mặt hàng; hq_vn cộng các dòng)
TACH = "|"   # dấu tách hai phần của dòng hq_chenh (bị trừ | trừ; khoảng trắng hai bên bỏ qua)
CHUOI_BAT_BUOC = ("vnindex", "ty_gia")   # the_gbq luôn dựng VN-Index và đọc tỷ giá
CHUNG = ("id", "kieu", "don_vi", "tan_suat", "nguon_in", "lan")
CAN = {"bundle": ("chuoi", "tep", "cot_tep", "ten"), "ngan_hang": ("bang", "khoa", "ma"), "hq_gia": ("bang", "khoa", "ma", "ten"),
       "hq_vn": ("bang", "khoa", "ma", "ten", "loc"), "thanh_khoan": ("bang", "cot", "cot_ngay", "loc", "ten"),
       "khoi_ngoai": ("bang", "cot", "cot_ngay", "loc", "ten"), "boi_thuong": ("bang", "cot", "ten"),
       "chuoi": ("bang", "cot", "cot_ngay", "ten"), "hq_chenh": ("bang", "khoa", "ma", "ten", "ten_phan"),
       "bctc_tong": ("bang", "cot", "cot_ngay", "cot_cap_nhat", "loc", "so_ma_toi_thieu", "ten", "ten_muc", "doi_tuong", "dai_dien")}
NGUON_THE = ("bctc", "gia", "nganh", "tin", "lich")
KHONG_HE_SO = ("bundle", "hq_gia", "hq_vn", "hq_chenh", "bctc_tong")   # số của tệp bundle, giá chia khối lượng, tăng trưởng: không đổi
# đơn vị bằng he_so
_DA_DOC = {}


def _giai(rows):
    """Dòng có `giong` lấy mọi trường còn thiếu của dòng gốc cùng id (một tầng)."""
    goc = {r.get("id"): r for r in rows if not r.get("giong")}
    out = []
    for r in rows:
        g = r.get("giong")
        out.append(dict(goc.get(g) or {}, **r) if g else dict(r))
    return out


def phan_chenh(r):
    """[(khoá bảng, bảng, mặt hàng, nhãn), (...)] hai phần (bị trừ, trừ) của dòng hq_chenh; dòng sai thì ít hơn hai phần."""
    ps = [str(r.get(f) or "").split(TACH) for f in ("khoa", "bang", "ma", "ten_phan")]
    if any(len(p) != 2 for p in ps):
        return []
    return [tuple(x.strip() for x in t) for t in zip(*ps)]


def _nhom(r):
    """[(khoá nhóm, (bảng, điều kiện lọc))] của dòng: các dòng cùng khoá nhóm phải cùng bảng (và cùng điều kiện lọc) vì chung một câu
    truy vấn. hq_chenh: mỗi phần thuộc nhóm của bảng phần đó."""
    k = r.get("kieu")
    if k in ("hq_gia", "hq_vn"):
        return [(("hq", r.get("khoa")), (r.get("bang"), r.get("loc")))]
    if k == "hq_chenh":
        return [(("hq", kh), (b, r.get("loc"))) for kh, b, _, _ in phan_chenh(r)]
    return [((k, None), (r.get("bang"), r.get("loc")))] if k in ("ngan_hang", "thanh_khoan", "khoi_ngoai", "boi_thuong") else []


def kiem(d):
    """Lỗi của nội dung tệp ánh xạ (rỗng = đạt)."""
    if not isinstance(d, dict) or not isinstance(d.get("bien"), list):
        return ["tệp ánh xạ thiếu danh sách 'bien'"]
    loi = []
    so_goc = {}
    for r in d["bien"]:
        if not r.get("giong"):
            so_goc[r.get("id")] = so_goc.get(r.get("id"), 0) + 1
    for r in d["bien"]:
        if r.get("giong") and so_goc.get(r["giong"]) != 1:
            loi.append(f"{r.get('id')}: 'giong' phải trỏ tới đúng một dòng gốc ({r['giong']!r})")
    rows = _giai(d["bien"])
    kieu_cua, nhom, so_dong, goc_chuoi, vai_khoa = {}, {}, {}, {}, {}
    for r in rows:
        i, k = r.get("id"), r.get("kieu")
        loi += [f"{i}: thiếu {f}" for f in CHUNG + CAN.get(k, ()) if r.get(f) in (None, "")]
        if k not in KHOI:
            loi.append(f"{i}: kiểu {k!r} không có")
        if r.get("lan") not in LAN:
            loi.append(f"{i}: làn {r.get('lan')!r} không hợp lệ")
        if r.get("tan_suat") not in TAN_SUAT:
            loi.append(f"{i}: tần suất {r.get('tan_suat')!r} không hợp lệ")
        if r.get("he_so") is not None and (isinstance(r["he_so"], bool) or not isinstance(r["he_so"], (int, float))):
            loi.append(f"{i}: he_so phải là số")
        elif r.get("he_so") not in (None, 1) and (k in KHONG_HE_SO or (k == "ngan_hang" and r.get("khoa") in ("tin_dung", "bds"))):
            loi.append(f"{i}: kiểu {k} không đổi đơn vị bằng he_so (phải 1 hoặc bỏ trống)")
        if k == "ngan_hang":
            v0 = vai_khoa.setdefault(r.get("khoa"), (r.get("ma"), r.get("trong_so"), r.get("he_so")))
            if v0 != (r.get("ma"), r.get("trong_so"), r.get("he_so")):
                loi.append(f"{i}: khoá ngân hàng {r.get('khoa')} khác ma/trong_so/he_so với dòng trước")
        if kieu_cua.setdefault(i, k) != k:
            loi.append(f"{i}: một biến một kiểu ({kieu_cua[i]}, {k})")
        so_dong[i] = so_dong.get(i, 0) + 1
        if k == "bundle":
            if r.get("lan") != "ban_quyen":
                loi.append(f"{i}: kiểu bundle chỉ làn ban_quyen (số của bundle là dữ kiện in được)")
            if not r.get("giong"):
                goc_chuoi[r.get("chuoi")] = goc_chuoi.get(r.get("chuoi"), 0) + 1
        if k == "ngan_hang" and r.get("khoa") not in KHOA_NH:
            loi.append(f"{i}: khoá ngân hàng {r.get('khoa')!r} không có")
        if k == "ngan_hang" and r.get("khoa") != "tin_dung" and not r.get("trong_so"):
            loi.append(f"{i}: thiếu trong_so")
        if k == "boi_thuong" and len(str(r.get("cot") or "").split(" / ")) != 2:
            loi.append(f"{i}: cột bồi thường phải là 'tử / mẫu'")
        if k == "hq_chenh" and len(phan_chenh(r)) != 2:
            loi.append(f"{i}: hq_chenh cần hai phần (bị trừ {TACH} trừ) ở bang, khoa, ma, ten_phan")
        for kh in ([p[0] for p in phan_chenh(r)] if k == "hq_chenh" else [r.get("khoa")]) if k in KHOA_HQ else []:
            if kh not in KHOA_HQ[k]:
                loi.append(f"{i}: khoá bảng {kh!r} không dùng cho kiểu {k} ({', '.join(KHOA_HQ[k])})")
        if k == "bctc_tong" and (isinstance(r.get("so_ma_toi_thieu"), bool) or not isinstance(r.get("so_ma_toi_thieu"), int)
                                 or r["so_ma_toi_thieu"] < 1):
            loi.append(f"{i}: so_ma_toi_thieu phải là số nguyên dương")
        if r.get("so_cung_ky") not in (None, "chenh"):
            loi.append(f"{i}: so_cung_ky {r.get('so_cung_ky')!r} không hợp lệ (bỏ trống hoặc 'chenh')")
        for g, v in _nhom(r):
            nhom.setdefault(g, set()).add(v)
    loi += [f"{i}: {n} dòng (chỉ kiểu {', '.join(NHIEU_DONG)} được nhiều dòng một biến)" for i, n in so_dong.items()
            if n > 1 and kieu_cua[i] not in NHIEU_DONG]
    loi += [f"nhóm {g}: nhiều bảng hoặc điều kiện lọc {sorted(map(str, v))}" for g, v in nhom.items() if len(v) > 1]
    loi += [f"chuỗi {c}: {n} dòng gốc (cần đúng một)" for c, n in goc_chuoi.items() if n != 1]
    loi += [f"thiếu chuỗi bắt buộc {c}" for c in CHUOI_BAT_BUOC if c not in goc_chuoi]
    nh = [r for r in rows if r.get("kieu") == "ngan_hang"]
    if nh:
        thieu = [k for k in KHOA_NH if k not in {r.get("khoa") for r in nh}]
        loi += [f"ngan_hang: thiếu khoá {', '.join(thieu)}"] if thieu else []
        if not thieu:
            v = vai_ngan_hang(nh)
            loi += [f"ngan_hang: trọng số {r['trong_so']!r} của {r['id']} không phải dư nợ hay tiền gửi" for r in nh
                    if r.get("trong_so") and r["trong_so"] not in (v["loans"], v["deposits"])]
    nt = d.get("nguon_the") or {}
    loi += [f"nguon_the.{k}: thiếu nguon_in hoặc làn" for k in NGUON_THE
            if not (nt.get(k) or {}).get("nguon_in") or (nt.get(k) or {}).get("lan") not in LAN]
    if not (nt.get("tin") or {}).get("bang"):
        loi.append("nguon_the.tin: thiếu bang (khối tin của boi_canh_gbq_mo_rong)")
    loi += [f"don_vi.{k}: phải là [chữ, số lẻ]" for k, v in (d.get("don_vi") or {}).items()
            if not (isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and isinstance(v[1], int))]
    return loi


def doc(path=None):
    """Nội dung tệp ánh xạ, dòng `giong` đã giải (bản sao, sửa không ảnh hưởng lần đọc sau); đọc tệp một lần mỗi đường dẫn. Tệp sai thì
    ValueError kèm lỗi của kiem."""
    path = path or TEP
    if path not in _DA_DOC:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        loi = kiem(d)
        if loi:
            raise ValueError(f"{os.path.basename(path)}: " + "; ".join(loi[:10]))
        _DA_DOC[path] = dict(d, bien=_giai(d["bien"]))
    return copy.deepcopy(_DA_DOC[path])


def dong(kieu=None, d=None):
    """Dòng của tệp theo thứ tự tệp; `kieu`: một kiểu hoặc bộ kiểu (None = mọi kiểu)."""
    ks = (kieu,) if isinstance(kieu, str) else kieu
    return [r for r in (d or doc())["bien"] if ks is None or r["kieu"] in ks]


def theo_bien(d=None):
    """{id biến: [dòng]} theo thứ tự tệp."""
    out = {}
    for r in dong(d=d):
        out.setdefault(r["id"], []).append(r)
    return out


def chuoi_bundle(d=None):
    """{tên chuỗi: [dòng]} của kiểu bundle theo thứ tự tệp; dòng đầu là dòng gốc (mục của thẻ vĩ mô), sau đó các biến `giong`."""
    out = {}
    for r in dong("bundle", d):
        out.setdefault(r["chuoi"], [])
        out[r["chuoi"]].insert(len(out[r["chuoi"]]) if r.get("giong") else 0, r)
    return out


def nguon_the(d=None):
    """{khối thẻ: dòng nguồn} của các khối không phải biến danh mục (bctc, gia, nganh, tin, lich)."""
    return (d or doc())["nguon_the"]


def don_vi(d=None):
    """{mã đơn vị: (chữ, số lẻ)} đăng ký thêm vào lib/lap_luan_pack.UNIT: khoá don_vi của tệp, cộng đơn vị của dòng kiểu chuoi."""
    d = d or doc()
    out = {k: tuple(v) for k, v in (d.get("don_vi") or {}).items()}
    for r in dong("chuoi", d):
        out.setdefault(r["don_vi"], (f" {r.get('don_vi_chu') or r['don_vi']}", int(r.get("so_le", 2))))
    return out


def vai_ngan_hang(rows):
    """METRIC_CODE theo vai của khối ngân hàng (dư nợ, tiền gửi, nợ xấu, chi phí vốn, lợi suất, tỷ lệ cho vay BĐS) và vai trọng số của
    từng chỉ số bình quân, từ các dòng kiểu ngan_hang."""
    k = {r["khoa"]: r for r in rows}
    v = {"loans": k["tin_dung"]["ma"], "deposits": k["cof"]["trong_so"], "npl": k["npl"]["ma"], "cof": k["cof"]["ma"],
         "yoea": k["yoea"]["ma"], "re": k["bds"]["ma"]}
    vai = {v["loans"]: "loans", v["deposits"]: "deposits"}
    v["w"] = {c: vai.get(k[c]["trong_so"], "loans") for c in ("npl", "cof", "yoea")}
    return v


def sql_bang(bang):
    """Tên bảng trong SQL (dấu ` bao)."""
    return f"`{bang}`"


def nhan_sql(he_so):
    """Phép đổi đơn vị của cột trong SQL: '' khi hệ số 1, ' / 1eN' khi chia lũy thừa 10, không thì ' * <hệ số>'."""
    h = float(1 if he_so is None else he_so)
    if h == 1:
        return ""
    k = round(-math.log10(h)) if h > 0 else 0
    if k > 0 and math.isclose(h, 10.0 ** -k):
        return f" / 1e{k}"
    return f" * {h!r}"


def doi_chieu_danh_muc(dm, d=None):
    """Id của tệp ánh xạ không có trong danh mục (biến vĩ mô, ngành, doanh nghiệp, chung của ngành); rỗng = khớp."""
    co = {b.get("id") for b in dm.get("vi_mo") or []} | {b.get("id") for b in dm.get("nganh_chung") or []}
    co |= {b.get("id") for b in dm.get("doanh_nghiep") or []}
    co |= {b.get("id") for k in (dm.get("nganh") or {}).values() for b in k.get("bien") or []}
    return sorted({r["id"] for r in dong(d=d)} - co)
