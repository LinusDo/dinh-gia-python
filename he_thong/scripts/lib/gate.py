"""Tier A: the gate every document passes before it is filed (tai-lieu/10 mục 4.2, ZT-61's content hash)."""
import hashlib
import json
import re
import unicodedata

from lib.roles import spec

FRONT_KEYS = ["schema", "doc_id", "agent", "agent_version", "ticker", "sector_key", "data_as_of", "trigger", "status",
              "sources", "tool_calls", "refusals", "depends_on", "review", "content_sha256"]
# Labels are matched in capitals ("bán hàng" is not a label); phrases in any case, so a sentence start is caught too.
BANNED = [r"\bMUA\b", r"\bBÁN\b", r"KHẢ QUAN", r"OUTPERFORM", r"UNDERPERFORM", r"\bNẮM GIỮ\b", r"(?i)khuyến nghị mua",
          r"(?i)khuyến nghị bán", r"(?i)nên mua", r"(?i)nên bán", r"(?i)chắc chắn", r"(?i)bùng nổ", r"(?i)x2 tài khoản",
          r"(?i)\bbạn\b", r"[\U0001F300-\U0001FAFF☀-➿]"]


def split_doc(markdown):
    """(front matter, body, body before the ti-data block, ti-data, ti-data parse error)."""
    text = markdown.strip()
    front, body = {}, text
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end > 0:
            for line in text[3:end].strip().splitlines():
                if ":" in line and not line.startswith(" "):
                    key, value = line.split(":", 1)
                    front[key.strip()] = value.strip()
            body = text[end + 4:].strip()
    data, data_error = None, None
    m = re.search(r"```json ti-data\s*(.*?)```", body, re.S)
    if m:
        try:
            data = json.loads(m.group(1))
        except ValueError as error:
            data_error = str(error)
        body_text = body[:m.start()]
    else:
        body_text = body
    return front, body, body_text, data, data_error


NUMBER = re.compile(r"(?<![\w\[/-])[-−]?\d[\d.,]*%?")
# Tên doanh nghiệp có chữ số ("… Nhơn Trạch 2", "Sông Đà 5", "Licogi 16") không phải là số: tầng A bỏ tên trước khi tìm số
# (NT2 tin-tuc 30/11: câu cửa sổ tin rỗng "Không tìm thấy tin về: <tên>." do ZT-71 dựng bị bắt A2, không ô nào viết lại được).
PROFILE_NAMES = ("organization_name", "organization_short_name")
NEWS_NAME_LISTS = ("company", "brands", "subsidiaries")


def known_names(pack_dir):
    """Tên doanh nghiệp của gói một vai có chữ số, dài trước ngắn sau: tên đầy đủ và tên ngắn ở snapshot/profile.json của gói,
    các danh sách tên (công ty, thương hiệu, công ty con) mà ZT-71 dò tin ở tools/*/news_timeline.json. Thiếu tệp thì bỏ qua."""
    import glob
    import os
    names = set()
    if not pack_dir:
        return []
    files = [os.path.join(pack_dir, "snapshot", "profile.json")] + sorted(glob.glob(os.path.join(pack_dir, "tools", "*", "news_timeline.json")))
    for path in files:
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict):
            continue
        names.update(doc.get(k) for k in PROFILE_NAMES)
        lists = doc.get("names") if isinstance(doc.get("names"), dict) else {}
        for k in NEWS_NAME_LISTS:
            names.update(x for x in lists.get(k) or [] if isinstance(x, str))
    return sorted((n.strip() for n in names if isinstance(n, str) and n.strip() and re.search(r"\d", n)), key=lambda n: (-len(n), n))


def _without_names(s, names):
    for n in names or ():
        s = s.replace(n, " ")
    return s


# Chữ số không phải là số liệu (họ lỗi A2 đêm 30/11, cùng họ với tên doanh nghiệp có chữ số): mã hiệu dính sau chữ và dấu chấm
# ("ICE No.11", SBT kqkd, dòng chỉ tiêu ngành do ZT-71 dựng), số hiệu văn bản ("10/2023/NĐ-CP"), số 0 đứng một mình ("về gần 0",
# OCB kqkd phần Phản chứng).
NOT_NUMBERS = re.compile(r"(?<=[^\W\d_]\.)\d+(?![\d,])|\bNo\.?\s?\d+\b|(?<![\d/])\b\d+/(?:19|20)\d\d(?:/[A-ZĐ][A-ZĐ0-9-]*)?(?![\d/])|"
                         r"(?<![\d.,])\b0\b(?![.,]\d|\d|\s?(?:%|đ\b|đồng|tỷ|triệu|nghìn|lần|cp\b|cổ phiếu|điểm|ngày|phiên))")


def _cleaned(s, names=()):
    """Dòng đã bỏ mọi thứ có chữ số mà không phải số liệu (dấu nguồn, ngày, kỳ, ký hiệu, tên doanh nghiệp, mã hiệu, số 0 đứng một mình)."""
    t = re.sub(r"\[S\d+\]|\[N\d+\]|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}/\d{4}\b|\b(20\d\d)(?:Q[1-4]|[AF])\b|"
               r"\bS[0-4]\b|\bV\d{1,2}\b|\bL\d\b|\bN\d+\b|\bC\d\b|\b(quý|Q|mức|khung|năm)\s?\d\b|"
               r"\b\d+ (tháng|phiên|quý|năm|ngày|vai|lần)\b|\bmuc_\d\b|^\s*\d+\.\s|^[-*]\s|\bMA\d+\b|"
               r"\bRSI\d*\b|\bATR\d*\b|\bT-1\b|\bH2\b|\bKC\d\b|\bHT\d\b|\b(20\d\d)\b", " ",
               NOT_NUMBERS.sub(" ", _without_names(s, names)))
    return t


def numbers_in(line, names=()):
    """Các số liệu (chưa có dấu nguồn) mà tầng A thấy trong một dòng: để lời nhắc viết lại nêu đúng số."""
    return [m.group(0) for m in NUMBER.finditer(_cleaned(line.strip(), names))]


def numbers_without_source(body_text, names=()):
    """Lines with a number and no [Sx] or [Nx] mark (A2). `names`: tên doanh nghiệp có chữ số (known_names), bỏ khỏi dòng trước
    khi tìm số; số khác trong dòng vẫn bị bắt."""
    bad = []
    for line in body_text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("Data as of") or s.startswith("<!--") or re.fullmatch(r"[|:\- ]+", s):
            continue
        if NUMBER.search(_cleaned(s, names)) and "[S" not in s and "[N" not in s:
            bad.append(s)
    return bad


def check(snap, role, markdown, names=()):
    """Tier-A defects of a role's document (or the run note's) and its front matter: ([defect], {key: value}). `names`: tên doanh
    nghiệp có chữ số của gói (known_names), không tính là số ở A2."""
    want = spec(role)
    as_of = snap["data_as_of"]
    front, body, body_text, data, data_error = split_doc(markdown)
    defects = []
    for key in FRONT_KEYS:
        if key not in front:
            defects.append(f"A1 front matter thiếu `{key}`")
    if front.get("schema") and "ti.research_md@1" not in front["schema"]:
        defects.append("A1 schema phải là ti.research_md@1")
    if front.get("data_as_of") and front["data_as_of"] != as_of:
        defects.append(f"A1 data_as_of {front['data_as_of']} khác snapshot {as_of}")
    if front.get("agent") and front["agent"] != want["agent"]:
        defects.append(f"A1 agent {front['agent']} khác {want['agent']} của vai {role}")
    first = next((l.strip() for l in body.splitlines() if l.strip()), "")
    if first != f"Data as of: {as_of}":
        defects.append(f"A1 dòng đầu phải là `Data as of: {as_of}`")
    found = [h.strip() for h in re.findall(r"^## (.+)$", body_text, re.M)]
    if (role == "dinh-gia" and isinstance(data, dict)
            and any(isinstance(r, dict) and r.get("id") in ("rec.label", "rec.trang_thai_phat_hanh")
                    and r.get("value") == "Tạm theo dõi" for r in data.get("labels") or [])
            and any(isinstance(r, dict) and r.get("layer") == "cho_ra_soat" for r in data.get("proposals") or [])):
        want = {**want, "sections": ["Giá tham khảo 12 tháng" if h == "Giá mục tiêu 12 tháng" else h
                                     for h in want["sections"]]}
    if found != want["sections"]:
        missing = [h for h in want["sections"] if h not in found]
        extra = [h for h in found if h not in want["sections"]]
        defects.append(f"A1 mục H2 sai: thiếu {missing}, thừa {extra}" if missing or extra
                       else "A1 mục H2 sai thứ tự: " + " · ".join(want["sections"]))
    if data is None:
        defects.append("A1 thiếu khối ```json ti-data``` hợp lệ" + (f": {data_error}" if data_error else ""))
    elif data.get("schema") != "ti.research_data@1":
        defects.append("A1 ti-data.schema phải là ti.research_data@1")
    # tool_checks_numbers: ZT-61 gates the role's numbers; its fixed pack lines carry counts, not facts (BAN-GIAO mục 4).
    for line in ([] if want["tool_checks_numbers"] else numbers_without_source(body_text, names)[:8]):
        defects.append(f"A2 số không có dấu nguồn [Sx]: {line[:160]}")
    for pattern in BANNED:
        for m in re.finditer(pattern, body_text):
            defects.append(f"A4 điều cấm `{m.group(0)}`: …{body_text[max(0, m.start() - 40):m.end() + 40]}…".replace("\n", " "))
            break
    for d in re.findall(r"\b(20\d\d-\d\d-\d\d)\b", body):
        if d > as_of:
            defects.append(f"A5 ngày {d} sau data_as_of {as_of}")
    status = front.get("status", "")
    if status == "refused" and "THIẾU ĐẦU VÀO" not in body:
        defects.append("A3 status refused nhưng không có câu THIẾU ĐẦU VÀO đúng mẫu")
    return defects, front


def body_sha256(body):
    """ZT-61's content_sha256: LF line ends, NFC, trailing white space removed, one final LF."""
    canonical = unicodedata.normalize("NFC", body.replace("\r\n", "\n").replace("\r", "\n")).rstrip() + "\n"
    return hashlib.sha256(canonical.encode()).hexdigest()



def defect_slots(snap, markdown, answers, names=(), slots=()):
    """Tier-A defects traced back to the answers that carry them: {slot_id: [reason]}."""
    body_text = split_doc(markdown)[2]
    blamed = {}
    texts = {k: str(v).strip() for k, v in answers.items() if str(v).strip()}
    # Mức chọn “2” và “3” có thể trùng một phần số “23” trong câu thiếu nguồn của ô khác.
    choices = {s["id"] for s in slots or () if s.get("choices") is not None or str(s.get("kind")).lower() == "choice"}
    for line in numbers_without_source(body_text, names):
        found = ", ".join(dict.fromkeys(numbers_in(line, names)))
        for slot, text in texts.items():
            if slot not in choices and (text in line or line in text):
                # Nêu đúng số bị bắt: số liệu thì thêm dấu nguồn của dữ kiện; không phải số liệu thì viết bằng chữ (ví dụ "về gần 0"
                # thành "về gần không").
                blamed.setdefault(slot, []).append(f"A2 có số không kèm dấu nguồn [Sx] ({found}): chỉ dùng số có trong dữ kiện của "
                                                   "gói, kèm dấu nguồn của dữ kiện đó; số không có trong gói (chỉ tiêu ngành chưa có dữ "
                                                   "liệu) thì bỏ, không nêu số; chữ số không phải số liệu thì viết bằng chữ")
    for slot, text in texts.items():
        for pattern in BANNED:
            m = re.search(pattern, text)
            if m:
                blamed.setdefault(slot, []).append(f"A4 điều cấm `{m.group(0)}`")
        for d in re.findall(r"\b(20\d\d-\d\d-\d\d)\b", text):
            if d > snap["data_as_of"]:
                blamed.setdefault(slot, []).append(f"A5 ngày {d} sau data_as_of")
    return blamed

