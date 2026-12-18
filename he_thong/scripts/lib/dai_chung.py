"""Nguồn đại chúng của F2. Mỗi tệp ghi cả ngày chốt và tình trạng truy vấn."""
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from lib import dong_thuan
from rut_ke_hoach_nam import day

NGUON = {"events_12m": "lịch sự kiện 12 tháng", "news_ke_hoach": "tin kế hoạch năm",
         "phap_ly": "tin pháp lý", "commodity_codes": "danh mục hàng hóa", "commodity_monthly": "giá hàng hóa"}
PHAP_LY = (r"khởi tố|tạm giam|truy tố|bị bắt|kiểm soát đặc biệt|h(?:ủy|uỷ) niêm yết|"
           r"(?:không|chưa) (?:còn )?(?:đáp ứng|đủ|là).*đại chúng|h(?:ủy|uỷ) tư cách công ty đại chúng|"
           r"thoái vốn.*tỷ lệ.*tự do chuyển nhượng|xử phạt|bị phạt|phạt tiền|truy thu|vi phạm|thanh tra|khởi kiện|đình chỉ|cảnh cáo")
KE_HOACH = (r"kế hoạch|đhđcđ|đại hội|nghị quyết|tài liệu họp|cổ tức|phát hành cổ phiếu|"
            r"niêm yết (?:thêm|bổ sung)|lấy ý kiến cổ đông|đổi tên|chuyển sàn")
MA_MAU = re.compile(r"M-[0-9a-f]{6,}", re.I)
CHUC_DANH = r"(?:chủ tịch|tổng giám đốc|giám đốc|người điều hành|lãnh đạo)"


def recipes(ticker, as_of, bang):
    ngay = f"DATE '{as_of}'"
    nam = f"DATE_SUB({ngay}, INTERVAL 365 DAY)"
    tin = (f"SELECT TICKER, NEWS_ID, NEWS_SOURCE_LINK, CAST(PUBLIC_DATE AS STRING) PUBLIC_DATE, NEWS_CATEGORY_CODE, "
           f"NEWS_SOURCE, NEWS_TITLE, NEWS_SHORT_CONTENT, SUBSTR(REGEXP_REPLACE(NEWS_FULL_CONTENT, r'<[^>]+>', ' '),1,6000) "
           f"NEWS_FULL_CONTENT FROM {bang}GET_NEWS` WHERE TICKER = '{ticker}' AND STATUS = 1 "
           f"AND DATE(PUBLIC_DATE) BETWEEN {nam} AND {ngay} AND ")
    gia = f"FROM {bang}WORLD_COMMODITY` WHERE DATE(TRADING_DATE)"
    return {
        "events_12m": (f"SELECT o.TICKER, e.EVENTLISTCODE, e.EVENTTITLE, CAST(e.PUBLICDATE AS STRING) PUBLICDATE, "
                       f"CAST(e.RECORDDATE AS STRING) RECORDDATE, CAST(e.EXRIGHTDATE AS STRING) EXRIGHTDATE, "
                       f"e.RATIO, e.VALUE, SUBSTR(e.EVENTDESCRIPTION,1,800) EVENTDESCRIPTION "
                       f"FROM {bang}CORPORATEACTION_EVENT` e JOIN {bang}ORGANIZATION` o ON o.ORGAN_CODE = e.ORGANCODE "
                       f"WHERE o.TICKER = '{ticker}' AND o.STATUS = 1 AND e.STATUS = 1 AND DATE(e.PUBLICDATE) BETWEEN {nam} AND {ngay} "
                       "AND e.EVENTLISTCODE NOT IN ('DDALL','DDINS','DDRP','DDIND','KQQY','KQCT') ORDER BY 4,2,3"),
        "news_ke_hoach": tin + f"REGEXP_CONTAINS(LOWER(NORMALIZE(NEWS_TITLE)), r'{KE_HOACH}') ORDER BY PUBLIC_DATE, NEWS_ID",
        "phap_ly": tin + "REGEXP_CONTAINS(CONCAT(IFNULL(LOWER(NORMALIZE(NEWS_TITLE)),''),' ',"
                   "LOWER(NORMALIZE(IFNULL(NEWS_SHORT_CONTENT,''))),' ',LOWER(NORMALIZE(IFNULL(NEWS_FULL_CONTENT,'')))), "
                   f"r'{PHAP_LY}') ORDER BY PUBLIC_DATE, NEWS_ID",
        "commodity_codes": ("SELECT COMMODITY_CODE, ANY_VALUE(LOCATION_CODE) LOCATION_CODE, ANY_VALUE(UNIT_CODE) UNIT_CODE, "
                            "ANY_VALUE(CURRENCY_CODE) CURRENCY_CODE, COUNT(*) ROW_COUNT, CAST(MIN(TRADING_DATE) AS STRING) MIN_DATE, "
                            "CAST(MAX(TRADING_DATE) AS STRING) MAX_DATE, ARRAY_AGG(PRICE ORDER BY TRADING_DATE DESC LIMIT 1)"
                            f"[OFFSET(0)] LATEST_PRICE {gia} <= {ngay} GROUP BY 1 ORDER BY 1"),
        "commodity_monthly": ("SELECT COMMODITY_CODE, FORMAT_DATE('%Y-%m', DATE(TRADING_DATE)) MONTH, ROUND(AVG(PRICE),4) AVG_PRICE, "
                              f"COUNT(*) N {gia} BETWEEN DATE_SUB(DATE_TRUNC({ngay}, YEAR), INTERVAL 2 YEAR) AND {ngay} "
                              "GROUP BY 1,2 ORDER BY 1,2"),
    }


def sach(s):
    if not isinstance(s, str):
        return s
    s = "".join(c for c in unicodedata.normalize("NFC", s) if unicodedata.category(c) != "Cf")
    return " ".join(s.split())


def chon(ten, rows, ma, den):
    for r in rows:
        if not isinstance(r, dict) or r.get("TICKER", ma) != ma:
            continue
        r = {k: sach(v) for k, v in r.items()}
        if ten == "commodity_monthly":
            if r.get("COMMODITY_CODE") and (m := day(str(r.get("MONTH")) + "-01")) and m < den.replace(day=1):
                yield r  # bỏ tháng đang chạy, kể cả khi mẫu được lấy muộn hơn ngày chốt
        elif ten == "commodity_codes":
            if r.get("COMMODITY_CODE") and (m := day(r.get("MAX_DATE"))) and m <= den:
                yield r
        elif ten == "events_12m":
            if (m := day(r.get("PUBLICDATE"))) and 0 <= (den - m).days <= 365:
                yield r
        else:
            if "ngay" in r:
                r.update(PUBLIC_DATE=r["ngay"], NEWS_TITLE=r.get("tieu_de"), NEWS_SOURCE=r.get("nguon"))
            if not (m := day(r.get("PUBLIC_DATE"))) or not 0 <= (den - m).days <= 365 or not r.get("NEWS_TITLE"):
                continue
            r["TICKER"] = ma
            # Bản trích không có NEWS_ID dùng mã băm cục bộ, không gán số Fiin giả.
            if not r.get("NEWS_ID"):
                key = json.dumps(r, sort_keys=True, ensure_ascii=False)
                r["NEWS_ID"] = "M-" + hashlib.sha256(key.encode()).hexdigest()[:12]
            yield r


def tep(folder, ten):
    return Path(folder) / (("news_phap_ly" if ten == "phap_ly" else ten) + ".json")


def doc(folder, ten, ma, ngay):
    if not folder:
        return None
    try:
        data = json.loads(tep(folder, ten).read_text(encoding="utf-8"))
        if (isinstance(data, dict) and data.get("ticker") == ma and data.get("data_as_of") == ngay
                and isinstance(data.get("rows"), list)):
            return list(chon(ten, data["rows"], ma, dt.date.fromisoformat(ngay)))
    except (OSError, ValueError):
        pass
    return None


def ghi(folder, data, ma, den, extras):
    from lib import bundle, ke_hoach_tin

    info = extras["dai_chung"] = {}
    for ten in NGUON:
        raw = data.get(ten)
        rows = list(chon(ten, raw, ma, den)) if raw is not None else None
        path = tep(folder, ten)
        bundle.write_json(path, {"ticker": ma, "data_as_of": den.isoformat(), "rows": rows})
        info[ten] = {"state": "ok" if rows is not None else "missing", "file": path.name,
                     "rows": len(rows) if rows is not None else None, "data_as_of": den.isoformat()}
        if ten == "phap_ly" and rows is not None:
            # Bảng cũ là đầu vào của luật đổi khuyến nghị, chỉ chuyển tin nặng đã phân loại.
            bundle.phap_ly_write(folder, [{"ngay": r["PUBLIC_DATE"], "nguon": r.get("NEWS_SOURCE"),
                                           "tieu_de": r["NEWS_TITLE"], "muc": "nang"}
                                          for r in rows if (hit := phan_muc(r)) and hit[0] == "nang"], den)
            extras[ten] = {"nguon": "GBQ FIIN.GET_NEWS", "den_ngay": den.isoformat(),
                           "ngay_kiem": dt.datetime.now(dt.timezone.utc).date().isoformat()}
    plan_f2 = ke_hoach_tin.ghi(folder, ma, den)
    extras["plan_f2"] = {"file": plan_f2}
    # Giữ riêng bảng dự phóng lợi nhuận và thống kê giá mục tiêu.
    bai = dong_thuan.bai(ma, den)
    path = Path(folder) / "dong_thuan_gia.json"
    bundle.write_json(path, {"ticker": ma, "data_as_of": den.isoformat(), "rows": bai})
    extras["dong_thuan_gia"] = {"state": "ok" if bai else "missing", "file": path.name, "rows": len(bai or [])}
    files = [v["file"] for v in info.values()] + [path.name, plan_f2]
    return files + (["phap_ly.csv"] if data.get("phap_ly") is not None else [])


def _dung_chu_the(doan, ma):
    """Chỉ xét tổ chức gắn trực tiếp với chức danh, không lấy mã của bên sở hữu."""
    if re.search(r"cho biết|thông báo|nói rằng|xác nhận|vụ án|công ty (?:con|liên kết)|đơn vị thành viên", doan):
        return False
    if not ma:
        return True
    ten = re.split(r"[,;:]|\s+-\s+", doan)[0].strip().rstrip(".!?")
    ten = re.sub(r"^(?:hđqt |hội đồng quản trị |của |tại )+", "", ten)
    if re.match(rf"(?:công ty |ctcp )?{re.escape(ma.lower())}\b", ten):
        return True
    if re.search(rf"\({re.escape(ma.lower())}\)", ten):
        return True
    # Bản tin của chính đơn vị có thể chỉ dùng chức danh, không nêu lại tên.
    return not ten or ten in ("công ty", "doanh nghiệp") or bool(re.match(
        rf"và {CHUC_DANH} (?:của )?{re.escape(ma.lower())}\b", ten))


def phan_muc(r):
    """OAct là hoạt động khác. Kết luận theo hành vi, không suy từ mã loại tin."""
    loai = r.get("NEWS_CATEGORY_CODE")
    doan = list(dict.fromkeys(r[k] for k in ("NEWS_TITLE", "NEWS_SHORT_CONTENT", "NEWS_FULL_CONTENT") if r.get(k)))
    noi_dung = " ".join(doan)
    canh_bao = None
    for cau in re.split(r"(?<=[.!?])\s+|[;\n]", "\n".join(doan).lower()):
        if re.search(r"(?:không|chưa) (?:bị |có |còn bị )?(?:khởi tố|xử phạt|hủy niêm yết|kiểm soát đặc biệt)|"
                     r"(?:ra khỏi|gỡ bỏ|chấm dứt) (?:diện |tình trạng )?kiểm soát đặc biệt|đính chính tin đồn|"
                     r"(?:thu hồi|hủy bỏ) quyết định|(?:chưa|không) (?:có|nhận) (?:được )?quyết định", cau):
            continue
        if re.search(r"(?:không|chưa) (?:còn )?(?:đáp ứng|đủ) (?:các )?điều kiện (?:là )?công ty đại chúng|"
                     r"không còn là công ty đại chúng", cau):
            canh_bao = "không đáp ứng điều kiện công ty đại chúng"
        elif not canh_bao and re.search(r"thoái vốn.{0,100}(?:tăng|đáp ứng) tỷ lệ.{0,60}tự do chuyển nhượng", cau):
            canh_bao = "có phương án thoái vốn để tăng tỷ lệ cổ phiếu tự do chuyển nhượng"
        if re.search(r"dự thảo|dự kiến|đề xuất|nguy cơ|có thể|tin đồn|nếu |sẽ |xin |kiến nghị|tự nguyện", cau):
            continue
        bi_khoi_to = re.search(rf"\b{CHUC_DANH}\b([^.!?]{{0,125}}?)\bbị khởi tố\b", cau)
        ma = r.get("TICKER")
        if bi_khoi_to and not _dung_chu_the(bi_khoi_to[1], ma):
            bi_khoi_to = None
        if bi_khoi_to and re.search(r"\bchủ tịch\b[^.!?]{0,100}\btổng giám đốc\b", bi_khoi_to[0]):
            ly_do = "có chủ tịch và tổng giám đốc bị khởi tố"
            if "tạm giam" in noi_dung.lower():
                ly_do += ", tạm giam"
            return "nang", ly_do
        if re.search(r"\bquyết định (?:về việc )?khởi tố\s*,?\s*tạm giam người nội bộ\b", cau):
            return "nang", "công bố quyết định khởi tố, tạm giam người nội bộ"
        khoi_to = re.search(rf"(?:^|(?:quyết định|đã|bị|công an|viện kiểm sát) (?:về việc )?)khởi tố\s+"
                      rf"(?:bị can\s+)?(?:ông |bà )?(?:phó )?(?:doanh nghiệp|công ty|pháp nhân|{CHUC_DANH})\b", cau)
        if bi_khoi_to or (khoi_to and _dung_chu_the(cau[khoi_to.end():], ma)):
            return "nang", "có quyết định khởi tố doanh nghiệp hoặc người điều hành"
        if re.search(r"(?:(?:quyết định (?:về việc )?|đã |bị )(?:được )?đưa(?: .{1,80})?|bị) vào diện kiểm soát đặc biệt", cau):
            return "nang", "được đưa vào diện kiểm soát đặc biệt"
        if re.search(r"quyết định (?:về việc )?h(?:ủy|uỷ) niêm yết\b(?! (?:trái phiếu|chứng quyền|chứng chỉ quỹ))", cau):
            return "nang", "có quyết định hủy niêm yết cổ phiếu"
        if re.search(r"quyết định (?:về việc )?h(?:ủy|uỷ) tư cách công ty đại chúng", cau):
            return "nang", "có quyết định hủy tư cách công ty đại chúng"
    if canh_bao:
        if (canh_bao == "không đáp ứng điều kiện công ty đại chúng" and re.search(
                r"được duy trì tư cách công ty đại chúng[^.!?]{0,120}quy định chuyển tiếp", noi_dung, re.I)):
            canh_bao = ("chưa đáp ứng điều kiện về cơ cấu cổ đông và cho biết vẫn được duy trì tư cách "
                        "công ty đại chúng theo quy định chuyển tiếp")
        return "ra_soat", canh_bao
    if re.search(r"không (?:bị )?xử phạt|miễn xử phạt", noi_dung, re.I):
        return None
    if re.search(r"truy thu|xử phạt|phạt tiền|bị phạt|phạt vi phạm", noi_dung, re.I):
        cham_cbtt = re.search(r"(?:xử phạt|bị phạt|phạt tiền)[^.!?]{0,80}(?:do|vì|về hành vi)\s+"
                              r"(?:công ty |doanh nghiệp )?chậm (?:công bố thông tin|CBTT)", noi_dung, re.I)
        thue = re.search(r"(?:xử phạt|vi phạm|quản lý|kê khai|nghĩa vụ|cơ quan|cục) (?:về )?(?:hành chính về )?thuế\b",
                         noi_dung, re.I)
        ly_do = "bị xử phạt về thuế" if thue else "bị xử phạt hành chính"
        if cham_cbtt:
            ly_do = "bị xử phạt do chậm công bố thông tin"
        elif re.search(r"truy thu", noi_dung, re.I):
            ly_do = "bị truy thu thuế"
        if loai not in ("OAct", None) and not cham_cbtt and not re.search("thuế|hành chính|vphc|phạt tiền", noi_dung, re.I):
            return None
        tien = re.search(r"(?:phạt (?:tiền |với số tiền )?|truy thu (?:thuế )?|số tiền (?:phạt )?(?:là )?)"
                         r"(\d+(?:[.,]\d+)*)\s*((?:triệu |tỷ )?đồng)\b", noi_dung, re.I)
        if tien:
            from rut_ke_hoach_nam import number
            from lib.su_kien import _so
            try:
                so_tien = f"{_so(float(number(tien[1])))} {tien[2].lower()}"
                ly_do = f"bị phạt {so_tien} do chậm công bố thông tin" if cham_cbtt else f"{ly_do} {so_tien}"
            except ArithmeticError:
                pass  # Vẫn giữ hành vi khi chuỗi số không đọc được.
        return "vua", ly_do
    return None


def nguon_tin(r):
    nguon = r.get("NEWS_SOURCE") or "Fiin"
    ngay = day(r.get("PUBLIC_DATE"))
    return f"{nguon}, {ngay:%d/%m/%Y}" if ngay else nguon


def tin_phap_ly(folder, ma, ngay):
    rows = doc(folder, "phap_ly", ma, ngay)
    if rows is None:
        return None
    tin = []
    for r in rows:
        if not (hit := phan_muc(r)):
            continue
        d, nguon = day(r["PUBLIC_DATE"]), r.get("NEWS_SOURCE") or "Fiin"
        muc, noi_dung = hit
        tin.append({"ngay": d.isoformat(), "tieu_de": r["NEWS_TITLE"], "nguon": nguon, "muc": muc,
                    "news_id": r["NEWS_ID"], "cau": f"{ma} {noi_dung} ({nguon_tin(r)})."})
    return tin


def du_lieu(res, quyet_dinh):
    from lib import gia_nganh, ke_hoach_tin, lich_co_dong, su_kien

    if not (res.cfg.get("dai_chung") or {}).get("bat"):
        return {}
    ma = res.snap["ticker"]
    tin = doc(res.bundle, "news_ke_hoach", ma, res.as_of)
    pl = quyet_dinh["phap_ly"]
    if res.bundle and tep(res.bundle, "phap_ly").exists() and pl["trang_thai"] != "chua_kiem":
        cau = [r["cau"] for r in pl["tin"]]
        if not cau:
            cau = ["Không thấy tin pháp lý trong 365 ngày theo nguồn tin Fiin."]
    else:
        cau = [r["cau"] for r in pl["tin"] if r.get("muc") in ("ra_soat", "nang") and r.get("cau")]
    d = (res.get("f2.val.consensus") or {}).get("thong_ke")
    quyen = []
    if d:
        quyen = [x["exright_date"] for x in su_kien.read(res.bundle, "share_issues.csv") or []
                 if x.get("method") in {"DIV", "Bonus", "Rights"} and x.get("issue_status") == "D"
                 and d["tu"] <= (x.get("exright_date") or "") <= res.as_of]
    thieu = [NGUON[k] for k in ("commodity_codes", "commodity_monthly")
             if res.bundle and tep(res.bundle, k).exists() and doc(res.bundle, k, ma, res.as_of) is None]
    # Bản cũ chưa chụp nguồn kế hoạch. Giữ ô tóm tắt, không trộn thêm bảng chi tiết từ CSV hiện tại.
    co_nguon = res.bundle and tep(res.bundle, "news_ke_hoach").exists()
    return {"quyen": quyen, "thieu_hang_hoa": thieu, "ke_hoach": ke_hoach_tin.bang(res) if co_nguon else [],
            "cau_ke_hoach": ke_hoach_tin.cau_tien_do(res) if co_nguon else None,
            "tinh_trang_ke_hoach": ke_hoach_tin.tinh_trang(res, tin or []),
            "thieu_tin": tin is None, "phap_ly": cau,
            "lich": lich_co_dong.lich(res, tin or []), "hang_hoa": gia_nganh.gia(res)}


def dinh_gia(doc, data, ky):
    from lib.f2_md import table

    out = []
    if data.get("tinh_trang_ke_hoach"):
        out.append(data["tinh_trang_ke_hoach"])
    elif data.get("cau_ke_hoach"):
        out.append(data["cau_ke_hoach"])
    rows = data["ke_hoach"]
    if getattr(doc, "khach", False):
        rows = [[cell.replace(" · chưa rõ phê duyệt", " (dự kiến)") for cell in row]
                for row in rows if "chưa rõ" not in row[0] and not row[0].startswith("Cổ tức")]
    if rows:
        out.append(table(["Chỉ tiêu", "Kế hoạch " + doc.ctx["data_as_of"][:4], f"{ky} so với kế hoạch",
                          "Dự phóng cả năm so với kế hoạch", "Nguồn"], rows))
    elif not out and doc.val("f2.val.plan") is None:
        out.append("Chưa có số kế hoạch năm.")
    return out


def phu_luc_dong_thuan(doc, data):
    from lib.f2_md import ddmmyyyy, fmt, table

    d = (doc.rec.get("f2.val.consensus") or {}).get("thong_ke")
    if not d:
        return []
    out = []
    if (tp := doc.val("f2.rec.tp")) is not None and d["so_cong_ty"] >= 3 and not data["quyen"] and not doc.chi_tham_khao():
        out.append(f"Giá mục tiêu 12 tháng đạt {fmt(tp, 'int')} đồng/cp so với đồng thuận {fmt(d['trung_vi'], 'int')} đồng/cp.")
    q = max(data["quyen"], default=None)
    out.append(table(["Giá CTCK tại ngày công bố", "Bài / CTCK", "Trung vị (đồng/cp)", "Thấp–cao (đồng/cp)",
                      "Không hưởng quyền trong kỳ"], [[f"{ddmmyyyy(d['tu'])} – {ddmmyyyy(d['den'])}",
                      f"{d['so_bai']} / {d['so_cong_ty']}", fmt(d["trung_vi"], "int"),
                      f"{fmt(d['min'], 'int')}–{fmt(d['max'], 'int')}" if d["so_bai"] > 1 else "—",
                      ddmmyyyy(q) if q else "—"]]))
    return out


def moc_gan_nhat(lich, catalyst):
    from lib.f2_md import ddmmyyyy, lc

    moc_lich = lich.get("moc_gan_nhat")
    moc_bctc = []
    for item in catalyst:
        if item.get("ma") != "BOICANH" or not (ngay := day(item.get("sap_toi"))):
            continue
        chu = item.get("title") or item.get("text") or ""
        ky = re.match(r"(?:Báo cáo tài chính|BCTC) (Q[1-4]/\d{4})\b", chu, re.I)
        moc = re.search(r"(?:tháng \d{2}/\d{4}|ngày \d{2}/\d{2}/\d{4})\s*\.?$", chu)
        if ky and moc:
            moc_bctc.append((ngay.isoformat(), ky[1], moc[0].rstrip(". ")))
    bctc = min(moc_bctc, default=None)
    if bctc and (not moc_lich or bctc[0] < moc_lich[0]):
        _, ky, moc = bctc
        return f"Mốc theo dõi gần nhất là báo cáo tài chính {ky} (dự kiến công bố vào {moc})."
    if moc_lich:
        ngay, nghia, ten = moc_lich
        return f"Mốc theo dõi gần nhất là {ten} ({lc(nghia)} ngày {ddmmyyyy(ngay)})."
    return None


def da_neu_lay_y_kien(chu, da_in):
    ngay = re.search(r"lấy ý kiến cổ đông.*?chốt danh sách ngày (\d{2}/\d{2}/\d{4})", chu, re.I)
    return bool(ngay and any(re.search(r"lấy ý kiến cổ đông.*?ngày đăng ký cuối cùng " + re.escape(ngay[1]),
                                       dong, re.I) for dong in da_in))


def da_neu_cuoc_hop(chu, da_in):
    """Chỉ khử trùng khi cùng loại đại hội và cùng ngày họp."""
    if not da_in or not re.search(r"ĐHĐCĐ|đại hội đồng cổ đông", chu, re.I):
        return False
    ngay = re.search(r"họp (?:ngày )?(\d{2}/\d{2}/\d{4})", chu, re.I)
    return bool(ngay and any(re.search(r"ĐHĐCĐ|đại hội đồng cổ đông", dong, re.I)
                             and re.search(r"họp (?:ngày )?" + re.escape(ngay[1]), dong, re.I)
                             and ("bất thường" in chu.lower()) == ("bất thường" in dong.lower()) for dong in da_in))


def su_kien_nganh(data, catalyst, *, khach=False, da_in=()):
    from lib.f2_md import ddmmyyyy, fmt, table, vn

    tin = [s for s in data["phap_ly"] or [] if not khach or not s.startswith("Không thấy tin pháp lý")]
    out = ["**Tin pháp lý**", *tin] if tin else []
    lich = data["lich"]
    if mo := lich.get("thuong_vu"):
        ngay, cong_bo, ty_le = mo
        out.append(f"Kế hoạch phát hành cổ phiếu ({ty_le}) dự kiến triển khai vào ngày {ddmmyyyy(ngay)} "
                   f"(theo công bố ngày {ddmmyyyy(cong_bo)}).")
    if (moc := moc_gan_nhat(lich, catalyst)) and not da_neu_cuoc_hop(moc, da_in):
        # Giữ lịch vì còn ngày không hưởng quyền, chỉ bỏ câu nhắc trùng.
        if not da_neu_lay_y_kien(moc, da_in):
            out.append(moc)
    if khach:
        gan_nhat = next((r for r in reversed(lich["qua"]) if re.search("cổ tức|ĐHĐCĐ", r[1], re.I)), None)
        if gan_nhat:
            out.extend(["**Sự kiện đã diễn ra**", f"{gan_nhat[1]} · {gan_nhat[0]} ({gan_nhat[3]})."])
    if lich["thieu"] and not khach:
        out.append("Thiếu lịch sự kiện doanh nghiệp 12 tháng của Fiin.")
    for k, ten in (("qua", "Đã diễn ra"), ("toi", "Sắp tới")):
        items = [r for r in lich[k] if not da_neu_cuoc_hop(" ".join(r[:2]), da_in)] if da_in and k == "toi" else lich[k]
        if items and (k == "toi" or not khach):
            out.append(table([ten + " · 12 tháng", "Sự kiện", "Đối chiếu", "Nguồn"], items))
    rows = []
    for r in data["hang_hoa"]:
        if khach:
            if not r.get("tac_dong"):
                continue
            out.append(r["tac_dong"])
        change = r["thay_doi"]
        cells = [f"{fmt(change[n]['pct'], 'pcts')} so với {change[n]['ky']}" if n in change else "—" for n in ("3", "12")]
        rows.append([r["ten"], r["ky"], vn(r["gia"], 2) + " " + r["don_vi"], *cells, r["nguon"]])
    if rows:
        r = next((r for r in data["hang_hoa"] if "12" in r["thay_doi"]), None)
        if r and not khach:
            yoy = fmt(r["thay_doi"]["12"]["pct"], "pcts")
            ten = re.sub(r"^Giá (?:nhập khẩu bình quân )?", "", r["ten"], flags=re.I)
            out.append(f"Trong tháng {r['ky']}, giá {ten} bình quân đạt {vn(r['gia'], 2)} {r['don_vi']} ({yoy} so với cùng kỳ).")
        out.append(table(["Hàng hóa", "Tháng", "Giá bình quân", "Sau 3 tháng", "Sau 12 tháng", "Nguồn"], rows))
    return out
