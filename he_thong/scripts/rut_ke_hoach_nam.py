"""Rút kế hoạch năm từ toàn văn JSONL đã tải, không truy cập mạng."""
import argparse
import csv
from collections import defaultdict
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import unicodedata


ROOT = Path(__file__).resolve().parents[1]
HEADER = (
    "ma", "nam", "chi_tieu", "gia_tri", "don_vi", "nguon", "ngay",
    "loai", "news_id", "link", "ngay_tin", "trich_dan", "nguon_ngay",
    "uu_tien", "tinh_chat", "dieu_chinh", "trang_thai", "doi_chieu",
    "tang_truong_pct", "gia_tri_tu", "gia_tri_den", "moc",
)
NUMBER = r"[+−-]?\d+(?:[.,]\d+)*"
MONEY = r"triệu\s+tỷ|nghìn\s+t[ỷỉ]|ngàn\s+t[ỷỉ]|t[ỷỉ]|triệu|nghìn|ngàn|đồng|VNĐ|VND"
AMOUNT = re.compile(
    rf"(?<![\w/])(?P<low>{NUMBER})\s*(?:(?:[-–—]|đến|tới)\s*(?P<high>{NUMBER})\s*)?"
    rf"(?P<unit>{MONEY})(?:\s+(?:đồng|VNĐ|VND))?(?!\w)(?!\s*(?:USD|EUR|/))", re.I)
PERCENT = re.compile(rf"(?<!\w)(?P<low>{NUMBER})\s*(?:(?:[-–—]|đến|tới)\s*(?P<high>{NUMBER})\s*)?%", re.I)
PER_SHARE = re.compile(rf"(?P<low>{NUMBER})\s*(?:đồng|VNĐ|VND)\s*/\s*(?:cổ\s*(?:phiếu|phần)|cp)\b", re.I)
METRIC = re.compile(
    r"(?P<toi>(?:tổng\s+)?thu\s+nhập\s+hoạt\s+động|TOI)|"
    r"(?P<revenue>(?:tổng\s+)?doanh\s+thu(?:\s+(?:thuần|hoạt động))?)|"
    r"(?P<pbt>lợi\s*nhuận\s*(?:hợp\s*nhất\s*)?trước\s*thuế|lãi\s+trước\s+thuế|LNTT)|"
    r"(?P<npat>lợi\s*nhuận\s*(?:hợp\s*nhất\s*)?sau\s*thuế|lãi\s+sau\s+thuế|LNST|NPAT\s*[-–]?\s*Pre[- ]MI|(?:lãi|lợi\s+nhuận)\s+ròng)|"
    r"(?P<profit_unknown>lợi\s*nhuận(?!\s+(?:gộp|thuần|giữ lại|chưa phân phối))|lãi(?=\s+(?:âm|đạt|gần|hơn|{n})))|"
    r"(?P<dividend>cổ\s*tức|mức\s+chi\s+trả\s+cổ\b)".replace("{n}", r"\d"), re.I)
PLAN = re.compile(r"kế\s*hoạch|mục\s*tiêu|chỉ\s*tiêu|phấn\s*đấu|đặt\s+ra|đề\s+ra|đặt\s+mức|"
                  r"điều\s*chỉnh|đề\s*xuất|dự\s*kiến|tờ\s*trình", re.I)
YEAR = re.compile(r"(?<![\d.,])20\d{2}(?!\d|[.,]\d)")
DATES = re.compile(r"(?<!\d)(\d{1,2})\s*[/.-]\s*(\d{1,2})(?:\s*[/.-]\s*(20\d{2}))?(?!\d)")
MEETING = re.compile(r"ĐH[ĐC]C?Đ|đại\s*hội\s*(?:(?:đồng\s*)?cổ\s*đông)?|lấy\s+ý\s+kiến\s+cổ\s+đông", re.I)
APPROVAL = re.compile(r"thông\s*qua|phê\s*duyệt|biểu\s+quyết\s+tán\s+thành|chấp\s+thuận|đã\s+chốt|"
                      r"quyết\s+định|đồng\s+thuận|nghị\s+quyết\s+mới", re.I)
PROPOSAL = re.compile(r"(?:sẽ|dự kiến|chuẩn bị)\s+(?:trình|tổ chức)|(?:đã\s+)?trình\s+(?:lên\s+)?(?:đại\s*hội|ĐH[ĐC]C?Đ|cổ đông)|"
                      r"đề\s+xuất|tờ\s+trình|dự\s+thảo", re.I)
ADJUST = re.compile(r"điều\s*chỉnh|nâng\s+(?:tỷ\s+lệ|mục\s+tiêu)|kế\s+hoạch\s+mới|kế\s+hoạch\s+(?:đã\s+)?(?:tăng|giảm)|"
                    r"(?:nâng|tăng mạnh|giảm mạnh)[^.;]{0,45}kế\s+hoạch|(?:tăng|giảm)[^.;]{0,25}mục\s+tiêu", re.I)
PERIOD = re.compile(r"\b(?:(?:quý|[qQ])\s*(?:IV|III|II|I|[1-4])\b|(?:[1-9]|1[0-2]|hai|ba|sáu|chín)\s+tháng(?:\s+đầu)?(?:\s+năm)?|"
                    r"nửa\s+(?:đầu|cuối)\s+năm|lũy\s+kế|luỹ\s+kế)\b", re.I)
LONG_TERM = re.compile(r"20\d\d\s*[-–—/]\s*20\d\d|giai\s+đoạn|(?:\d+|nhiều)\s+năm\s+(?:tới|tiếp theo)", re.I)
OUTCOME = re.compile(r"hoàn thành|vượt (?:xa )?(?:mục tiêu|kế hoạch)|(?:bằng|tương đương|vượt|đạt)\s+[\d,.]+%\s+(?:mục tiêu|kế hoạch)|thực hiện được|so với kế hoạch|bám sát mục tiêu", re.I)
SOURCE_KIND = {"3": "Nghị quyết hoặc biên bản", "2": "Tài liệu họp", "1": "Báo chí hoặc công bố tóm tắt"}
METRIC_KIND = {
    "revenue": "Doanh thu", "toi": "Tổng thu nhập hoạt động", "pbt": "LNTT", "npat": "LNST hợp nhất",
    "npat_parent": "LNST công ty mẹ", "npat_unknown": "LNST chưa rõ phạm vi",
    "profit_unknown": "Lợi nhuận chưa rõ loại", "dividend_cash": "Cổ tức tiền",
    "dividend_stock": "Cổ tức cổ phiếu", "dividend_unknown": "Cổ tức chưa rõ hình thức",
    "dividend_either": "Cổ tức tiền hoặc cổ phiếu", "dividend_payout": "Cổ tức tiền theo tỷ lệ LNST",
}


class NewsHTML(HTMLParser):
    """Giữ ranh giới đoạn và ô bảng, bỏ chân bài và phần đính kèm."""

    def __init__(self):
        super().__init__()
        self.parts = []
        self.ignored = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.ignored += 1
        if tag == "br":
            self.parts.append("\n")
        elif tag in {"td", "th"}:
            self.parts.append(" | ")

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.ignored:
            self.ignored -= 1
        if tag in {"p", "div", "li", "tr", "h1", "h2", "h3", "h4"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def news_lines(body):
    parser = NewsHTML()
    body = unicodedata.normalize("NFC", (body or "").translate(dict.fromkeys(map(ord, "".join(map(chr, (0x200B, 0x200E, 0x200F, 0xFEFF)))))))
    parser.feed(re.sub(r"[\r\n]+", " ", body) if re.search(r"<(?:p|div|table|br)\b", body, re.I) else body)
    paragraphs = (" ".join(line.split()).strip(" |") for line in "".join(parser.parts).splitlines())
    for paragraph in paragraphs:
        if re.match(r"(?:tài liệu|file|tệp)\s+(?:đính kèm|tải về)\b", paragraph, re.I):
            break
        if paragraph:
            # Dấu phân cách hàng nghìn và dấu thập phân nằm bên trong số.
            yield from re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-ỸĐ])", paragraph)


def day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def number(raw):
    raw = raw.replace("−", "-")
    if "." in raw and "," in raw:
        decimal = "." if raw.rfind(".") > raw.rfind(",") else ","
        raw = raw.replace("," if decimal == "." else ".", "").replace(decimal, ".")
    elif re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})+", raw) or re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3}){2,}", raw):
        raw = raw.replace(".", "").replace(",", "")
    else:
        raw = raw.replace(",", ".")
    return Decimal(raw)


def money(match, english=False):
    unit = match["unit"].lower()
    factor = Decimal({"triệu": "0.001", "nghìn": "0.000001", "ngàn": "0.000001",
                      "đồng": "0.000000001", "vnd": "0.000000001", "vnđ": "0.000000001"}.get(unit, 1))
    if " " in unit:
        factor = Decimal(1000000 if unit.startswith("triệu") else 1000)

    def convert(raw):
        if english and re.fullmatch(r"[+−-]?\d{1,3}(?:,\d{3})+", raw):
            raw = raw.replace(",", "")
        return number(raw) * factor

    return tuple(convert(match[k]) if match[k] else None for k in ("low", "high"))


def decimal_text(value):
    return "" if value is None else format(value.normalize(), "f")


def quote(line, start, end):
    words = list(re.finditer(r"\S+", line))
    first = next(i for i, word in enumerate(words) if word.end() > start)
    last = next((i for i, word in enumerate(words) if word.start() >= end), len(words))
    left = max(0, first - max(0, (30 - (last - first)) // 2))
    right = min(len(words), left + 30)
    if last > right:
        left, right = max(0, last - 30), last
    return line[words[left].start():words[right - 1].end()]


def source_rank(news):
    title = news.get("tieu_de") or ""
    official = (news.get("nguon") or "").upper() in {"HOSE", "HNX", "UPCOM", "CBTT", "DOANH NGHIỆP"}
    documentary = official or bool(re.search(r"căn cứ(?: vào)? điều lệ|điều 1\s*[.:]|người ký nghị quyết",
                                             news.get("noi_dung") or "", re.I))
    if documentary and re.search(r"nghị\s+quyết|biên\s+bản", title, re.I) and not re.search(r"theo|dự thảo|tờ trình", title, re.I):
        return "3"
    if documentary and re.search(r"tài\s+liệu|tờ\s+trình|dự thảo", title, re.I) and MEETING.search(title):
        return "2"
    return "1"


def meeting_date(lines, published, year, events, ticker, revised):
    for line in lines:
        if not (MEETING.search(line) or revised and re.search(r"nghị quyết|HĐQT|cổ đông\s+(?:đã\s+)?thông qua", line, re.I)):
            continue
        for match in DATES.finditer(line):
            before = line[max(0, match.start() - 55):match.start()]
            if re.search(r"kể từ ngày|hiệu lực từ|thanh toán|đăng ký cuối cùng|dự kiến", before, re.I):
                continue
            if not re.search(r"(?:ngày|sáng|chiều)\s*$", before, re.I):
                continue
            if not (APPROVAL.search(line) or re.search(r"tổ chức|diễn ra|cuộc họp|phiên họp|nghị quyết", line, re.I)):
                continue
            try:
                candidate = date(int(match[3] or year), int(match[2]), int(match[1]))
            except ValueError:
                continue
            if candidate <= published and (published - candidate).days <= 31:
                return candidate.isoformat(), "Nội dung tin"
    if not revised:
        candidates = {d for d in events.get(ticker, ()) if d.year == year and d <= published}
        if len(candidates) == 1:
            return next(iter(candidates)).isoformat(), "GBQ FIIN.CORPORATEACTION_EVENT (AGME)"
    return "", ""


def agm_dates(roots):
    found = defaultdict(set)
    for root in roots:
        for path in sorted(Path(root).rglob("su_kien.csv")):
            if path.parent.parent.name != "bundle":
                continue
            ticker = path.parent.parent.parent.name
            with path.open(encoding="utf-8-sig", newline="") as stream:
                for row in csv.DictReader(stream):
                    if row.get("type") != "AGME":
                        continue
                    candidate = day(row.get("meeting_time")) or day(row.get("issue_date"))
                    if candidate:
                        found[ticker].add(candidate)
    return found


def eligible(text, year):
    """Chỉ xét kỳ năm hoặc niên độ kết thúc trong năm yêu cầu."""
    years = YEAR.findall(text)
    if not years:
        return False
    if LONG_TERM.search(text):
        fiscal = re.search(r"(?:niên độ|năm tài chính)\s+(20\d\d)\s*[-–/]\s*(20\d\d)", text, re.I)
        return bool(fiscal and int(fiscal[2]) == year)
    # Mốc đầu của một câu thường xác định kỳ, năm trước đứng sau cụm so sánh.
    return years[0] == str(year)


def contexts(line, previous, title, year, kind, match):
    """Chỉ dùng ngữ cảnh năm của câu hoặc đoạn kế hoạch ngay trước nó."""
    before = line[:match.start()]
    plan = PLAN.search(line)
    period = PERIOD.search(line)
    if re.search(r"(?:VCSC|chuyên gia|công ty chứng khoán)\s+[^.;]{0,25}dự (?:báo|phóng)|^\s*ước (?:kết quả|thực hiện)|dự kiến kết quả|chưa xây dựng kế hoạch|mục tiêu doanh thu và pre-sales|"
                 r"vượt kịch bản|vượt xa mục tiêu|không tính đến|nếu loại trừ|lợi nhuận chưa phân phối|(?:lĩnh vực|mảng)\s+[^.;]{0,30}(?:lợi nhuận|doanh thu)", line, re.I):
        return False
    if period and (plan is None or period.start() < plan.start()
                   or period.start() < match.start() and re.search(r"ước tính|trong quý|riêng quý", before, re.I)):
        annual_list = re.search(r"chỉ tiêu (?:kinh doanh )?năm\s+%s[^.;]*bao gồm" % year, before, re.I)
        if not annual_list:
            return False
        return kind != "dividend"
    if re.search(r"mỗi tháng|mỗi quý|ghi nhận|mang về|lợi nhuận chưa phân phối|biên lợi nhuận|"
                 r"thu nhập từ|kết thúc (?:niên độ|năm|quý)|\b(?:mảng|lĩnh vực|ngành hàng)\b", before, re.I):
        return False
    if re.search(r"^\s*(?:so với|tính đến|tại ngày|lũy kế|luỹ kế|kết thúc|trong kỳ|như vậy)|"
                 r"\bquy mô doanh thu trung hạn\b", line, re.I):
        return False
    if kind == "dividend":
        if period and not re.search(r"(?:cổ\s*tức|chi trả cổ)[^.;]{0,40}năm(?: tài chính)?\s+%s\b" % year, line, re.I):
            return False
        if re.search(r"tạm ứng|trả đợt|đợt [1-9]|sau khi (?:chia|chi trả)|đã chi trả|chốt quyền|"
                     r"thời gian từ|danh sách cổ đông|ngày đăng ký cuối|(?:định hướng|từng được).{0,18}trước đó", line, re.I):
            return False
        if not re.search(r"niên độ\s+%s\s*[-–]\s*%s" % (year - 1, year), line, re.I) and re.search(
                r"cổ\s*tức[^.;]{0,25}(?:năm|/)(?:\s+tài chính)?\s+20(?!%s)\d{2}" % str(year)[-2:], line, re.I):
            return False
        if re.match(r"^\s*(?:đối với|cho)\s+năm\s+%s\b" % year, line, re.I):
            return True
        if re.search(r"(?:^|\b)(?:kế hoạch|mục tiêu|dự kiến|thông qua|quyết định)\b", before, re.I) or re.search(
                r"^\s*(?:[^;,.]*?)(?:cổ\s*tức|chi trả cổ)\s+(?:(?:bằng )?tiền(?: mặt)?\s+)?(?:cho |của )?(?:năm|niên độ)", line, re.I):
            if YEAR.search(line):
                return eligible(line, year) and (not PERIOD.search(line) or bool(re.search(r"năm(?: tài chính)? %s" % year, line, re.I)))
        if re.search(r"(?:cổ\s*tức|chi trả cổ)[^.;]{0,40}(?:cho |của )?năm(?: tài chính)?\s+%s\b" % year, line, re.I):
            return eligible(line, year)
        return bool(previous and not YEAR.search(line) and not re.search(r"vượt|đạt .*lợi nhuận|ghi nhận", before, re.I)
                    and re.search(r"dự kiến|kế hoạch|mục tiêu", line, re.I))
    close = line[:match.start()] + line[match.end():match.end() + 65]
    annual = eligible(close, year)
    if not annual and not previous and re.search(r"\b(?:năm|niên độ)\s+20\d{2}\b", close, re.I):
        return False
    if YEAR.search(close) and not annual:
        if YEAR.search(before) and not previous or not re.search(r"^(?:so với|năm trước)\b", line[match.end():].lstrip(), re.I) and not previous:
            return False
    # Câu về kết quả thực hiện chỉ được đọc nếu chính mức kế hoạch được ghi riêng.
    if OUTCOME.search(line) and not re.search(r"dự kiến đạt|đặt mục tiêu|đặt kế hoạch", line, re.I) and (not plan or plan.start() >= match.start()) and not re.search(
            r"^(?:\s*(?:với|theo|so với) kế hoạch|\s*(?:năm|trong năm) 20\d{2}[^;]*đặt)", line, re.I):
        return False
    if plan and plan.start() < match.start() and (annual or previous or eligible(title, year)):
        return True
    if annual and plan and not OUTCOME.search(line):
        return True
    if re.search(r"\b(?:ước đạt|bình quân)\b", line, re.I) and not re.search(r"kế hoạch|mục tiêu", line, re.I):
        return False
    if previous and re.search(r"^(?:riêng|đối với|trong) (?:công ty|mảng|lĩnh vực) ", line, re.I) and not YEAR.search(line):
        return False
    return bool(previous and re.match(
        r"\s*(?:dự kiến|theo đó|trong khi đó|cụ thể|về doanh thu|về lợi nhuận|kịch bản|\|)|\s*(?:tổng )?(?:doanh thu|thu nhập hoạt động|lợi nhuận|lãi|LNST|LNTT)",
        line, re.I)
        and not re.search(r"thực hiện được|tương đương .{0,10}% kế hoạch|lần lượt hoàn thành|"
                          r"tỷ lệ hoàn thành|bằng .{0,10}% kế hoạch|công ty con|công ty thành viên", line, re.I))

def span_value(line, start, end, context, english, updated):
    segment = line[start:end]
    if not segment or re.search(
            r"^\s*(?:năm|kế hoạch|mục tiêu)?\s*[^;,.]{0,24}(?:ngân hàng dự kiến|công ty dự kiến mở rộng|vốn điều lệ|"
            r"mở rộng quy mô|dư nợ|phân phối|quỹ|bình quân mỗi|mỗi tháng)", segment, re.I):
        return None
    if re.search(r"\b(?:lần lượt|so với mục tiêu|hoàn thành|chiếm|đóng góp|trên mỗi)\b", segment.split(",", 1)[0], re.I):
        return None
    matches = list(AMOUNT.finditer(segment))
    comparable = re.split(r"\b(?:so với|cùng kỳ|kế hoạch (?:cũ|ban đầu)|ước thực hiện|thực hiện năm|sau khi)\b",
                          segment, maxsplit=1, flags=re.I)[0]
    matches = [m for m in matches if m.start() < len(comparable) or (
        re.search(r"(?:đạt|lên|xuống|về|còn)\s*(?:mức|xấp xỉ|khoảng|hơn|trên)?\s*$", segment[:m.start()], re.I)
        and not re.search(r"(?:sau khi|kế hoạch cũ|kế hoạch ban đầu|vốn điều lệ|sản lượng)", segment[:m.start()], re.I))]
    if not matches and re.search(r"(?:mục tiêu|kế hoạch)", line[:start], re.I):
        # Một số tin ghi “bằng 93% ... , 3.380 tỷ đồng”.
        matches = [m for m in AMOUNT.finditer(segment) if re.search(r"%,?.*năm trước,\s*$", segment[:m.start()], re.I)]
    if matches:
        first = matches[0]
        # Chỉ tiêu dùng cấu trúc “từ ... lên/xuống ...” có hai giá trị in rõ.
        changes = re.search(r"\btừ\b", segment[:first.start()], re.I)
        current = next((m for m in matches[1:] if re.search(r"\b(?:lên|xuống|còn)\b", segment[first.end():m.start()], re.I)), None)
        chosen = current if updated and changes and current else first
        if re.search(r"\b(?:tăng|giảm)\s+(?:thêm\s+)?$", segment[:chosen.start()], re.I):
            return None
        if re.search(r"\b(?:tăng trưởng|cao hơn|thấp hơn)\b", segment[:chosen.start()], re.I) and not re.search(r"\b(?:đạt|lên|xuống|còn)\b", segment[:chosen.start()], re.I):
            return None
        value, upper = money(chosen, english)
        if upper is None:
            second = next((m for m in matches if m.start() >= chosen.end()), None)
            if second and re.fullmatch(r"\s*[-–—]\s*|\s+(?:đến|tới)\s+", segment[chosen.end():second.start()], re.I):
                upper = money(second, english)[0]
                return {"match": chosen, "base": start, "value": value, "upper": upper, "unit": "tỷ đồng",
                        "bound": "", "old": None, "end": start + second.end()}
        prefix = segment[:chosen.start()]
        if re.search(r"\b(?:âm|lỗ)\s*(?:gần|hơn|khoảng|trên)?\s*$", prefix, re.I):
            value = -abs(value)
        bound = re.search(r"(tối thiểu|ít nhất|tối đa|lên tới|trên|hơn|dưới|gần|khoảng|xấp xỉ)\s*$", prefix, re.I)
        return {"match": chosen, "base": start, "value": value, "upper": upper, "unit": "tỷ đồng",
                "bound": bound[1].lower() if bound else "", "old": money(first, english)[0] if chosen is not first else None}
    growth = PERCENT.search(segment)
    if not growth or updated or re.search(r"hoàn thành|chiếm|đóng góp|biên|tỷ trọng|vượt", prefix := segment[:growth.start()], re.I):
        return None
    change = re.search(r"\b(tăng|giảm)(?:\s+trưởng)?(?:\s+(?:khoảng|hơn|trên|tối thiểu|nhẹ|gần))?\s*$", prefix, re.I)
    if not change and re.fullmatch(r"\s*(?:khoảng|hơn|trên|tối thiểu|gần)?\s*", prefix, re.I):
        change = re.search(r"\b(tăng|giảm)\s+trưởng\s+(?:lợi nhuận|doanh thu|LNST|LNTT)\b", line[:start], re.I)
    if not change or growth["high"]:
        return None
    rate = abs(number(growth["low"])) * (-1 if change[1].lower() == "giảm" else 1)
    # Chỉ quy đổi khi số gốc và năm gốc được ghi cùng chỉ tiêu trong câu.
    base = AMOUNT.search(segment, growth.end())
    value = None
    if base and str(context - 1) in segment[growth.end():] and re.search(r"so với|từ mức", segment[growth.end():base.start()], re.I):
        amount, upper = money(base, english)
        if upper is None and not re.search(r"khoảng|gần|hơn|ít nhất|tối đa", segment[growth.end():base.start()], re.I):
            value = amount * (1 + rate / 100)
    return {"match": growth, "base": start, "value": value, "upper": None, "unit": "tỷ đồng",
            "bound": "", "rate": rate, "old": None, "end": start + base.end() if value is not None else None}


def dividends(line, start, end, revised=False, following=""):
    segment = line[start:end]
    matches = list(PERCENT.finditer(segment))
    per_share = PER_SHARE.search(segment)
    if not matches and per_share:
        matches = [per_share]
    old = None
    if revised and len(matches) == 2 and re.search(r"\btừ\s*$", segment[:matches[0].start()], re.I) and re.search(
            r"\blên|\bxuống|\bvề", segment[matches[0].end():matches[1].start()], re.I):
        old = number(matches[0]["low"])
        matches = matches[1:]
    for i, match in enumerate(matches):
        if i and not re.search(r"bằng|tiền mặt|cổ phiếu", segment[matches[i - 1].end():match.end()], re.I):
            continue
        left = matches[i - 1].end() if i else 0
        right = matches[i + 1].start() if i + 1 < len(matches) else len(segment)
        near = segment[left:right] + " " + following
        if len(matches) > 1:
            before, after = segment[left:match.start()], segment[match.end():right]
            near = re.split(r",|\bvà\b", before, flags=re.I)[-1] + re.split(r",|\bvà\b", after, flags=re.I)[0]
        cash = re.search(r"tiền(?:\s+mặt)?", near, re.I) or match is per_share
        stock = re.search(r"(?:bằng|trả|chia|hoặc)\s+cổ\s+phiếu|cổ\s+phiếu\s+(?:tỷ lệ|\d|hoặc)", near, re.I)
        if re.search(r"(?:tỷ lệ|mức)\s+(?:sở hữu|pha loãng)|\b(?:thưởng|ESOP)\b", near, re.I):
            continue
        key = ("dividend_payout" if cash and re.search(r"lợi\s+nhuận|LNST", near, re.I)
               else "dividend_either" if cash and stock and re.search(r"\bhoặc\b", near, re.I)
               else "dividend_cash" if cash and not stock else "dividend_stock" if stock and not cash else "dividend_unknown")
        prefix = segment[left:match.start()]
        bound = re.search(r"(tối thiểu|ít nhất|tối đa|trên|hơn|dưới|gần|khoảng)\s*(?:là\s*)?$", prefix, re.I)
        yield key, {"match": match, "base": start, "value": number(match["low"]),
                    "upper": number(match["high"]) if match is not per_share and match["high"] else None,
                    "unit": "đồng/cp" if match is per_share else "%", "old": old, "bound": bound[1].lower() if bound else ""}

def metric_kind(kind, surrounding, inherited):
    if kind in {"revenue", "toi", "pbt", "npat", "profit_unknown"}:
        if re.search(r"(?:riêng(?:\s+lẻ)?|(?:của\s+)?công ty mẹ)", surrounding + " " + inherited, re.I):
            return "npat_parent" if kind == "npat" else None
        if kind == "npat" and re.search(r"sau (?:lợi ích|lợi nhuận của) (?:cổ đông )?thiểu số", surrounding, re.I):
            return "npat_parent"
        if kind == "npat" and not re.search(r"hợp\s*nhất|toàn\s+tập\s+đoàn|trước lợi ích cổ đông thiểu số|"
                                              r"NPAT\s*[-–]?\s*Pre[- ]MI", surrounding + " " + inherited, re.I):
            return "npat_unknown"
    return kind


def table_lines(lines, title, year):
    """Đưa ô của cột kế hoạch về cùng dạng với câu văn, giữ hàng gốc làm chứng cứ."""
    column, unit = None, ""
    for position, line in enumerate(lines):
        if " | " not in line:
            if not re.search(r"^\s*(?:đơn vị|đvt)", line, re.I):
                column, unit = None, ""
            continue
        cells = line.split(" | ")
        headings = [i for i, cell in enumerate(cells[1:], 1) if str(year) in YEAR.findall(cell)
                    and not re.search(r"thực hiện|ước", cell, re.I)]
        if headings and (PLAN.search(line) or PLAN.search(title)):
            column = headings[0] if len(headings) == 1 else None
            previous = lines[position - 1] if position else ""
            declared = re.search(rf"(?:đơn vị|đvt)\s*:?\s*({MONEY})", previous + " " + line, re.I)
            unit = declared[1] if declared else ""
            continue
        if column is None or column >= len(cells) or not METRIC.search(cells[0]):
            continue
        label, amount = cells[0], cells[column]
        if re.fullmatch(NUMBER, amount):
            row_unit = cells[1] if column > 1 and re.fullmatch(rf"%|{MONEY}(?: đồng)?", cells[1], re.I) else unit
            if not row_unit:
                continue
            amount += " " + row_unit
        yield f"Kế hoạch năm {year}: {label} {amount}", line


def extract(news, year, events, announcements=(), tickers=()):
    ticker = (news.get("TICKER") or "").strip().upper()
    published = day(news.get("ngay"))
    title = news.get("tieu_de") or ""
    if not (ticker and published and news.get("NEWS_ID") is not None and news.get("link")):
        return []
    lines = list(news_lines(news.get("noi_dung")))
    rank = source_rank(news)
    has_meeting = any(MEETING.search(part) for part in lines)
    top = title + " " + " ".join(lines[:3])
    revision_head = bool(ADJUST.search(title) and not re.search(
        r"điều chỉnh kế hoạch (?:tổ chức|triệu tập|sử dụng vốn)", title, re.I))
    confirmed = any(0 <= (published - d).days <= 14 for d in announcements)
    english = (news.get("nguon") or "").upper() == "VNE"
    previous = ""
    out = []
    table_rows = list(table_lines(lines, title, year))
    for position, (line, original) in enumerate([(line, None) for line in lines] + table_rows):
        explicit = set(re.findall(r"(?:\bmã\s+|(?:HOSE|HNX|UPCoM)\s*:\s*)([A-Z][A-Z0-9]{2,5})\b", line))
        short_names = re.findall(r"\bcủa\s+([A-Z][A-Z0-9]{2,5})\b|\(([A-Z][A-Z0-9]{2,5})\)", line)
        related = {a or b for a, b in short_names}.intersection(tickers)
        cash_owner = re.search(r"(?i:cổ tức[^.;]{0,40}của) ([A-Z][A-Z0-9]{2,4})\s+(?:dự kiến|là|đạt)", line)
        if (explicit and ticker not in explicit or related and ticker not in related
                or cash_owner and cash_owner[1] != ticker):
            previous = ""
            continue
        if not original and position and re.search(r"chưa xây dựng kế hoạch", lines[position - 1], re.I):
            continue
        plan = PLAN.search(line)
        period = PERIOD.search(line)
        annual = bool(eligible(line, year) and plan and not OUTCOME.search(line)
                      and (not period or period.start() > plan.start()))
        context = line if annual else previous
        if re.search(r"^\s*(?:riêng|ở|về)\s+(?:phía\s+)?(?:công ty mẹ|tổng công ty riêng lẻ)", line, re.I):
            context = line
        local = line + " " + previous
        decision = re.split(r"\bso với (?:kế hoạch|mục tiêu|chỉ tiêu)\b", line, maxsplit=1, flags=re.I)[0]
        prior_decision = re.split(r"\bso với (?:kế hoạch|mục tiêu|chỉ tiêu)\b", previous, maxsplit=1, flags=re.I)[0]
        proposals = bool(PROPOSAL.search(line) or rank == "2" or PROPOSAL.search(title)
                         or re.search(r"\b(?:tài liệu|tờ trình)\b[^.;]{0,70}(?:đại hội|ĐHĐCĐ)", previous, re.I)
                         or PROPOSAL.search(previous) and not APPROVAL.search(decision))
        revised = bool(revision_head or ADJUST.search(line) or previous and ADJUST.search(previous))
        approved = bool(rank == "3" or APPROVAL.search(PROPOSAL.sub("", decision + " " + prior_decision)) and (
            MEETING.search(local) or MEETING.search(top) or re.search(r"HĐQT|nghị quyết|cổ đông", local, re.I)
            or news.get("cat") == "AGM" and has_meeting))
        if approved and not re.search(r"trình.*(?:phê duyệt|thông qua)|(?:đề xuất|sẽ)\s+thông qua", line, re.I) and re.search(
                r"đã (?:thông qua|đồng thuận)|đồng thời thông qua", decision, re.I):
            proposals = False
        if revised and not proposals and (approved or confirmed):
            status = "da_dieu_chinh"
        elif approved and not proposals and not revised:
            status = "da_thong_qua"
        elif proposals or revised:
            status = "de_xuat"
        else:
            status = "cong_bo"
        approved_day, day_source = "", ""
        if status in {"da_thong_qua", "da_dieu_chinh"} and (MEETING.search(local) or has_meeting or revised):
            approved_day, day_source = meeting_date([line, *lines, title], published, year, events, ticker, revised)
        matches = list(METRIC.finditer(line))
        for i, match in enumerate(matches):
            kind = match.lastgroup
            end = matches[i + 1].start() if i + 1 < len(matches) else len(line)
            if kind != "dividend" and re.search(r"chưa xây dựng kế hoạch|mục tiêu doanh thu và pre-sales", top, re.I):
                continue
            if not contexts(line, context or (title if revision_head and confirmed else ""), title, year, kind, match):
                continue
            if re.search(r"\b(?:dư nợ|lãi suất|dự phòng|kế hoạch vốn|biên lợi nhuận)\b", line[:match.end()], re.I) and not re.search(
                    r"(?:kế hoạch|mục tiêu) [^.;]{0,16}$", line[:match.start()], re.I):
                continue
            segment = line[match.end():end]
            if kind == "dividend":
                following = lines[position + 1] if position + 1 < len(lines) else ""
                if not re.search(r"^Theo phương án (?:điều chỉnh|chi trả).*cổ tức", following, re.I):
                    following = ""
                stop = end if end != len(line) and matches[i + 1].lastgroup != "npat" else len(line)
                zero = re.search(r"(?:không|chưa)\s+(?:thực hiện\s+)?(?:chia|chi trả)\s*$", line[:match.start()], re.I)
                if zero and re.search(r"quyết định|đã thông qua|đồng thuận", line, re.I):
                    metric = "dividend_cash" if re.search(r"tiền mặt", segment, re.I) else "dividend_unknown"
                    values = [(metric, {"match": zero, "base": 0, "value": None, "upper": None,
                                        "old": None, "unit": "%", "bound": "không chia", "end": end})]
                else:
                    values = list(dividends(line, match.end(), stop, revised, following))
            else:
                inherited = context[:(METRIC.search(context) or re.search("$", context)).start()]
                if context and re.search(r"^(?:riêng|ở|về)\s+(?:phía\s+)?công ty mẹ", context, re.I):
                    inherited += " công ty mẹ"
                    if kind != "npat":
                        continue
                scope = line[:match.start()] if not i else ""
                if kind == "npat" and re.search(r"doanh thu hợp nhất", line[:match.start()], re.I):
                    scope += " hợp nhất"
                if kind == "npat" and re.search(r"(?:doanh thu|chỉ tiêu)[^.;]*công ty mẹ", line[:match.start()], re.I):
                    scope += " công ty mẹ"
                if kind == "profit_unknown" and re.search(r"[,;]\s*(?:ngân hàng|tập đoàn|công ty|doanh nghiệp)\s+dự kiến",
                                                           segment, re.I):
                    continue
                if kind == "profit_unknown" and not re.match(
                        r"\s*(?:kế hoạch|năm|âm|dự kiến|mục tiêu|[\d:–-]|tăng|giảm|đạt|hơn|trên|tối|gần|"
                        r"từ|ở mức|về|lên|được|[.,;])", segment, re.I):
                    continue
                metric = metric_kind(kind, match[0] + " " + segment.split(",", 1)[0], inherited + " " + scope)
                if metric:
                    value = span_value(line, match.end(), end, year, english, revised)
                    if value is None or re.match(r"\s+và\s+", segment, re.I):
                        prior = [m for m in AMOUNT.finditer(line, 0, match.start()) if line[m.end():match.start()].isspace()]
                        if prior and PLAN.search(line[:prior[-1].start()]):
                            value = span_value(line, prior[-1].start(), match.start(), year, english, revised)
                else:
                    value = None
                values = [(metric, value)] if value else []
            for metric, value in values:
                amt = value["match"]
                if original:
                    token = re.search(re.escape(amt["low"]), original) if amt.groupdict().get("low") else None
                    evidence = quote(original, 0, token.end()) if token else ""
                    if not evidence:
                        continue
                else:
                    evidence = quote(line, min(match.start(), value["base"]),
                                     max(match.end(), value.get("end") or value["base"] + amt.end()))
                point, high, old = value["value"], value["upper"], value["old"]
                scenarios = list(re.finditer(
                    r"\b(?:kịch bản\s+(?:[12]|một|hai|cơ sở|thận trọng|cao|thấp|đăng ký|phấn đấu)|kế hoạch phấn đấu)", line[:match.start()], re.I))
                scenario = scenarios[-1] if scenarios else None
                bound = value["bound"] or (scenario[0].lower().replace("kế hoạch phấn đấu", "kịch bản phấn đấu") if scenario else "")
                row = dict(ma=ticker, nam=str(year), chi_tieu=metric, loai=METRIC_KIND[metric], nguon=news.get("nguon") or "FIIN.GET_NEWS",
                           ngay=approved_day, news_id=str(news["NEWS_ID"]), link=news["link"], ngay_tin=published.isoformat(), trich_dan=evidence,
                           nguon_ngay=day_source, uu_tien=rank, tinh_chat=status, dieu_chinh="1" if revised else "",
                           gia_tri=decimal_text(point) if high is None else "", don_vi=value["unit"], moc=bound,
                           tang_truong_pct=decimal_text(value.get("rate")), gia_tri_tu=decimal_text(point) if high is not None else "",
                           gia_tri_den=decimal_text(high))
                out.append(row)
                if old is not None and status == "da_dieu_chinh":
                    out.append({**row, "gia_tri": decimal_text(old), "gia_tri_tu": "", "gia_tri_den": "", "moc": "",
                                "ngay": "", "nguon_ngay": "", "tinh_chat": "ghi_lai_so_cu", "dieu_chinh": ""})
        if context is line or annual or revision_head and confirmed and (ADJUST.search(line) or matches and previous) and not period:
            previous = line
        elif YEAR.search(line) and not eligible(line, year) and not (matches and context and re.search(
                r"so với (?:thực hiện |kết quả |cùng kỳ )?(?:năm )?%s\b" % (year - 1), line, re.I)):
            previous = ""
        elif not matches or period or re.search(r"ghi nhận|mang về|hoàn thành|mục tiêu dài hạn", line, re.I):
            previous = ""
    return out


def row_value(row):
    return tuple(row.get(k) or "" for k in ("gia_tri", "don_vi", "tang_truong_pct", "gia_tri_tu", "gia_tri_den", "moc"))


def select(rows):
    """Áp thứ tự nguồn trong cùng phiên bản và ưu tiên điều chỉnh đã thông qua."""
    candidates = [r for r in rows if r.get("tinh_chat") != "ghi_lai_so_cu"]
    single = [r for r in candidates if not (r.get("moc") or "").startswith("kịch bản")]
    if single:
        candidates = single
    regular = [r for r in candidates if r.get("tinh_chat") != "de_xuat"]
    if regular:
        if any(r.get("tinh_chat") in {"da_thong_qua", "da_dieu_chinh"} for r in regular):
            candidates = regular
        else:
            candidates = [r for r in candidates if not (r.get("tinh_chat") == "de_xuat" and r.get("dieu_chinh"))]
    amended = [r for r in candidates if r.get("tinh_chat") == "da_dieu_chinh"]
    if amended:
        latest = max(r.get("ngay") or r["ngay_tin"] for r in amended)
        candidates = [r for r in amended if (r.get("ngay") or r["ngay_tin"]) == latest]
    if not candidates:
        return None
    return max(candidates, key=lambda r: (
        int(r.get("uu_tien") or 0), r.get("tinh_chat") in {"da_thong_qua", "da_dieu_chinh"},
        bool(r.get("ngay")), r.get("tinh_chat") != "de_xuat", bool(r.get("gia_tri") or r.get("gia_tri_tu")),
        r["ngay_tin"], r["news_id"],
    ))


def extract_all(news, year, events, until=None):
    groups = defaultdict(list)
    official = defaultdict(list)
    tickers = {item.get("TICKER") for item in news}
    for item in news:
        title = item.get("tieu_de") or ""
        published = day(item.get("ngay"))
        if (published and (until is None or published <= until) and eligible(title, year)
                and item.get("nguon") in {"HOSE", "HNX", "UPCoM"} and ADJUST.search(title)
                and re.search(r"kế hoạch (?:kinh doanh|sản xuất|hoạt động|ngân sách)|chỉ tiêu kế hoạch|chỉ tiêu.*kế hoạch", title, re.I)
                and not PROPOSAL.search(title)):
            official[item.get("TICKER")].append(published)
    for item in news:
        if until is None or (day(item.get("ngay")) or date.max) <= until:
            for row in extract(item, year, events, official[item.get("TICKER")], tickers):
                scenario = row["moc"] if row["moc"].startswith("kịch bản") else ""
                group = groups[row["ma"], row["chi_tieu"], scenario]
                if not any(r["news_id"] == row["news_id"] and row_value(r) == row_value(row)
                           and r["tinh_chat"] == row["tinh_chat"] for r in group):
                    group.append(row)
    result = []
    for _, rows in sorted(groups.items()):
        winner = select(rows)
        for row in sorted(rows, key=lambda r: (r["ngay_tin"], r["news_id"], row_value(r))):
            old = row["tinh_chat"] == "ghi_lai_so_cu" or (winner and winner["tinh_chat"] == "da_dieu_chinh" and
                   row["tinh_chat"] != "da_dieu_chinh" and row["ngay_tin"] <= winner["ngay_tin"])
            row["trang_thai"] = (("kich_ban" if row["moc"].startswith("kịch bản") else "dang_dung") if row is winner else "da_thay" if old else
                                 "trung_so" if winner and row_value(row) == row_value(winner) else "xung_dot")
            row["doi_chieu"] = winner["news_id"] if winner and row_value(row) != row_value(winner) else ""
            result.append(row)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tin", nargs="+", type=Path, help="Các tệp tin JSONL đã tải.")
    parser.add_argument("--nam", type=int, default=2026)
    parser.add_argument("--den-ngay", type=date.fromisoformat)
    parser.add_argument("--bundle-root", action="append", type=Path, default=[], help="Thư mục chứa lịch AGME trong bundle, có thể lặp.")
    parser.add_argument("--dau-ra", type=Path, default=ROOT / "references/ke-hoach-nam.csv")
    args = parser.parse_args()
    news = []
    for path in args.tin:
        with path.open(encoding="utf-8-sig") as stream:
            news.extend(json.loads(line) for line in stream if line.strip())
    rows = extract_all(news, args.nam, agm_dates(args.bundle_root), args.den_ngay)
    with NamedTemporaryFile("w", encoding="utf-8", newline="", dir=args.dau_ra.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            writer = csv.DictWriter(stream, fieldnames=HEADER, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
            stream.close()
            tmp.chmod(0o644)
            tmp.replace(args.dau_ra)
        finally:
            tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
