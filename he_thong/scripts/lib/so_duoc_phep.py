"""Số được nhận dù không nằm trong dữ kiện của ô (lô 3, 09/12/2026, [đã ẩn] duyệt "thiếu nguồn là sao thì sửa thôi tại vì data có thế thì
chấp nhận"; PROVISIONAL). role_render bỏ lỗi số của vendor và lỗi A2 của tầng A cho đúng các số này ở đúng ô, ghi bo_qua kèm lý do:

- `nguong_luat_dinh`: ngưỡng luật định (references/nguong-luat-dinh.json: 5% cổ đông lớn, 50% chi phối, 65% thông qua…) khi câu chứa
  từ khoá của ngưỡng đó. Không có từ khoá thì vẫn phải là số của dữ kiện;
- `so_trong_goi`: số in đúng bằng giá trị in của một dữ kiện có trong gói (của ô khác) với đúng một nguồn; ô có tự gắn dấu nguồn
  (auto_marker_slots) thì role_render gắn dấu nguồn đó trước khi kiểm. Chỉ số đáng kể (từ 3 chữ số, có phần thập phân, hay đứng trước
  %), để số nhỏ trùng ngẫu nhiên không được nhận.
Số không có ở đâu cả vẫn trượt như cũ.
Lô 4 (09/12/2026): `phan_loai` xếp loại số ngoài dữ kiện của một ô trước khi render (role_render tự gắn nguồn số trong gói, xét bỏ mệnh
đề chứa số không có ở đâu cả); `theo_o` so cả phần số của giá trị in có đơn vị."""
from functools import lru_cache
import json
import os
import re

from lib import van_phong

TEP = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "references", "nguong-luat-dinh.json")
SO = re.compile(r"(?<![\w\[/-])[-−]?\d[\d.,]*%?")


def _nguong():
    try:
        with open(TEP, encoding="utf-8") as f:
            return json.load(f).get("nguong") or []
    except (OSError, ValueError):
        return []


def _cau(text):
    """Các câu của một ô (tách ở dấu chấm hết câu, chấm phẩy, xuống dòng; không tách ở dấu chấm phân nghìn)."""
    return [c for c in re.split(r"(?<!\d)[.;](?!\d)|\n", str(text or "")) if c.strip()]


def nguong_trong(text):
    """{số chuẩn hoá: nghĩa} các ngưỡng luật định có trong ô, mỗi ngưỡng chỉ khi CÙNG CÂU có từ khoá của nó."""
    out = {}
    bang = _nguong()
    for cau in _cau(text):
        thuong = cau.lower()
        for m in SO.finditer(cau):
            tok = m.group(0)
            if not tok.endswith("%"):
                continue
            s = van_phong.chuan_so(tok)
            for n in bang:
                if s in van_phong.cach_in_nguong(n["so"]) and any(k in thuong for k in n.get("tu_khoa") or []):
                    out[s] = n.get("nghia") or "ngưỡng luật định"
    return out


def dang_ke(tok):
    """Số đáng kể như answer_check: có phần thập phân, từ 3 chữ số trở lên, hay đứng trước %."""
    return tok.endswith("%") or bool(re.search(r"[.,]\d", tok)) or len(re.sub(r"\D", "", tok)) >= 3


def du_kien_goi(pack):
    """{giá trị in: nguồn} các dữ kiện của gói mà mỗi giá trị in chỉ có đúng một nguồn."""
    nguon = {}
    for f in pack.get("facts") or []:
        for disp in {str(f.get("display") or ""), str(f.get("display_abs") or "")} - {""}:
            nguon.setdefault(disp, set()).add(f.get("source"))
    return {d: next(iter(s)) for d, s in nguon.items() if len(s) == 1 and None not in s}


def _phan_so(display):
    """Phần số của một giá trị in ('5.497,1 tỷ đồng' → '5.497,1', '20,9%' → '20,9'); None khi không có."""
    m = SO.search(str(display or ""))
    return van_phong.chuan_so(m.group(0)) if m else None


# Lô 4 (09/12/2026, IDC: ngưỡng tín dụng 15,0% ở th.dieu_kien bị nhận là giá 3 tháng [S11] vì trùng số): số đứng sau từ so sánh hay nằm
# trong ô điều kiện là NGƯỠNG người viết đặt, không phải số liệu: không nhận, không gắn nguồn theo số trùng của một dữ kiện khác.
SO_SANH = re.compile(r"(?:vượt|dưới|trên|quá|tối thiểu|tối đa|ít nhất|không quá)\s*(?:mức\s*|ngưỡng\s*)?$", re.I)
O_NGUONG = re.compile(r"$^")   # không loại theo ô: ô điều kiện có cả số liệu thật (8.616,0 tỷ đồng); chỉ xét từ so sánh trước số


def la_nguong(o, text, start):
    """Số ở vị trí `start` là ngưỡng do người viết đặt: đứng ngay sau từ so sánh (vượt, dưới, trên, quá, tối thiểu, tối đa…)."""
    return bool(SO_SANH.search(str(text or "")[max(0, start - 24):start]))


def theo_o(pack, answers):
    """{ô: {số chuẩn hoá: lý do}} của mọi ô có câu trả lời: ngưỡng luật định và số có trong gói (đúng một nguồn). Lô 4: so cả phần số của
    giá trị in có đơn vị ('5.497,1 tỷ đồng'), vì ZT-72 nêu số không kèm đơn vị chữ; phần số trùng ở nhiều nguồn thì không nhận."""
    goi = {van_phong.chuan_so(d): src for d, src in du_kien_goi(pack).items()}
    phan = {}
    for f in pack.get("facts") or []:
        for disp in {str(f.get("display") or ""), str(f.get("display_abs") or "")} - {""}:
            k = _phan_so(disp)
            if k:
                phan.setdefault(k, set()).add(f.get("source"))
    for k, srcs in phan.items():
        if len(srcs) == 1 and None not in srcs:
            goi.setdefault(k, next(iter(srcs)))
    nguon_boi_canh = {f.get("source") for f in pack.get("facts") or [] if f["id"].startswith("bc.")}
    out = {}
    for o, text in (answers or {}).items():
        if not isinstance(text, str):
            continue
        muc = {s: "nguong_luat_dinh" for s in nguong_trong(text)}
        sach = re.sub(r"\[S\d+(?:\s*[,;]\s*S\d+)*\]", " ", text)
        for m in SO.finditer(sach):
            s = van_phong.chuan_so(m.group(0))
            if s not in muc and dang_ke(m.group(0)) and s in goi and not la_nguong(o, sach, m.start()) and (
                    o != "th.dieu_kien" or goi[s] not in nguon_boi_canh):
                muc[s] = "so_trong_goi"
        for a, b, _ in cac_so_du_phong(pack, text):
            muc.pop(van_phong.chuan_so(text[a:b]), None)
        if muc:
            out[o] = muc
    return out


# ------------------------------------------------------------------------------------------------------------ lô 4: số ngoài dữ kiện
def _bang(v, le, f, tol=1e-9):
    """Số (giá trị v, `le` chữ số lẻ) bằng giá trị in của dữ kiện f như ZT-72 so: cùng số chữ số lẻ, cùng giá trị tuyệt đối."""
    pr = f.get("printed") or {}
    pv, pd = pr.get("value"), pr.get("decimals")
    return isinstance(pv, (int, float)) and pd == le and abs(abs(v) - abs(pv)) <= tol * max(1.0, abs(pv))


def _gan(v, le, f):
    """Số gần bằng giá trị in của dữ kiện f (khác số chữ số lẻ hay làm tròn khác): không chắc là số ngoài dữ kiện."""
    pv = (f.get("printed") or {}).get("value")
    return isinstance(pv, (int, float)) and abs(abs(v) - abs(pv)) <= 0.5 * 10 ** (-le) + 1e-9


def phan_loai(pack, slot, text, nguong_o=()):
    """Lô 4 (09/12/2026; IDC th.dieu_kien 08/12 có 8,0% ngoài dữ kiện): các số liệu của một ô (van_phong.so_lieu, cả phần ↳ Phản chứng)
    KHÔNG phải giá trị in của dữ kiện mà ô được trích (so như ZT-72), mỗi số một dict {so, dau, cuoi, loai, nguon, hien_thi}:
    - loai "nguong": ngưỡng ý 7 của ô (`nguong_o`: cách in ngưỡng, van_phong.nguong_theo_o) hay ngưỡng luật định có từ khoá cùng câu;
      được nhận, không sửa;
    - "trong_goi": giá trị in của đúng một nguồn trong gói, số đáng kể (dang_ke): được nhận (theo_o), role_render gắn nguồn khi số chưa
      có dấu nguồn nào sau nó trong câu;
    - "gan_giong": trùng hay gần bằng dữ kiện của gói mà không rõ một nguồn, hay số không đáng kể: để lỗi như cũ;
    - "khong_co": không gần bằng dữ kiện nào của gói, không là ngưỡng: role_render xét bỏ mệnh đề chứa số."""
    facts = pack.get("facts") or []
    by_id = {f["id"]: f for f in facts}
    allowed = [by_id[x] for x in list(slot.get("must_cite") or []) + list(slot.get("may_cite") or []) if x in by_id]
    luat = nguong_trong(text)
    out = []
    wrong = {a: message for a, _, message in cac_so_du_phong(pack, text)}
    for tok, a, b, v, le in van_phong.so_lieu(text):
        if a in wrong:
            out.append({"so": tok.strip(), "dau": a, "cuoi": b, "nguon": None, "hien_thi": None, "loai": "sai_du_phong"})
            continue
        if any(_bang(v, le, f) for f in allowed):
            continue
        s = van_phong.chuan_so(tok)
        muc = {"so": tok.strip(), "dau": a, "cuoi": b, "nguon": None, "hien_thi": None}
        if s in set(nguong_o or ()) or s in luat:
            out.append(dict(muc, loai="nguong"))
            continue
        dung = [f for f in facts if _bang(v, le, f)]
        srcs = {f.get("source") for f in dung}
        if dung and len(srcs) == 1 and None not in srcs and dang_ke(tok.strip()) and (
                slot["id"] != "th.dieu_kien" or not any(f["id"].startswith("bc.") for f in dung)):
            hien = next((d for f in dung for d in (str(f.get("display") or ""), str(f.get("display_abs") or ""))
                         if d and text.startswith(d, a)), tok.strip())
            out.append(dict(muc, loai="trong_goi", nguon=next(iter(srcs)), hien_thi=hien))
        elif dung or any(_gan(v, le, f) for f in facts):
            out.append(dict(muc, loai="gan_giong"))
        else:
            out.append(dict(muc, loai="khong_co"))
    return out


KY_DU_PHONG = re.compile(r"\b20\d{2}F\b", re.I)
KY_NAM = re.compile(r"\b20\d{2}[AF]?\b", re.I)
MOC_SO_SANH = re.compile(r"\b(?:từ|so với)\s+(?:mức\s+)?", re.I)
CHI_PHI = {"provision", "fin_expense", "fin_expense_other", "interest_expense", "sga", "selling_exp", "ga_exp", "opex", "tax"}
TY_LE = {"nim", "roe", "roa", "cir", "npl", "margin", "net_margin", "nii_scale", "credit_growth",
         "revenue_growth", "npat_growth"}
MUC_NGANH = re.compile(r"\b(?:trung vị|bình quân|toàn) (?:của )?(?:ngành|nhóm|[0-9]+ ngân hàng)\b", re.I)
SO_MUC_TIEU = {"gia", "pb", "pe"}
BIEN_DU_PHONG = {
    "net_margin": r"biên (?:LNST|lợi nhuận sau thuế)(?: công ty mẹ)?|biên lợi nhuận ròng",
    "nii_viet_tat": r"NII",
    "revenue_growth": r"tăng trưởng doanh thu",
    "npat_growth": r"tăng trưởng (?:LNST|lợi nhuận sau thuế)(?: công ty mẹ)?",
    "toi": r"(?:tổng )?thu nhập hoạt động",
    "tin_dung": r"tín dụng(?=\s+(?:tăng|giảm|ở mức|đạt))",
    "credit_cost": r"chi phí tín dụng",
    "ppop": r"lợi nhuận trước (?:chi phí )?dự phòng",
    "tong_du_phong": r"(?:LNST|lợi nhuận sau thuế) (?:của )?cổ đông (?:công ty )?mẹ",
    "lien_doanh": r"lãi/lỗ liên doanh liên kết",
    "other_profit": r"lợi nhuận khác|thu nhập khác ròng",
    "credit_growth": r"tăng trưởng tín dụng",
}
TRUONG_DU_PHONG = {
    "is.net_revenue": "revenue", "is.npat_parent": "tong", "is.pbt": "pbt",
    "is.toi": "toi", "is.nii": "nii", "is.provision_expense": "provision",
    "is.gross_profit": "gross_profit", "is.selling_expense": "selling_exp",
    "is.admin_expense": "ga_exp", "is.financial_expense": "fin_expense", "is.financial_income": "fin_income",
    "is.jv_associates": "jv_income", "is.net_fee_income": "net_fee", "is.ppop": "ppop",
    "is.other_profit": "other_profit",
    "ratio.npat_parent_growth": "npat_growth", "ratio.revenue_growth": "revenue_growth",
    "ratio.credit_growth": "credit_growth", "ratio.credit_cost": "credit_cost",
    "ratio.gross_margin": "margin", "ratio.net_margin": "net_margin",
    "ratio.nim": "nim", "ratio.cir": "cir", "ratio.roe": "roe",
    "ratio.eps": "eps", "ratio.bvps": "bvps", "mult.pe": "pe", "mult.pb": "pb",
}
DON_VI_QUY_DOI = {"nghìn tỷ đồng": ("tỷ đồng", 1000), "triệu đồng": ("tỷ đồng", 0.001)}


@lru_cache(maxsize=1)
def _chi_tieu_du_phong():
    from lib import du_kien

    extra = "|".join(rf"(?P<{key}>\b(?:{pattern})\b)" for key, pattern in BIEN_DU_PHONG.items())
    return re.compile(extra + "|" + du_kien.MAU_CHI_TIEU_SO.pattern + r"|(?P<loi_nhuan_chung>\blợi nhuận\b)", re.I)


def thanh_phan_lai_gop(cau):
    """Nhận diện phần thay đổi lãi gộp, không dùng cho mức doanh thu hay biên."""
    text = cau.casefold()
    if not re.search(r"(?:lợi nhuận|lãi) gộp", text) or "ngành" in text:
        return None
    if re.search(r"phần đóng góp từ doanh thu(?: thuần)? vào (?:lợi nhuận|lãi) gộp", text):
        return "revenue"
    if re.search(r"biên (?:lợi nhuận )?gộp.*làm (?:giảm|tăng) (?:lợi nhuận|lãi) gộp", text):
        return "margin"
    if re.search(r"doanh thu(?: thuần)?(?: tăng| giảm)? (?:sẽ )?(?:đóng góp|làm lợi nhuận gộp|làm (?:tăng|giảm)(?: thêm)? (?:lợi nhuận|lãi) gộp)", text):
        return "revenue"
    if re.search(r"biên (?:lợi nhuận )?gộp.*(?:đóng góp|làm lợi nhuận gộp|(?:lợi nhuận|lãi) gộp (?:dự kiến )?(?:tăng thêm|giảm bớt))", text):
        return "margin"
    return None


def tach_lai_gop(a, b, goc, moi):
    if None in (a, b, goc, moi) or a <= 0 or b <= 0:
        return {}
    scale = (b - a) * goc / a
    return {"revenue": scale, "margin": moi - goc - scale, "total": moi - goc}


def _lai_gop_nam(records):
    series = {r["code"]: r["value"] for r in records if isinstance(r.get("value"), dict)}
    rev = series.get("f2.fin.is.net_revenue", {})
    gp = series.get("f2.fin.is.gross_profit", {})
    out = {}
    for ky in gp:
        if not KY_DU_PHONG.fullmatch(ky):
            continue
        year = str(int(ky[:4]) - 1)
        old = year + ("F" if year + "F" in gp else "A")
        out[ky] = tach_lai_gop(rev.get(old), rev.get(ky), gp.get(old), gp[ky])
    return out


def _sai_so_du_phong(pack, text):
    """Đối chiếu số năm F với đúng chỉ tiêu, kỳ, phạm vi, đơn vị và nguồn của lượt hiện hành."""
    from lib import du_kien

    f2 = pack.get("f2")
    mau_ky = KY_DU_PHONG.pattern if f2 else du_kien.NAM_F
    if not pack.get("luot_du_phong") or not re.search(mau_ky, text, re.I):
        return
    metric_re = _chi_tieu_du_phong()

    def ten(m):
        return {"nii_viet_tat": "nii", "tin_dung": "credit_growth", "tong_du_phong": "tong",
                "lien_doanh": "jv_income"}.get(m.lastgroup, m.lastgroup)

    current = {}
    for f in pack.get("facts") or []:
        p = str(f.get("period") or "").upper()
        if f.get("tool") != "z2_document" or not KY_DU_PHONG.fullmatch(p):
            continue
        nghia = f.get("nghia") or du_kien.thuoc_tinh(f)
        if not nghia or nghia.get("pham_vi") not in (None, "doanh_nghiep"):
            continue
        field = f["id"].removeprefix("z2.").rsplit(".", 1)[0]
        metric = TRUONG_DU_PHONG.get(field)
        if metric:
            current.setdefault(metric, []).append(f)

    contributions = {}
    previous_end, context_years = 0, ()
    for sentence in re.finditer(r"[^;\n]+?(?:[.!?](?=\s|$)|(?=[;\n]|$))", text):
        cau = sentence[0]
        all_years = list(KY_DU_PHONG.finditer(cau))
        lead = text[previous_end:sentence.start()]
        previous_end = sentence.end()
        if "\n" in lead or re.match(r"\s*(?:\*\*|[-–]\s|\d+\.\s)", cau):
            context_years = ()
        implied = context_years
        ky_khac = re.search(rf"{du_kien.QUY}|{du_kien.LUY_KE}|\b12 tháng tới\b", cau, re.I) or KY_NAM.search(cau)
        if all_years:
            context_years = tuple(sorted({y[0].upper() for y in all_years}))
        elif ky_khac or not (re.search(mau_ky, cau, re.I) or implied and (f2 or MOC_SO_SANH.search(cau))):
            continue
        nums = du_kien._cac_so(cau)
        component = thanh_phan_lai_gop(cau)
        impact = re.search(r"\blàm (giảm|tăng) (?:lợi nhuận|lãi) gộp", cau, re.I) if component else None
        metric = None
        period = None
        for i, (tok, a, b, value, decimals) in enumerate(nums):
            start = nums[i - 1][2] if i else 0
            end = nums[i + 1][1] if i + 1 < len(nums) else len(cau)
            before, after = cau[start:a], cau[b:end]
            if i:
                before = MOC_SO_SANH.split(before)[-1]
            # Năm ở mốc sau “từ” hay “so với” thuộc vế so sánh.
            so_sanh = MOC_SO_SANH.search(after)
            if so_sanh:
                after = after[:so_sanh.start()]
            before = re.split(r",\s+(?:rồi|sau đó)\b", before, maxsplit=1, flags=re.I)[-1]
            units = du_kien._don_vi_cau(cau, b, tok)
            if re.search(r"\bgiá trị cơ bản(?: của \w+)?(?: là| đạt)?\s*$", before, re.I) and units == "đồng":
                # Kiểm với giá trị định giá, không gán đơn vị đồng/cp cho LNST năm.
                metric, period = "gia", None
                continue
            sector = MUC_NGANH.search(before)
            truoc_chi_tieu = before
            if matches := list(metric_re.finditer(before)):
                new_metric = ten(matches[-1])
                if new_metric != metric:
                    period = None
                metric = new_metric
                before = before[matches[-1].end():]
            if not units or KY_NAM.fullmatch(tok.strip()) and cau[b:b+1].upper() == "F":
                continue
            if not metric or metric in SO_MUC_TIEU or metric == "loi_nhuan_chung":
                continue
            after_metric = metric_re.search(after)
            if after_metric:
                after = after[:after_metric.start()]
            left = list(KY_NAM.finditer(before if i else truoc_chi_tieu))
            right = re.match(rf"^(?:{du_kien.DON_VI_CAU.pattern})?\s*(?:\[S\d+\]\s*)?(?:của\s+)?(?:năm\s+)?"
                             r"(20\d{2}[AF]?)\b", after, re.I)
            if right:
                period = right[right.lastindex].upper()
            elif left:
                period = left[-1][0].upper()
            elif implied and (so_sanh or not all_years):
                period = implied[-1]
            elif (period is None and all_years and after_metric and ten(after_metric) != metric
                  and all_years[0].start() >= b + after_metric.end()):
                # Năm dự phóng của chỉ tiêu kế tiếp không áp ngược cho số trước đó.
                continue
            elif period is None and len(context_years) == 1:
                period = context_years[0]
            if period and not KY_DU_PHONG.fullmatch(period):
                continue
            if not right and not left and (re.search(du_kien.LUY_KE, after, re.I) or re.search(du_kien.QUY, after, re.I)):
                continue  # Số quý hoặc lũy kế đặt cạnh dự phóng năm giữ kỳ riêng.
            ky_kiem = period
            if not right and re.search(r"\btừ\s*$", before, re.I) and re.search(r"\b(?:lên|xuống|còn)\b", after, re.I):
                if not left:
                    continue  # Mốc đầu của một so sánh chưa nói năm.
                if f2 and re.search(r"\bso với năm trước\b", cau[b:], re.I):
                    # “ROE 2027F giảm từ A xuống B” lấy A của 2026F, còn B vẫn thuộc 2027F.
                    ky_kiem = str(int(period[:4]) - 1) + "F"
                    if not any(f["period"].upper() == ky_kiem for f in current.get(metric, ())):
                        continue  # Kỳ gốc là số thực hiện, do cổng so sánh hai kỳ đối chiếu.
            unit, scale = DON_VI_QUY_DOI.get(units, (units, 1))
            # Chênh lệch dự phóng là số có dấu, khác mức của từng năm.
            delta = re.search(r"\bmức (giảm|tăng) (?:doanh thu|thu nhập) tài chính\b", cau[:a], re.I)
            if delta and metric == "fin_income" and unit == "tỷ đồng" and ky_kiem:
                old = str(int(ky_kiem[:4]) - 1) + "F"
                series = {f["period"]: f["printed"]["value"] for f in current.get(metric, ()) if not sector}
                amount = value * scale * (-1 if delta[1].lower() == "giảm" else 1)
                if old not in series or ky_kiem not in series or abs(
                        series[ky_kiem] - series[old] - amount) > .5 * scale * 10**(-decimals) + 1e-8:
                    yield a + sentence.start(), b + sentence.start(), f"Sai thay đổi doanh thu tài chính {old}–{ky_kiem}.", [], sentence.span()
                continue
            if component and unit == "tỷ đồng" and ((impact and impact.end() <= a) or
                    f2 and re.search(r"đóng góp|tăng thêm|giảm bớt", cau[:a], re.I)):
                # Cùng lượt dự phóng với gói. Đối chiếu phần biến động, không lấy tổng lãi gộp.
                source = pack.get("goc_du_kien", {}).get("du_phong", {})
                if not ky_kiem and pack.get("data_as_of") and "dự phóng" in cau.casefold():
                    ky_kiem = pack["data_as_of"][:4] + "F"
                split = pack.get("lai_gop", {}).get(ky_kiem) or source.get(ky_kiem, {}).get("dong", {})
                decrease = (impact and impact[1].casefold() == "giảm") or re.search(r"giảm bớt\s*$", before, re.I)
                amount = -value if decrease else value
                tolerance = .5 * scale * 10**(-decimals)
                if (decrease and value < 0) or component not in split or abs(amount * scale - split[component]) > tolerance + 1e-8:
                    yield a + sentence.start(), b + sentence.start(), f"Sai phần đóng góp vào lãi gộp {ky_kiem} của {tok.strip()}.", [], sentence.span()
                else:
                    parts = contributions.setdefault(ky_kiem, {})
                    parts[component] = amount * scale, tolerance
                    if len(parts) == 2:
                        total = split.get("total")
                        if total is None and {"revenue", "margin"} <= split.keys():
                            total = split["revenue"] + split["margin"]
                        if total is None or abs(sum(v for v, _ in parts.values()) - total) > sum(t for _, t in parts.values()) + 1e-8:
                            yield a + sentence.start(), b + sentence.start(), f"Sai tổng thay đổi lãi gộp {ky_kiem}.", [], sentence.span()
                continue
            if metric in {"eps", "bvps"} and unit == "tỷ đồng" and re.search(r"\b(?:loại|trừ)\s*$", before, re.I):
                continue  # Số tiền điều chỉnh lợi nhuận trong câu giải thích EPS/BVPS.
            if metric in TY_LE | {"credit_cost"} and unit != "%":
                # Mức tiền phía sau một tỷ lệ có thể chỉ một chỉ tiêu khác (ví dụ “kéo mức này lên”).
                continue
            if la_nguong("", cau, a) and du_kien.GIA_THIET.search(cau):
                continue
            key = "tong" if metric == "npat" and not re.search(r"\bhợp nhất\b", before + after, re.I) else metric
            if units == "%" and (direction := re.search(r"\b(tăng|giảm)\s*$", before, re.I)):
                key = {"revenue": "revenue_growth", "tong": "npat_growth"}.get(key, key)
                if key in {"npat_growth", "revenue_growth"} and direction[1].lower() == "giảm":
                    value = -abs(value)
            candidates = [f for f in (() if sector else current.get(key, ()))
                          if (not (left or right) or f["period"].upper() == ky_kiem)
                          and (dk := f.get("nghia") or du_kien.thuoc_tinh(f))
                          and du_kien._chuan_don_vi(dk["don_vi"]) == unit]
            if not candidates and units == "%" and metric not in TY_LE | {"credit_cost"}:
                continue
            magnitude = abs if metric in CHI_PHI and unit != "%" else lambda v: v
            if any(abs(magnitude(value * scale) - magnitude(f["printed"]["value"])) <= 0.5 * scale * 10 ** (-decimals)
                   + 0.5 * 10 ** (-f["printed"]["decimals"]) + 1e-9 for f in candidates):
                continue
            candidates = [f for f in candidates if not ky_kiem or f["period"].upper() == ky_kiem]
            goi_y = ", ".join(f["display"] for f in candidates)
            detail = f"có {goi_y}" if goi_y else "chưa có số cho chỉ tiêu và kỳ này"
            ky_loi = " " + ky_kiem if ky_kiem else ""
            yield (a + sentence.start(), b + sentence.start(),
                   f"Cụm “{tok.strip()}” không khớp dữ kiện{ky_loi} của lượt dự phóng hiện hành. Gói {detail}.",
                   candidates, sentence.span())


def cac_so_du_phong(pack, text):
    for a, b, message, _, _ in _sai_so_du_phong(pack, text):
        yield a, b, message


def goi_du_phong_f2(records):
    """Dùng chính các ô chưa làm tròn của Bảng 3 và Bảng 8 để kiểm Trang 1."""
    facts = []
    for r in records:
        code = r["code"].removeprefix("f2.fin.")
        if code not in TRUONG_DU_PHONG or not isinstance(r.get("value"), dict):
            continue
        for period, value in r["value"].items():
            if not KY_DU_PHONG.fullmatch(period) or not isinstance(value, (int, float)):
                continue
            digits = 2 if r["unit"] == "%" else 1
            display = abs(value) if TRUONG_DU_PHONG[code] in CHI_PHI else value
            number = f"{display:,.{digits}f}".replace(",", "_").replace(".", ",").replace("_", ".").replace("-", "−")
            phan_cach = "" if r["unit"] == "%" else " "
            label = "LNST công ty mẹ" if code == "is.npat_parent" else r["label"]
            facts.append({"id": f"z2.{code}.{period}", "label": label, "period": period,
                          "unit": r["unit"], "tool": "z2_document", "display": f"{number}{phan_cach}{r['unit']}",
                          "printed": {"value": value, "decimals": 8}})
    return {"luot_du_phong": bool(facts), "facts": facts, "f2": True, "lai_gop": _lai_gop_nam(records)}


def sua_du_phong_f2(pack, text):
    """Thay câu có số cũ bằng dữ kiện hiện hành. Bỏ suy luận dựa trên số cũ."""
    edits = {}
    for _, _, _, options, span in _sai_so_du_phong(pack, text):
        edits.setdefault(span, {}).update((f["id"], f) for f in options)
    for (a, b), facts in reversed(list(edits.items())):
        new = " ".join(f"{f['label']} {f['period']} dự phóng đạt {f['display']}." for f in facts.values())
        text = text[:a] + (" " if a and text[a:a+1].isspace() else "") + new + text[b:]
    return text.strip()


def loi_du_phong(pack, answers):
    return {slot["id"]: errors for slot in pack.get("slots") or []
            if isinstance(text := answers.get(slot["id"]), str)
            and (errors := list(dict.fromkeys(msg for _, _, msg in cac_so_du_phong(pack, text))))}
