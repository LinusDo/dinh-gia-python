"""Nhãn khuyến nghị 5 mức của mẫu F2 và nhánh tiêu đề theo nhãn; code tính, mô hình không ghi đè.

total = (giá mục tiêu Z2 + cổ tức tiền mặt 12 tháng tới) / giá ngày chốt - 1
Mua ≥ +20% · Khả quan [+10%, +20%) · Trung lập [-10%, +10%) · Kém khả quan [-20%, -10%) · Bán < -20%
Ranh giới là đề xuất chờ Phòng PT xác nhận (D4). Giá mục tiêu là giá 12 tháng của Z2 (D1, 30/11/2026); không
truyền giá ruleset vào đây. Bản gốc: skill f2-trial scripts/label.py (giữ cùng số).

Tiêu đề (quy tắc "Tiêu đề báo cáo doanh nghiệp", 30/11/2026): Trung lập trở xuống thì "[MÃ] - Cập nhật nhanh" ghép
bằng code; Khả quan đến Mua thì "[MÃ] - [một luận điểm]" do AI chọn; thiếu nhãn, "Không đánh giá" hay nhãn lạ thì để
trống, trạng thái "Cần biên tập" kèm lý do.
Lô 4 (09/12/2026, PROVISIONAL, [đã ẩn] duyệt "sửa gì sửa hết lỗi"; BVH 08/12 "BVH - Cập nhật nhanh" chung chung): Trung lập, Kém
khả quan, Bán thì "[MÃ] - Cập nhật nhanh: <ý chính>" khi ô th.tieu_de của tong-hop qua kiểm (lib/f2_title.py); ô thiếu hay trượt
thì vẫn "[MÃ] - Cập nhật nhanh". Lô 9 áp dụng cả cho "Không đánh giá", "Chưa xếp hạng" và "Cần chuyên viên xem".

Mã tạm theo dõi (người dùng 30/11/2026, references/theo-doi.json): mã trong danh sách không xếp theo thang; nhãn là
"Không đánh giá" (label_for), tiêu đề đi nhánh "Cập nhật nhanh", không viết luận điểm khuyến nghị. Mọi chỗ tính nhãn của một
mã gọi label_for hoặc theo_doi; label(total) giữ nguyên cho thang 5 mức.
"""
import json
import os

# Phát lại đúng phiên bản của báo cáo lưu. Luồng mặc định luôn dùng F2 v2.
PHAT_LAI_G87 = os.environ.get("RT_F2_REPLAY") == "G87"

SCALE = ((0.20, "Mua"), (0.10, "Khả quan"), (-0.10, "Trung lập"), (-0.20, "Kém khả quan"))
LABELS = ("Mua", "Khả quan", "Trung lập", "Kém khả quan", "Bán")
THESIS_LABELS = ("Mua", "Khả quan")
QUICK_LABELS = ("Trung lập", "Kém khả quan", "Bán")
QUICK_TITLE = "Cập nhật nhanh"
QUICK_SEP = ": "   # lô 4: "[MÃ] - Cập nhật nhanh: <ý chính>"
PUBLICATION_TYPE = "Báo cáo doanh nghiệp"
WATCH_LABEL = "Tạm theo dõi"  # Chỉ để đọc và chuyển đổi nhãn cũ.
KDG = "Không đánh giá"
CAN_XEM = "Cần chuyên viên xem"
# Lô 43 (PROVISIONAL, flow.json z2.phu_thi_truong): mã ngoài rổ 100 mã chưa đủ điều kiện xếp hạng (bậc C của lib/phu_thi_truong.py) không
# có giá mục tiêu, chỉ có giá tham khảo; tiêu đề đi nhánh "Cập nhật nhanh", không viết luận điểm khuyến nghị.
CHUA_XEP_HANG = "Chưa xếp hạng"
if PHAT_LAI_G87:
    QUICK_STATUS = (WATCH_LABEL, CHUA_XEP_HANG, CAN_XEM)
else:
    QUICK_STATUS = (KDG, WATCH_LABEL, CHUA_XEP_HANG, CAN_XEM)
WATCH_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "references",
                          "theo-doi.json")
_watch = None


def total_return(tp, price, dps_12m=0.0):
    if not price or price <= 0:
        raise ValueError("giá ngày chốt phải dương")
    if PHAT_LAI_G87:
        return (tp + (dps_12m or 0.0)) / price - 1
    else:
        return None if dps_12m is None else (tp + dps_12m) / price - 1


def label(total):
    if PHAT_LAI_G87:
        for floor, name in SCALE:
            if total >= floor:
                return name
    else:
        for floor, name in SCALE:
            if round(total, 12) >= floor:
                return name
    return "Bán"


def watch_list():
    """{MÃ: mục} của references/theo-doi.json, đọc một lần mỗi tiến trình; không có tệp thì rỗng. Mục có `nhan` khác
    "Không đánh giá" thì báo lỗi (tệp cấu hình sai), không tự đổi."""
    global _watch
    if PHAT_LAI_G87:
        if _watch is None:
            data = {}
            if os.path.exists(WATCH_FILE):
                with open(WATCH_FILE, encoding="utf-8") as f:
                    data = json.load(f)
            out = {}
            for ticker, entry in (data.get("ma") or {}).items():
                if (entry or {}).get("nhan", WATCH_LABEL) != WATCH_LABEL:
                    raise ValueError(f"theo-doi.json: mã {ticker} có nhan {entry.get('nhan')!r}, chỉ nhận \"{WATCH_LABEL}\"")
                out[str(ticker).strip().upper()] = dict(entry or {})
            _watch = out
    else:
        if _watch is None:
            data = {}
            if os.path.exists(WATCH_FILE):
                with open(WATCH_FILE, encoding="utf-8") as f:
                    data = json.load(f)
            out = {}
            for ticker, entry in (data.get("ma") or {}).items():
                if (entry or {}).get("nhan", WATCH_LABEL) not in (WATCH_LABEL, KDG):
                    raise ValueError(f"theo-doi.json: mã {ticker} có nhan {entry.get('nhan')!r}, chỉ nhận \"{KDG}\" và nhãn cũ \"{WATCH_LABEL}\"")
                out[str(ticker).strip().upper()] = dict(entry or {})
            _watch = out
    return _watch


def theo_doi(ticker):
    """{nhan, ly_do} khi mã đang tạm theo dõi, không kết luận (references/theo-doi.json); không thì None."""
    entry = watch_list().get(str(ticker or "").strip().upper())
    if entry is None:
        return None
    if PHAT_LAI_G87:
        return {"nhan": WATCH_LABEL, "ly_do": str(entry.get("ly_do") or "").strip()}
    else:
        return {"nhan": KDG, "ly_do": str(entry.get("ly_do") or "").strip()}


def label_for(ticker, total):
    """Nhãn của một mã: "Không đánh giá" khi mã trong danh sách theo dõi (kể cả khi thiếu tổng lợi suất); không thì label(total),
    hoặc None khi thiếu tổng lợi suất."""
    watch = theo_doi(ticker)
    if watch:
        return watch["nhan"]
    return None if total is None else label(total)


def title_branch(final_label):
    """(nhánh, lý do): 'cap_nhat_nhanh', 'luan_diem' hoặc 'can_bien_tap'. Chỉ đọc nhãn cuối đã chốt của chính báo cáo.
    Các trạng thái chưa có khuyến nghị đi nhánh cập nhật nhanh."""
    if quick_has_point(final_label):
        return "cap_nhat_nhanh", None
    if final_label in THESIS_LABELS:
        return "luan_diem", None
    if not final_label:
        return "can_bien_tap", "thiếu khuyến nghị cuối"
    if PHAT_LAI_G87:
        if str(final_label).strip().lower() == "không đánh giá":
            return "can_bien_tap", "khuyến nghị là Không đánh giá"
    return "can_bien_tap", f"nhãn chưa có trong thang: {final_label}"


def quick_title(ticker, y_chinh=None):
    """"[MÃ] - Cập nhật nhanh", hoặc "[MÃ] - Cập nhật nhanh: <ý chính>" khi có ý chính đã qua kiểm (lô 4)."""
    head = f"{ticker.upper()} - {QUICK_TITLE}"
    return f"{head}{QUICK_SEP}{y_chinh}" if y_chinh else head


def quick_head(ticker):
    """Phần đứng trước ý chính: "[MÃ] - Cập nhật nhanh: " (để tính độ dài cả tiêu đề)."""
    return quick_title(ticker) + QUICK_SEP


def quick_has_point(final_label):
    """Nhánh có thể ghép một ý chính vào tiêu đề cập nhật nhanh."""
    return final_label in QUICK_LABELS or final_label in QUICK_STATUS


def scale_rows():
    """Dải điểm của từng mức, gồm cận dưới và loại cận trên theo label()."""
    def pct(x):
        return f"{x * 100:+.0f}%".replace("-", "−")
    rows, upper = [], None
    for floor, name in SCALE:
        rows.append((name, f"≥ {pct(floor)}" if upper is None else f"{pct(floor)} đến dưới {pct(upper)}"))
        upper = floor
    rows.append(("Bán", f"< {pct(upper)}"))
    return rows
