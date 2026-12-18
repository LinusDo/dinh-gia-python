"""Sắc thái câu F2. Sửa chữ có căn cứ và giữ nguyên số, kỳ, dấu nguồn."""
import re

from lib import du_kien, label, su_kien, tu_dien, van_phong

NGUONG_KHA_QUAN = next(moc * 100 for moc, ten in label.SCALE if ten == "Khả quan")
SO = r"[+−-]?\d+(?:\.\d{3})*(?:,\d+)?"
DOI = r"tăng|giảm|sụt|phục hồi|cải thiện|thu hẹp|mở rộng"
MO = r"(?:đã\s+|tiếp tục\s+|dự kiến\s+|sẽ\s+)?"
TON_KHO = re.compile(r"\b(?:(?:chỉ số|lượng|giá trị)\s+)?(?:hàng\s+)?tồn kho\b", re.I)
BEN = r"duy trì|giữ|lặp lại|kéo dài"
HOI = re.compile(rf"\b(?P<co>có\s+)(?P<dong_tu>{BEN}|cải thiện|phục hồi|hồi phục|tiếp tục|đảo chiều|tăng|giảm)"
                 r"(?P<duoi>(?:\s+(?!được\b|hay\b|không\b)[\w]+){0,5}\s+(?:hay\s+)?không)\b"
                 r"(?=\s*[.!?;\n]|\s*$)", re.I)
GIA = re.compile(rf"\b(?P<ten>tiềm năng tăng giá|tổng lợi suất kỳ vọng)(?P<chen>\s+(?:(?:12 tháng|gồm cổ tức)\s+)*)"
                 rf"(?P<cu>(?:(?:đạt|là|ở mức|chỉ)(?:\s+đạt)?\s+)?)(?P<so>{SO})(?=\s*%)", re.I)
KY_VONG = re.compile(rf"\b(?:dự phóng|kỳ vọng|dự kiến|ước tính|20\d{{2}}F)\b[^.!?;:\n]{{0,70}}?"
                     rf"\b(?P<truoc>chỉ\s+)?(?P<dong_tu>tăng|giảm|đạt)\s+(?:chỉ\s+)?(?P<so>{SO})"
                     rf"(?P<dv>\s*(?:%|(?:nghìn |tỷ |triệu )?đồng\b|lần\b))", re.I)
CHUYEN = re.compile(rf"\b(?P<dong_tu>tăng|giảm)(?P<gioi>\s+(?:mạnh|nhẹ|khoảng|gần))?\s+"
                    rf"(?:(?P<cau_noi>còn|lên|xuống)\s+)?(?P<chi>chỉ\s+)?(?={SO}(?![\d/]))", re.I)
KET_QUA = re.compile(r"\b(?:nên|vì vậy|do đó|kéo theo|giúp|khiến|dẫn (?:đến|tới))\b\s*,?\s*"
                    r"|(?=\b(?:LNST|LNTT|thu nhập|doanh thu|lợi nhuận)\b[^.!?]{0,65}\btheo đó\b)", re.I)
VANG_DONG_TU = re.compile(rf"\b(?P<lien_tu>cũng\s+)?(?:chỉ\s+)?(?P<moc>lên|còn)\s+(?P<so>{SO})(?![\d/])", re.I)
CO_CHE = re.compile(
    r"\b(?:phương pháp\s+(?:P\s*/\s*[BES]|EV\s*/\s*EBITDA|DCF|RNAV|SOTP|thu nhập thặng dư)"
    r"[^!?\n]{0,40}\b(?:lấy|nhân|chia|sử dụng|áp dụng|chiết khấu|dùng)\b"
    r"|(?:lấy|áp dụng|dùng)\s+(?:(?:mức|hệ số|bội số)\s+)?(?:P/[BE]\s+)?[\d.,]+\s+lần\b"
    r"[^!?\n]{0,90}(?:\bnhân\b|[×*])|(?:ra|để tính|để ra|cho ra)\s+(?:mức\s+)?(?:giá trị cơ bản|giá mục tiêu)\b)"
    r"|\b(?:BVPS|EPS|bội số|giá trị sổ sách)\b[^!?\n]{0,65}(?:\s[×*]\s|\snhân\s)"
    r"|\b(?:giá mục tiêu|giá trị cơ bản)\s*(?:bằng|=)\s*[^!?\n]{0,80}[×*]"
    r"|\b(?:giá tính kỳ này|giá mục tiêu|giá trị cơ bản)\b[^.!?\n]{0,65}\b(?:kết hợp|bình quân gia quyền|tính từ)\b"
    r"|\b(?:chọn|dùng|giữ|lấy|áp dụng)\s+(?:bội số|trung vị lịch sử|P/[BE] trung vị)\b"
    r"|\bP/[BE] trung vị [^!?\n]{0,50}\bcho giá trị cơ bản\b", re.I)
BCTC = re.compile(r"\b(?:báo cáo tài chính|BCTC)\s+(?P<ky>Q[1-4]/20\d{2})\b", re.I)
LICH_BCTC = re.compile(r"\s+dự kiến công bố tháng \d{2}/20\d{2}(?=\s+sẽ\b)", re.I)
VI_MO = re.compile(r"\b(?:Chính phủ|Thủ tướng|Ngân hàng Nhà nước|NHNN|Quốc hội)\b", re.I)
TIN_VI_MO = re.compile(r"\b(?:kịch bản (?:vốn )?tín dụng|tăng trưởng tín dụng toàn (?:ngành|hệ thống)|"
                       r"mục tiêu tăng trưởng (?:GDP|kinh tế)|kịch bản tăng trưởng kinh tế)\b", re.I)
MOC = re.compile(r"\b(?:trước|vào|từ|ngày|tháng)\s+\d{1,2}/(?:\d{1,2}/)?20\d{2}\b")
BUOC_TIEP = re.compile(r"\b(?:sẽ|dự kiến|cần theo dõi|theo dõi xem|công bố|phê duyệt|yêu cầu)\b", re.I)
NOI_MACH = re.compile(r"\b(?:vì|nên|khoản này|nguyên nhân|lý do|lý giải|làm|khiến|dẫn đến|nhưng|"
                     r"ngược lại|trái lại|bù lại|song|trái chiều|bất chấp|mặt khác|đồng thời|ngoài ra|bên cạnh đó|"
                     r"qua đó|theo đó|sau khi|(?:cùng|trong) kỳ|tính chung)\b|(?:^|,)\s*còn\b", re.I)
NEN = re.compile(r"\bcùng kỳ\b[^.!?]{0,65}\b(?:bất thường|một lần|thoái vốn|vượt nền)\b"
                 r"|\b(?:bất thường|một lần|thoái vốn|vượt nền)\b[^.!?]{0,45}\bcùng kỳ\b", re.I)
NEN_TAI_CHINH = re.compile(r"\bnền tài chính cùng kỳ cao\b", re.I)


def _giong_chu(mau, chu):
    return chu[:1].upper() + chu[1:] if mau[:1].isupper() else chu


def _so(text):
    return van_phong._gia_tri(text.replace("−", "-"))


def chi(so):
    """Tiền tố của tỷ lệ đã tính theo đơn vị phần trăm."""
    return "chỉ " if so is not None and so < NGUONG_KHA_QUAN else ""


def _ky_vong(match):
    # Tăng/giảm mang chiều của chính tỷ lệ dự phóng.
    v = _so(match["so"])
    ratio = match["dv"].strip() == "%"
    if ratio and match["dong_tu"].lower() == "giảm":
        v = abs(v)
    if not ratio and v >= 0:
        return match[0]
    start = match.start("truoc") if match["truoc"] else match.start("dong_tu")
    return match[0][:start - match.start()] + match["dong_tu"] + " " + chi(v) + match["so"] + match["dv"]


def _ton_kho(m, text):
    if re.match(rf"\s+{MO}(?:{DOI})\b", text[m.end(): m.end() + 55], re.I):
        # Giữ các cụm có chủ ngữ hoặc định nghĩa khác, như 'chi phí lưu kho' hay 'vòng quay hàng tồn kho'.
        if re.search(r"\b(?:vòng quay|số ngày|ngày|chi phí|dự phòng)\s*$", text[max(0, m.start() - 30):m.start()], re.I):
            return m[0]
        return _giong_chu(m[0], tu_dien.bien_the_bien_dong("tồn kho"))
    if re.fullmatch(r"tồn kho", m[0], re.I) and not re.search(r"\bcòn\s*$", text[max(0, m.start() - 7):m.start()], re.I):
        return _giong_chu(m[0], "hàng tồn kho")
    return m[0]


def _sua_chi(text):
    text = GIA.sub(lambda m: m["ten"] + m["chen"] + (chi(_so(m["so"])) or m["cu"].lower().removeprefix("chỉ ")) + m["so"], text)
    text = KY_VONG.sub(_ky_vong, text)
    # Cả câu ngoài dự phóng và câu do vai viết sẵn.
    return re.sub(rf"\b(?:chỉ )?(giảm) (?:chỉ )?({SO})%",
                  lambda m: f"{m[1]} {m[2]}%" if abs(_so(m[2])) >= NGUONG_KHA_QUAN else m[0], text, flags=re.I)


def _sua_hoi(m):
    return (m["co"] + m["dong_tu"] + " được" if m["dong_tu"].lower() in BEN.split("|")
            else m["co"] + "thể " + m["dong_tu"]) + m["duoi"]


def sua_chu_chi_tiet(text):
    """Các cách nói có thể chuẩn hóa chỉ bằng câu gốc."""
    edited = _sua_chi(text)
    kho = TON_KHO.sub(lambda m: _ton_kho(m, edited), edited)
    hoi = HOI.sub(_sua_hoi, kho)
    return hoi, [ma for ma, a, b in (("chi", text, edited), ("ton_kho", edited, kho), ("cau_hoi", kho, hoi)) if a != b]


def sua_chu(text):
    return sua_chu_chi_tiet(text)[0]


def _chen(text, edits):
    for a, b, chu in sorted(edits, reverse=True):
        text = text[:a] + chu + text[b:]
    return text


def _doi_so(cau, index):
    for m in CHUYEN.finditer(cau):
        # 'điểm %' luôn là độ thay đổi. Trước G211 câu cặp hai kỳ 'tăng 1,66 điểm %' bị chèn 'lên' rồi bộ kiểm cặp trả lại tới hết lượt.
        if re.match(rf"{SO}\s*điểm\s*(?:%|phần trăm)", cau[m.end():], re.I):
            if m["cau_noi"] and not re.search(r"\btừ\b", cau[:m.start()][-60:], re.I):
                yield m.start("cau_noi"), m.end("cau_noi") + 1, "", None
            continue
        # Dạng đã nói rõ 'giảm/tăng X% xuống/lên Y': X là độ thay đổi.
        if re.match(rf"{SO}%\s*(?:\[S\d+\]\s*)?so với (?:năm )?20\d\d[AF]?\s*\(", cau[m.end():], re.I):
            continue  # Tỷ lệ thay đổi có cả mức gốc trong ngoặc.
        ds = du_kien.muc_chuyen_dong(cau, m.end(), index)
        loai = {du_kien.la_do_thay_doi(f) for f in ds}
        co_tu = m["cau_noi"]
        if loai == {False} and not co_tu:
            chen = "lên" if m["dong_tu"].lower() == "tăng" else "còn"
            if m["gioi"] and m["gioi"].strip().lower() in {"khoảng", "gần"}:
                yield m.start("gioi"), m.start("gioi"), " " + chen, None
            else:
                pos = m.start("chi") if m["chi"] else m.end()
                yield pos, pos, chen + " ", None
        elif loai == {True} and co_tu:
            yield m.start(), m.end(), None, "Số này là độ thay đổi. Bỏ “còn”, “lên” hoặc “xuống” trước số."
        elif not co_tu and (len(loai) > 1 or not loai and _muc_chua_ro(cau, m)):
            so = re.match(SO, cau[m.end():])
            yield m.start(), m.end() + len(so[0]), None, (
                "Đối chiếu dữ kiện. Dùng “giảm còn” hoặc “tăng lên” cho mức, dùng “giảm” hoặc “tăng” cho độ thay đổi.")


def _muc_chua_ro(cau, m):
    before = cau[:m.start()]
    after = van_phong.MARKER.sub("", cau[m.end():])
    # Các vế ghi đóng góp có thể thiếu tên dòng vì đã nêu ở đầu câu. Hợp đồng dữ kiện kiểm tầng của phần đóng góp.
    ve = re.split(r"[;:]|,\s+(?=(?:còn|nhưng)\b)", before, flags=re.I)[-1]
    if re.search(r"\b(?:làm|khiến|tác động|đóng góp)\b", ve, re.I):
        return False
    return bool(du_kien.chi_tieu_chuyen_dong(before) and re.match(
        rf"{SO}\s+(?:tỷ đồng|triệu đồng|nghìn đồng|đồng|lần)\b", after, re.I)
        and not re.search(r"\b(?:so (?:với )?|từ|lên|xuống|thêm|sau khi)\b", after, re.I))


def _chieu(cau, start, facts, index):
    ds = du_kien.muc_chuyen_dong(cau, start, index)
    muc = [f for f in ds if not du_kien.la_do_thay_doi(f)]
    if len(muc) != len(ds):
        return None
    return du_kien.chieu_cung_ky(muc, facts)


def _he_qua(cau, facts, index, cau_truoc=""):
    for noi in KET_QUA.finditer(cau):
        target = VANG_DONG_TU.search(cau, noi.end())
        if not target:
            continue
        chu = cau[noi.end():target.start()]
        if not du_kien.chi_tieu_chuyen_dong(chu) or re.search(
                rf"\b(?:{DOI}|đưa|nâng|hạ|đẩy|xuống|từ|không|chưa|đạt|có thể|chiếm|về|còn)\b|[;:]", chu, re.I):
            continue
        if (len(chu.split()) > 14 or "%" in chu or re.search(r",\s+(?:và|nhưng|trong khi)\b", chu, re.I)
                or any(m[0] for m in KET_QUA.finditer(chu))):
            continue
        dau = _chieu(cau, target.start("so"), facts, index)
        if dau is None:
            yield target.start(), target.end(), None, "Nêu động từ tăng hoặc giảm theo chênh lệch cùng kỳ của chỉ tiêu."
            continue
        truoc = cau[:noi.start()].strip() or cau_truoc
        signs = set()
        for m in CHUYEN.finditer(truoc):
            ds = du_kien.muc_chuyen_dong(truoc, m.end(), index)
            if ds and not any(du_kien.la_do_thay_doi(f) for f in ds):
                if chieu := du_kien.chieu_cung_ky(ds, facts):
                    signs.add(chieu)
            else:
                signs.update((v > 0) - (v < 0) for f in ds if du_kien.la_do_thay_doi(f) and (v := f["printed"]["value"]))
        cung = signs == {dau} or not signs and target["lien_tu"]
        dong_tu = "tăng lên " if dau > 0 else "giảm còn "
        yield target.start(), target.start("so"), ("cũng " if cung else "") + dong_tu, None


CHIEU_TRUOC = re.compile(r"(?<!không )(?<!chưa )\b(tăng|giảm|sụt|phục hồi|cải thiện|thu hẹp)\b", re.I)


def sua_so(text, facts):
    index = du_kien.chi_muc(facts)
    edits, laws = [], set()
    truoc = ""
    for a, b in van_phong.cau_vi_tri(text):
        cau = text[a:b]
        for code, changes in (("muc_va_do_thay_doi", _doi_so(cau, index)), ("dong_tu_he_qua", _he_qua(cau, facts, index, truoc))):
            for i, j, chu, _ in changes:
                if chu is not None:
                    edits.append((a + i, a + j, chu))
                    laws.add(code)
        truoc = cau
    return _chen(text, edits), sorted(laws)


def cau_co_che(text):
    return next((cau for cau in van_phong.cau(text) if CO_CHE.search(cau)), None)


def _bao(ma, o, cau, goi_y, chan=False):
    return {"ma": ma, "o": o, "cau": cau.strip(), "goi_y": goi_y, "chan": chan}


def _xuc_tac(cau):
    return bool(BCTC.search(cau) and BUOC_TIEP.search(cau) or MOC.search(cau) and BUOC_TIEP.search(cau))


def _key(cau):
    return " ".join(re.findall(r"[\w/]+", van_phong.sach(cau).casefold()))


def _ngay_viet_gon(cau, ky):
    match = BCTC.search(cau)
    if not match or match["ky"].upper() != ky or not LICH_BCTC.match(cau, match.end()):
        return cau
    den = LICH_BCTC.match(cau, match.end()).end()
    return cau[:match.start()] + "BCTC " + match["ky"] + " cũng" + cau[den:]


def sua_xuc_tac(answers):
    """Giữ lịch đầy đủ ở lần đầu, viết gọn các lần sau có nội dung theo dõi riêng."""
    out, seen, concluded = dict(answers), set(), set()
    for o in sorted((o for o in answers if re.fullmatch(r"th\.J\d+", o)), key=lambda k: int(k[4:])):
        t = answers[o]
        if not isinstance(t, str):
            continue
        edits, ky_trong_o = [], set()
        for a, b in van_phong.cau_vi_tri(t.split("↳", 1)[0]):
            cau = t[a:b]
            if not (m := BCTC.search(cau)) or not LICH_BCTC.match(cau, m.end()):
                continue
            ky = m["ky"].upper()
            ket = _key(cau[LICH_BCTC.match(cau, m.end()).end():])
            if ky in seen and (ky, ket) not in concluded:
                edits.append((a, b, _ngay_viet_gon(cau, ky)))
            concluded.add((ky, ket))
            ky_trong_o.add(ky)
        seen.update(ky_trong_o)
        out[o] = _chen(t, edits)
    return out


def _lien_mach(truoc, sau):
    if not truoc or NOI_MACH.search(sau) or any(re.search(rf"(?<!\w){w}(?!\w)", sau, re.I)
                                               for w in tu_dien.tu_noi() if w not in {"chỉ", "vẫn", "đáng chú ý"}):
        return False
    # Yêu cầu dấu hiệu nói lại kết quả trước hoặc hai chỉ tiêu cụ thể chuyển động trái chiều.
    a, b = du_kien.chi_tieu_chuyen_dong(truoc), du_kien.chi_tieu_chuyen_dong(sau)
    x, y = CHIEU_TRUOC.search(truoc), CHIEU_TRUOC.search(sau)
    anaphora = re.match(r"\s*(?:mức (?:giảm|tăng) (?:này|trên)|diễn biến này|kết quả này)\b", sau, re.I)
    pair = {a[-1].lastgroup, b[0].lastgroup} if a and b else set()
    related = len(pair) == 1 or pair <= {"revenue", "margin", "gross_profit", "npat", "tong", "pbt"} and "%" in truoc and "%" in sau
    return bool(anaphora and re.search(r"\b(?:đến từ|xuất phát|bắt nguồn|phản ánh)\b", sau, re.I)
                or a and b and x and y and x[1].lower() != y[1].lower()
                and x[1].lower() in {"tăng", "giảm"} and y[1].lower() in {"tăng", "giảm"}
                and (related or re.match(r"\s*(?:ở chiều|về phía)\b", sau, re.I)))


def _doi_chieu_bai_chuyen_vien(truoc, sau):
    """Chỉ nhắc khi hai câu đủ chủ ngữ, chuyển động trái chiều và cùng họ chỉ tiêu."""
    if not _lien_mach(truoc, sau) or not re.match(r"\s*[A-ZÀ-Ỹ]", sau):
        return False
    if not truoc.rstrip().endswith((".", "!", "?")) or re.search(r"[;:]|^(?:Trong|Tính|Loại bỏ)\b", sau):
        return False
    left, right = du_kien.chi_tieu_chuyen_dong(truoc), du_kien.chi_tieu_chuyen_dong(sau)
    if not left or not right or left[0].start() > 14 or right[0].start() > 14:
        return False
    a, b = left[0].lastgroup, right[0].lastgroup
    if a == b == "nim":
        return not re.match(r"\s*NIM\s+(?:năm\s+)?20\d{2}F\b", sau, re.I)
    return a == b == "ton_kho" or {a, b} <= {"margin", "net_margin", "npat"} and (
        re.match(r"\s*Biên\b", truoc, re.I) and re.match(r"\s*Biên\b", sau, re.I))


def _loi_xuc_tac(cau, de_tai, pack):
    if VI_MO.search(cau) and TIN_VI_MO.search(cau):
        ticker = pack.get("ticker") or ""
        # Tin về chỉ tiêu tín dụng chỉ có trực tiếp với doanh nghiệp được nêu hoặc ngành ngân hàng bàn đúng chỉ tiêu.
        return not (ticker and re.search(rf"\b{re.escape(ticker)}\b", cau)
                    or pack.get("sector_key") == "bank" and re.search(r"\btín dụng\b", cau, re.I)
                    and re.search(r"\b(?:tín dụng|dư nợ|cho vay)\b", de_tai, re.I))
    return False


def kiem(answers, pack=None, *, chuyen_vien=False):
    """Lỗi và cảnh báo của bài. Bài chuyên viên ngoài luồng F2 không có hợp đồng ô."""
    pack = pack or {}
    facts = pack.get("facts") or []
    index = du_kien.chi_muc(facts)
    out, seen = [], {}
    for o, text in answers.items():
        if not isinstance(text, str):
            continue
        luan_diem = bool(re.fullmatch(r"th\.J\d+(?:\.tac_dong)?", o))
        gioi_han = luan_diem or o in {"th.the_tom_tat", "th.ket_luan.1", "th.tieu_de"}
        main = text.split("↳", 1)[0]
        truoc = ""
        sentences = van_phong.cau_vi_tri(text)
        for i, (a, b) in enumerate(sentences):
            s = text[a:b]
            if not chuyen_vien and gioi_han and CO_CHE.search(s):
                out.append(_bao("co_che_dinh_gia", o, s, "Chuyển cơ chế tính sang phần Định giá. Viết về kinh doanh, tài chính, ngành hoặc rủi ro.", True))
            if _xuc_tac(s):
                key = _key(s)
                if key in seen:
                    out.append(_bao("lap_xuc_tac", o, s, "Giữ lịch đầy đủ ở luận điểm đầu. Viết gọn và nêu chỉ tiêu riêng ở luận điểm sau."))
                seen[key] = o
                de_tai = main[:a]
                if luan_diem and (_loi_xuc_tac(s, de_tai, pack) or any(
                        su_kien.nhan_ra(s, ev) and _tin_lech(ev.get("mo_ta") or ev.get("title") or "", de_tai, pack)
                        for ev in pack.get("su_kien_du_kien") or [])):
                    out.append(_bao("xuc_tac_lech_chu_de", o, s, "Dùng tin cùng chủ thể và chủ đề với luận điểm, hoặc bỏ chất xúc tác.", True))
            if not chuyen_vien:
                for ma, changes in (("muc_va_do_thay_doi", _doi_so(s, index)), ("dong_tu_he_qua", _he_qua(s, facts, index, truoc))):
                    for i, j, _, loi in changes:
                        if loi and (ma == "dong_tu_he_qua" or index):
                            out.append(_bao(ma, o, s[i:j], loi, ma != "dong_tu_he_qua"))
                sau = text[sentences[i + 1][0]:sentences[i + 1][1]] if i + 1 < len(sentences) else ""
                if (luan_diem or o not in {"th.the_tom_tat", "th.tieu_de"}) and not NEN.search(sau) and _thieu_nen(s, truoc, pack):
                    out.append(_bao("nen_cung_ky", o, s, "Nêu khoản bất thường của nền cùng kỳ theo dữ kiện, kèm nguồn."))
            if (_doi_chieu_bai_chuyen_vien if chuyen_vien else _lien_mach)(truoc, s):
                out.append(_bao("thieu_tu_noi", o, s, "Thêm từ nối phù hợp nếu câu này giải thích hoặc đối chiếu với câu trước."))
            truoc = s
    return out


def _thieu_nen(s, truoc, pack):
    bases = (pack.get("goc_du_kien") or {}).get("nen_cung_ky") or []
    if not bases or NEN.search(truoc + " " + s) or not du_kien.NGUYEN_NHAN.search(s) and not re.search(
            r"\bnguyên nhân chính\b", s, re.I):
        return False
    for f in bases:
        ky = {du_kien._quy_chu(m) for m in re.finditer(du_kien.QUY, s, re.I)}
        if ky and f"Q{f['ky'][-1]}/{f['ky'][:4]}" not in ky:
            continue
        metrics = ((f["chi_tieu"], f["thay_doi_pct"]), ("tong", f.get("lnst_thay_doi_pct")))
        for ten, value in metrics:
            mau = du_kien.CHI_TIEU_HOP_DONG.get(ten)
            if value is None or not mau:
                continue
            for part in re.split(r",\s+(?=(?:còn|nhưng|trong khi)\b)", s, flags=re.I):
                if not re.search(mau, part, re.I) or not re.search(r"\bgiảm\b" if value < 0 else r"\btăng\b", part, re.I):
                    continue
                if any(abs(t[3]) == abs(value) and du_kien._don_vi_cau(part, t[2], t[0]) == "%"
                       for t in du_kien._cac_so(part)):
                    return True
    return False


def sua_nen(text, pack):
    """Nêu nền đã có trong gói khi mệnh đề nguyên nhân khớp đúng chỉ tiêu và độ giảm."""
    if not _thieu_nen(text, "", pack) or not NEN_TAI_CHINH.search(text):
        return text
    head, sep, rest = text.partition(": ")
    if not sep:
        return NEN_TAI_CHINH.sub("tình hình tài chính cùng kỳ có khoản thu bất thường", text, count=1)
    head = NEN_TAI_CHINH.sub("tình hình tài chính cùng kỳ cao", head)
    rest = re.sub(r"(doanh thu tài chính giảm\s+" + SO + r"%(?:\s*\[S\d+\])?)(?=,\s+còn\b|\.)",
                  r"\1 vì cùng kỳ có khoản thu bất thường", rest, count=1, flags=re.I)
    return head + sep + rest


CHU_DE = {
    "tín dụng": r"tín dụng|dư nợ cho vay|cho vay khách hàng",
    "tài trợ": r"lãi vay|lãi suất|nợ vay|trái phiếu|huy động vốn|chi phí vốn",
    "biên": r"biên (?:lợi nhuận )?gộp|giá vốn",
    "lợi nhuận": r"lợi nhuận|LNST|LNTT",
    "tài chính": r"doanh thu tài chính|chi phí tài chính|thoái vốn",
    "dòng tiền": r"dòng tiền|hàng tồn kho|phải thu",
    "xây dựng": r"xây dựng|đầu tư công|cao tốc|hạ tầng|giải ngân|hợp đồng thi công",
    "nhà ở": r"bất động sản|mở bán|bàn giao|tiền đặt cọc|nhà ở",
    "cổ tức": r"cổ tức",
    "vốn cổ phần": r"phát hành cổ phiếu|chào bán|ESOP|tăng vốn|mua lại cổ phiếu",
    "định giá": r"định giá|giá mục tiêu|\bP/[BE]\b|\bROE\b",
}


def _chu_de(text):
    return {k for k, pattern in CHU_DE.items() if re.search(pattern, text, re.I)}


def _tin_lech(title, de_tai, pack):
    if BCTC.search(title) or re.search(r"\bcông bố (?:báo cáo tài chính|BCTC)\b", title, re.I):
        return False
    actor = re.match(r"^\s*([A-Z]{3})\s*[:–-]", title)
    ticker = pack.get("ticker")
    topics, topic = _chu_de(de_tai), _chu_de(title)
    sector_topics = {"bank": {"tín dụng"}, "construction": {"xây dựng"}, "realestate": {"nhà ở"}}.get(pack.get("sector_key"), set())
    foreign = actor and ticker and actor[1] != ticker and not (topic & sector_topics)
    return bool(foreign or _loi_xuc_tac(title, de_tai, pack) or (topics and topic and topics.isdisjoint(topic)))


def kiem_xuc_tac_ban_ghi(records, answers, chi, pack):
    """So tiêu đề nguồn của ý 6 với chủ thể và chủ đề nêu trong luận điểm."""
    from lib.lap_luan import _khoa

    out = []
    for r in records:
        o = r.get("id")
        y1 = r.get("y1_quan_sat") or {}
        de_tai = y1.get("chu") or "" if isinstance(y1, dict) else ""
        noi_dung = str(answers.get(o) or "")
        dau, sep, _ = noi_dung.partition(":")
        if sep:
            de_tai = dau + " " + de_tai
        for event in r.get("y6_chat_xuc_tac") or []:
            if not isinstance(event, dict):
                continue
            keys = _khoa(event.get("dan_chung"))
            s = str(event.get("su_kien") or "")
            sources = [chi[k] for k in keys if k in chi and k.startswith(("tin:", "lich:"))]
            titles = [v.get("mo_ta") or v.get("label") or v.get("title") or "" for v in sources]
            if not titles:
                continue
            if any(_tin_lech(t, de_tai, pack) for t in titles):
                out.append(_bao("xuc_tac_lech_chu_de", o, s or titles[0],
                                "Chọn chất xúc tác có nguồn cùng chủ thể và chủ đề với luận điểm.", True))
    return out
