"""Sửa gói sa_pack (ZT-71) sau khi ztools dựng, ở lớp research-tools: dòng của khung bài, khối ti-data, dữ kiện, ô, lời nhắc.

Mọi sửa giữ đúng hợp đồng mà ZT-72 sa_render kiểm: `skeleton_sha256` tính lại, `slot_lines` dò lại từ chỗ đặt ô trong khung,
khối ti-data in lại đúng bố cục của ZT-71 (mỗi mục một dòng, khoá xếp theo chữ cái), `doc_id` đổi đuôi khi nội dung đổi (cùng
đầu vào cho cùng đuôi). Không gọi mô hình, không có giờ chạy hay số ngẫu nhiên.
"""
import fnmatch
import hashlib
import json
import re

PLACEHOLDER = re.compile(r"\{\{slot:([A-Za-z0-9_.:-]+?)(#counter)?\}\}")
MARKER = re.compile(r"\[S\d+(?:\s*[,;]\s*S\d+)*\]")
TIDATA_OPEN = "```json ti-data"


def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ZT-61 tìm giá trị ti-data trong kết quả tool (A-TIDATA-NOT-IN-TOOL-OUTPUT) và trong số được phép (R-TH-NUM-NOT-ALLOWED) qua khoá
# round(|v|, 9) (Pool của research_md_check), sai số cho phép là nửa đơn vị chữ số cuối của giá trị ti-data cộng 1e-9 tương đối.
# Giá trị |v| < 0,5 in đủ 17 chữ số (0.03383567659249742) thì lệch khoá đã làm tròn hơn sai số, nên bị báo dù ti-data và tệp tool
# ghi đúng một số (MSN 27/11: upside, tổng lợi suất 0,03%). Số mà research-tools ghi cả vào ti-data lẫn tệp synthesis_inputs dẫn
# xuất (số bài Z2, doanh thu theo mảng, S0 không có S3) làm tròn đúng 9 chữ số như khoá của ZT-61: hai nơi cùng một giá trị.
TIDATA_DECIMALS = 9


def tidata_number(value):
    """Số ghi vào ti-data và tệp synthesis_inputs dẫn xuất: số thực làm tròn TIDATA_DECIMALS chữ số; số nguyên giữ nguyên."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or isinstance(value, int):
        return value
    return round(value, TIDATA_DECIMALS)


def matches(ident, patterns):
    """Id khớp một mẫu fnmatch trong danh sách."""
    return any(fnmatch.fnmatchcase(ident, p) for p in patterns or [])


def tidata_text(td):
    """Khối ti-data in theo bố cục của ZT-71: `{`, mỗi khoá một dòng, mỗi mục của danh sách một dòng, `}`."""
    out, items = ["{"], list(td.items())
    for n, (key, value) in enumerate(items):
        comma = "," if n < len(items) - 1 else ""
        if isinstance(value, list):
            if not value:
                out.append(f'"{key}": []{comma}')
                continue
            out.append(f'"{key}": [')
            out += [json.dumps(e, ensure_ascii=False, sort_keys=True) + ("," if i < len(value) - 1 else "")
                    for i, e in enumerate(value)]
            out.append("]" + comma)
        else:
            out.append(f"{json.dumps(key)}: {json.dumps(value, ensure_ascii=False)}{comma}")
    out.append("}")
    return out


class Pack:
    """Một gói sa_pack đang sửa: khung bài tách dòng, ti-data đã đọc, dữ kiện và ô theo id."""

    def __init__(self, pack):
        self.pack = pack
        lines = pack["skeleton"].split("\n")
        start = lines.index(TIDATA_OPEN)
        end = lines.index("```", start + 1)
        self.head, self.tail = lines[:start + 1], lines[end:]
        self.td = json.loads("\n".join(lines[start + 1:end]))
        self.body = self.head  # các dòng trước khối ti-data (front matter và thân bài)
        self.changes = []

    # ------------------------------------------------------------------------------------------------ khung bài
    def front_end(self):
        return self.head.index("---", 1)

    def section_range(self, title):
        """(dòng tiêu đề, dòng kết thúc) của một mục H2 trong self.head, chỉ số 0; None khi không có."""
        try:
            at = self.head.index(f"## {title}")
        except ValueError:
            return None
        end = next((i for i in range(at + 1, len(self.head)) if self.head[i].startswith("## ")), len(self.head) - 1)
        return at, end

    def edit_lines(self, rule):
        """Một luật dòng của flow.json: {section (tuỳ chọn), match (regex), replace (văn bản) | drop: true}; trả số dòng đã sửa."""
        rx = re.compile(rule["match"])
        rng = self.section_range(rule["section"]) if rule.get("section") else (self.front_end(), len(self.head) - 1)
        if rng is None:
            return 0
        hit = [i for i in range(rng[0] + 1, rng[1]) if rx.search(self.head[i])]
        for i in reversed(hit):
            if rule.get("drop"):
                del self.head[i]
            else:
                self.head[i] = rx.sub(rule["replace"], self.head[i]) if rule.get("sub") else rule["replace"]
        if hit and rule.get("drop") and rule.get("neu_trong") and rule.get("section"):
            # Lô 39: bỏ dòng làm mục rỗng (bài Định giá dựng bằng code chỉ còn câu bất đồng về upside) thì in câu thay, không chữ số
            # (tầng A bắt mục rỗng A-STRUCT-SECTION-EMPTY).
            rng = self.section_range(rule["section"])
            if rng and not any(self.head[i].strip() for i in range(rng[0] + 1, rng[1])):
                self.head[rng[0] + 1:rng[0] + 1] = ["", rule["neu_trong"]]
        if hit:
            self.changes.append({"rule": rule.get("id") or rule["match"], "lines": len(hit)})
        return len(hit)

    def insert_after(self, section, lines, before_blank=True):
        """Chèn dòng vào cuối một mục (trước dòng trống cuối mục)."""
        rng = self.section_range(section)
        if rng is None:
            return False
        at = rng[1]
        while before_blank and at > rng[0] + 1 and not self.head[at - 1].strip():
            at -= 1
        self.head[at:at] = lines
        return True

    def front_list_append(self, key, line):
        """Thêm một dòng `  - …` vào danh sách `key:` của front matter (dạng nhiều dòng hoặc `key: []`); dòng đã có thì thôi (lô 39: bài
        Định giá vừa là đầu vào ZT-63 vừa là nguồn giá của bản tổng hợp, không ghi hai lần)."""
        end = self.front_end()
        if line in self.head[1:end]:
            return
        for i in range(1, end):
            if self.head[i] == f"{key}: []":
                self.head[i] = f"{key}:"
                self.head.insert(i + 1, line)
                return
            if self.head[i] == f"{key}:":
                j = i + 1
                while j < end and self.head[j].startswith("  "):
                    j += 1
                self.head.insert(j, line)
                return
        raise KeyError(f"front matter không có {key}")

    def front_set(self, key, value):
        for i in range(1, self.front_end()):
            if self.head[i].startswith(f"{key}:"):
                self.head[i] = f"{key}: {value}"
                return
        raise KeyError(f"front matter không có {key}")

    def set_refusal_reason(self, field, reason):
        """Đổi lý do của một câu THIẾU ĐẦU VÀO ở cả ba nơi (front matter, ti-data, thân bài) để ZT-61 thấy khớp nhau."""
        old = next((r.get("reason") for r in self.td.get("refusals") or [] if isinstance(r, dict) and r.get("field") == field), None)
        if old is None or old == reason:
            return False
        for r in self.td["refusals"]:
            if isinstance(r, dict) and r.get("field") == field:
                r["reason"] = reason
        end = self.front_end()
        for i in range(1, end):
            if self.head[i].startswith("  - {") and f'"field": {json.dumps(field, ensure_ascii=False)}' in self.head[i]:
                entry = json.loads(self.head[i][4:])
                entry["reason"] = reason
                self.head[i] = "  - " + json.dumps(entry, ensure_ascii=False, sort_keys=True)
        for i in range(end + 1, len(self.head)):
            if self.head[i] == f"THIẾU ĐẦU VÀO: {field} — {old}.":
                self.head[i] = f"THIẾU ĐẦU VÀO: {field} — {reason}."
        self.changes.append({"rule": "refusal_reason", "field": field})
        return True

    def next_source_id(self):
        ids = [int(s["id"][1:]) for s in self.pack["sources"] if re.fullmatch(r"S\d+", s["id"])]
        return f"S{max(ids, default=0) + 1}"

    def add_source(self, source):
        """Một nguồn mới: vào `sources` của gói và của front matter."""
        self.pack["sources"].append(source)
        self.front_list_append("sources", "  - " + json.dumps(source, ensure_ascii=False, sort_keys=True))

    def mark_table_captions(self):
        """Câu dẫn của bảng (dòng thân bài ngay trước một bảng, có thể cách dòng trống; không phải ô, tiêu đề hay dòng bảng) mà tầng A
        bắt A2 (chữ số không có dấu nguồn) mang dấu nguồn của bảng nó dẫn: dấu đầu tiên trong các dòng của bảng, đặt trước ':' hay
        '.' cuối câu (như Pack.mark_fixed của ZT-71). Không đổi chữ, không thêm số. Trả số dòng đã sửa."""
        from lib.gate import numbers_without_source
        done = 0
        for i in range(self.front_end() + 1, len(self.head)):
            line = self.head[i]
            if not line.strip() or "{{slot:" in line or line.lstrip().startswith(("|", "#", "```")) or not numbers_without_source(line):
                continue
            j = i + 1
            while j < len(self.head) and not self.head[j].strip():
                j += 1
            mark = None
            while j < len(self.head) and self.head[j].lstrip().startswith("|") and not mark:
                m = MARKER.search(self.head[j])
                mark = m.group(0) if m else None
                j += 1
            if not mark:
                continue
            t = line.rstrip()
            self.head[i] = f"{t[:-1]} {mark}{t[-1]}" if t[-1:] in (":", ".") else f"{t} {mark}"
            done += 1
        if done:
            self.changes.append({"rule": "cau_dan_bang", "lines": done})
        return done

    # ------------------------------------------------------------------------------------------------ dữ kiện, ô
    def drop_facts(self, patterns):
        """Bỏ dữ kiện khớp mẫu khỏi gói: danh sách dữ kiện, may_cite/must_cite của ô, ti-data (metrics, proposals) và fields
        của claims. Trả danh sách id đã bỏ."""
        gone = {f["id"] for f in self.pack["facts"] if matches(f["id"], patterns)}
        for part in ("metrics", "proposals"):
            gone |= {e["id"] for e in self.td.get(part) or [] if matches(e.get("id", ""), patterns)}
        if not gone:
            return []
        self.pack["facts"] = [f for f in self.pack["facts"] if f["id"] not in gone]
        self.pack["trace"] = [t for t in self.pack.get("trace") or [] if t.get("id") not in gone]
        for slot in self.pack["slots"]:
            for key in ("may_cite", "must_cite"):
                slot[key] = [x for x in slot.get(key) or [] if x not in gone]
        for part in ("metrics", "proposals"):
            self.td[part] = [e for e in self.td.get(part) or [] if e.get("id") not in gone]
        for claim in self.td.get("claims") or []:
            claim["fields"] = [x for x in claim.get("fields") or [] if x not in gone]
            ce = claim.get("counter_evidence")
            if isinstance(ce, dict):
                ce["fields"] = [x for x in ce.get("fields") or [] if x not in gone]
        self.changes.append({"rule": "drop_facts", "ids": sorted(gone)})
        return sorted(gone)

    def rename_tidata(self, part, pick, suffix):
        """Đổi id các mục ti-data `part` mà pick(mục) đúng thành id + suffix (và cùng id trong dữ kiện, ô, claims)."""
        renamed = {}
        for e in self.td.get(part) or []:
            if pick(e) and not e["id"].endswith(suffix):
                renamed[e["id"]] = e["id"] + suffix
                e["id"] += suffix
        if not renamed:
            return {}
        for f in self.pack["facts"]:
            f["id"] = renamed.get(f["id"], f["id"])
        for t in self.pack.get("trace") or []:
            t["id"] = renamed.get(t.get("id"), t.get("id"))
        for slot in self.pack["slots"]:
            for key in ("may_cite", "must_cite"):
                slot[key] = [renamed.get(x, x) for x in slot.get(key) or []]
        self.changes.append({"rule": "rename", "ids": renamed})
        return renamed

    def uncite(self, ids):
        """Bỏ các id khỏi may_cite/must_cite của mọi ô (dữ kiện vẫn ở ti-data, không còn trích được)."""
        ids = set(ids)
        for slot in self.pack["slots"]:
            for key in ("may_cite", "must_cite"):
                slot[key] = [x for x in slot.get(key) or [] if x not in ids]

    def add_facts(self, facts):
        have = {f["id"] for f in self.pack["facts"]}
        self.pack["facts"] += [f for f in facts if f["id"] not in have]

    def slot(self, sid):
        return next((s for s in self.pack["slots"] if s["id"] == sid), None)

    def add_slot(self, slot):
        self.pack["slots"].append(slot)

    # ------------------------------------------------------------------------------------------------ lời nhắc
    def prompt_lines(self, drop_context=(), slot_instruction=None, extra_facts=(), extra_slots=()):
        """Viết lại phần biến của lời nhắc: dòng DỮ KIỆN theo dữ kiện còn trích được, bỏ dòng NGỮ CẢNH khớp drop_context,
        dòng ô theo may_cite và hướng dẫn mới, thêm dòng dữ kiện và ô mới."""
        block = self.pack.get("prompt_block") or {}
        text = block.get("variable")
        if not text:
            return
        cited = {x for s in self.pack["slots"] for x in (s.get("may_cite") or []) + (s.get("must_cite") or [])}
        facts = {f["id"] for f in self.pack["facts"]}
        cited |= {f["id"] for f in self.pack["facts"] if f.get("context")}  # dữ kiện chỉ để đọc (không ô nào trích)
        slots = {s["id"]: s for s in self.pack["slots"]}
        if "kq.nhan.vs_plan" in slots:
            # Ô chọn không trích số nhưng phải đọc đủ tiến độ, kỳ và mốc đối chiếu.
            for f in self.pack["facts"]:
                if f["id"].startswith("plan.") and f["id"].endswith((".pct_plan", ".benchmark_pct")):
                    f["context"] = True
                    cited.add(f["id"])
        out, part, pending = [], None, list(extra_facts)
        rx_drop = [re.compile(x) for x in drop_context]
        for line in text.split("\n"):
            if line.startswith(("NGỮ CẢNH", "SLOT CẦN VIẾT")) and part == "facts":
                out += pending
                pending = []
            if line.startswith("DỮ KIỆN"):
                part = "facts"
            elif line.startswith("NGỮ CẢNH"):
                part = "context"
            elif line.startswith("SLOT CẦN VIẾT"):
                part = "slots"
            elif part == "facts" and " | " in line:
                fid = line.split(" | ", 1)[0]
                if fid not in facts or fid not in cited:
                    continue
            elif part == "context" and any(r.search(line) for r in rx_drop):
                continue
            elif part == "slots" and " | " in line:
                sid = line.split(" | ", 1)[0]
                slot = slots.get(sid)
                if slot is None:
                    continue
                cols = line.split(" | ")
                for k, col in enumerate(cols):
                    if col.startswith(("được dùng: ", "phải trích: ")) or col == "không trích số":
                        cols[k] = self.cite_text(slot)
                if slot_instruction and sid in slot_instruction:
                    cols[-1] = slot_instruction[sid]
                line = " | ".join(cols)
            out.append(line)
        out += pending + list(extra_slots)
        block["variable"] = "\n".join(out)

    def cite_text(self, slot):
        """Cột dữ kiện của một ô trong lời nhắc, gọn: `phải trích` nêu từng id; `được dùng` là "mọi dữ kiện ở trên" khi ô được
        trích mọi dữ kiện, "mọi dữ kiện <tiền tố>*" khi đúng mọi dữ kiện một tiền tố, else danh sách id."""
        must = list(slot.get("must_cite") or [])
        may = [x for x in slot.get("may_cite") or [] if x not in must]
        every = [f["id"] for f in self.pack["facts"] if f["id"] not in must]
        parts = [f"phải trích: {', '.join(must)}"] if must else []
        if may:
            pre = may[0].split(".", 1)[0] + "." if "." in may[0] else None
            same = [x for x in every if pre and x.startswith(pre)]
            if set(may) == set(every):
                parts.append("được dùng: mọi dữ kiện ở trên")
            elif pre and set(may) == set(same) and len(may) > 3:
                parts.append(f"được dùng: mọi dữ kiện {pre}*")
            else:
                parts.append("được dùng: " + ", ".join(may))
        return "; ".join(parts) or "không trích số"

    # ------------------------------------------------------------------------------------------------ chốt gói
    def finish(self, salt):
        """Ghép lại khung, đổi đuôi doc_id theo salt, tính lại skeleton_sha256 và slot_lines; trả gói."""
        lines = self.head + tidata_text(self.td) + self.tail
        old = self.pack["doc_id"]
        if self.changes:
            new = old.rsplit(".", 1)[0] + "." + sha256(f"{old}|{salt}|{json.dumps(self.changes, ensure_ascii=False, sort_keys=True)}")[:8]
            lines = [f"doc_id: {new}" if line == f"doc_id: {old}" else line for line in lines]
            self.pack["doc_id"] = new
        slot_lines = {}
        for no, line in enumerate(lines, 1):
            for m in PLACEHOLDER.finditer(line):
                slot_lines.setdefault(m.group(1), []).append(no)
        self.pack["slot_lines"] = {k: slot_lines[k] for k in sorted(slot_lines)}
        self.pack["skeleton"] = "\n".join(lines)
        self.pack["skeleton_sha256"] = sha256(self.pack["skeleton"])
        return self.pack


def table_captions(role, pack):
    """Lọc sau gói `cau_dan_bang` của flow.json: câu dẫn của bảng có chữ số mà không có dấu nguồn mang dấu nguồn của bảng (vai có
    tầng A kiểm A2); trả (gói, thay đổi). Tắt, vai do ZT-61 kiểm số hay gói từ chối thì giữ nguyên."""
    from lib.roles import FLOW, spec
    cfg = FLOW.get("cau_dan_bang") or {}
    if not cfg.get("enabled") or spec(role)["tool_checks_numbers"] or pack.get("status") == "refused":
        return pack, []
    p = Pack(pack)
    if not p.mark_table_captions():
        return pack, []
    salt = "cau-dan-1" + sha256(json.dumps(cfg, ensure_ascii=False, sort_keys=True))[:12]
    return p.finish(salt), list(p.changes)


# ------------------------------------------------------------------------------------------------ lô 7: số trần của câu từ chối
# Lô 7 (09/12/2026; VCK 08/12, F2 117 mã ở máy trên lô 4): ZT-71 viết lý do từ chối của khung "chuỗi giá của bộ chấm bắt đầu 2025-12-16,
# ngắn hơn 52 tuần" (ptkt, mục Xu hướng): số 52 là số của khung, không dấu nguồn, không có trong ti-data, lớn hơn 31 nên ZT-61 bắt
# A-NUM-UNSOURCED và A-NUM-NOT-IN-TIDATA ở dòng khung (lỗi khung, không ô nào viết lại được): ptkt trượt cả 5 lần, lượt không định giá,
# không nhãn. Lọc sau gói viết số nguyên trần (32–999, không dính ngày, số thập phân hay dấu) của lý do từ chối bằng chữ, như tên trường
# "cao thấp năm mươi hai tuần" của chính ZT-71; đổi đủ mọi chỗ cùng lý do (front matter, ti-data, thân bài, refusals của gói).
CHU_SO = ("không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín")
SO_TRAN = re.compile(r"(?<![\w.,/:%\[-])(\d{2,3})(?![\w.,/:%\]-])")


def so_thanh_chu(n):
    """Số nguyên 0–999 viết bằng chữ tiếng Việt (52 → 'năm mươi hai', 105 → 'một trăm lẻ năm', 15 → 'mười lăm', 21 → 'hai mươi mốt')."""
    n = int(n)
    if not 0 <= n <= 999:
        raise ValueError(n)
    tram, chuc, dv = n // 100, n // 10 % 10, n % 10
    out = [CHU_SO[tram], "trăm"] if tram else []
    if chuc == 0:
        if dv and tram:
            out += ["lẻ", CHU_SO[dv]]
        elif not tram:
            out.append(CHU_SO[dv])
        return " ".join(out)
    out += ["mười"] if chuc == 1 else [CHU_SO[chuc], "mươi"]
    if dv:
        out.append("mốt" if dv == 1 and chuc > 1 else "lăm" if dv == 5 else CHU_SO[dv])
    return " ".join(out)


def ly_do_khong_so_tran(text):
    """Lý do từ chối với số nguyên trần lớn hơn 31 (ZT-61 không miễn) viết bằng chữ; số nhỏ, ngày, số thập phân giữ nguyên."""
    return SO_TRAN.sub(lambda m: so_thanh_chu(m.group(1)) if int(m.group(1)) > 31 else m.group(1), str(text))


def refusal_numbers(role, pack):
    """Lọc sau gói (lô 7): lý do của mọi câu THIẾU ĐẦU VÀO có số nguyên trần > 31 thì viết số bằng chữ ở mọi chỗ (Pack.set_refusal_reason,
    cùng lý do ở `refusals` của gói và `reason` của chỉ số ti-data thiếu); trả (gói, thay đổi)."""
    rows = [r for r in (pack.get("refusals") or []) if isinstance(r, dict) and isinstance(r.get("reason"), str)]
    if not any(ly_do_khong_so_tran(r["reason"]) != r["reason"] for r in rows):
        return pack, []
    p = Pack(pack)
    for r in [r for r in p.td.get("refusals") or [] if isinstance(r, dict) and isinstance(r.get("reason"), str)]:
        old = r["reason"]
        new = ly_do_khong_so_tran(old)
        if new == old or not p.set_refusal_reason(r.get("field"), new):
            continue
        for m in p.td.get("metrics") or []:
            if isinstance(m, dict) and m.get("reason") == old:
                m["reason"] = new
        for x in rows:
            if x.get("reason") == old:
                x["reason"] = new
    if not p.changes:
        return pack, []
    for c in p.changes:
        c["rule"] = "so_tran_tu_choi"
    return p.finish("so-tran-1"), list(p.changes)
