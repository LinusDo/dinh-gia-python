"""lap_luan — bản ghi lập luận có cấu trúc cho mỗi luận điểm (trước khi viết bài Tổng hợp) và bộ kiểm bằng code.

Demo P0 lớp bối cảnh, 03/12/2026, PROVISIONAL. AI chọn nguyên nhân, chất xúc tác, ngưỡng sai từ thẻ bối cảnh và số liệu; công cụ kiểm mỗi ý
dẫn tới một mục có thật (thẻ, tin bản quyền, BCTC, F2). Bản ghi không in ra cho khách. Bảy ý:
  y1_quan_sat          số nào đổi                                    {chu, dan_chung}
  y2_nguyen_nhan       phần doanh nghiệp, phần thị trường, có nguồn {doanh_nghiep: {chu, dan_chung}, thi_truong: {chu, dan_chung}}
  y3_ben_vung          một lần hay lặp lại, điều kiện lặp lại       {chu, loai: mot_lan|lap_lai|chua_ro, dieu_kien}
  y4_thi_truong_phan_anh  bội số, giá 6–12 tháng so VN-Index, ngành  {chu, dan_chung}
  y5_khac_biet         chỗ mình nhìn khác thị trường, dựa dữ kiện nào {chu, dan_chung}
  y6_chat_xuc_tac      sự kiện có ngày sắp tới                       [{su_kien, ngay, dan_chung}]
  y7_nguong_sai        biến bên ngoài và mức ngưỡng                  {bien (khoá thẻ), so, don_vi, chieu: duoi|tren, chu, dan_chung}
Luật kiểm (kiem_ban_ghi, kiem_bai):
- ý 2 cần dẫn chứng hợp lệ. Ý 6 tùy chọn, có ngày sau ngày dữ liệu và có dẫn chứng khi nêu;
- thiếu ý 2, 4 hoặc 5 (hoặc ý 2 không có dẫn chứng hợp lệ) thì bản ghi hạ thành "quan_sat";
- ý 7 phải là biến bên ngoài (biến cấp vĩ mô hoặc ngành của danh mục) có ngưỡng là số;
- khuyến nghị ngược chiều giá 6–12 tháng (Mua, Khả quan khi giá giảm; Kém khả quan, Bán khi giá tăng) thì bài phải có ít nhất một luận
  điểm đủ ý 4–5 có dẫn chứng; thiếu thì lỗi cấp bài.
Khoá dẫn chứng: the:<khoá thẻ>#<id>, tin:<NEWS_ID>, bctc:<MÃ>#<kỳ>.<cột>, f2:<mã trường>, khuon:<MÃ>#<mục>. Chỉ mục do người gọi dựng
(lib/boi_canh.muc_cua_the cho thẻ). Hàm thuần.
"""
import datetime as dt
import re

from lib import su_kien

KHONG_CO_BIEN = "chưa có dữ liệu biến bên ngoài cho ngành này"   # cùng câu với lib/the_gbq.KHONG_CO_BIEN

Y = ("y1_quan_sat", "y2_nguyen_nhan", "y3_ben_vung", "y4_thi_truong_phan_anh", "y5_khac_biet")
TICH_CUC = ("Mua", "Khả quan")
TIEU_CUC = ("Kém khả quan", "Bán")
NGUONG_NGUOC_CHIEU = -5.0  # % : giá 6 hoặc 12 tháng giảm quá mức này (hoặc tăng quá mức đối xứng) thì coi là ngược chiều


def _ngay(s):
    """DD/MM/YYYY, YYYY-MM-DD hoặc MM/YYYY (ngày cuối không rõ: lấy ngày 1 của tháng) → date."""
    s = str(s or "").strip()
    for f in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s[:10], f).date()
        except ValueError:
            pass
    m = re.fullmatch(r"(\d{1,2})/(\d{4})", s)
    if m:
        return dt.date(int(m.group(2)), int(m.group(1)), 1)
    return None


def _co_chu(x):
    return isinstance(x, dict) and bool(str(x.get("chu") or "").strip())


def _khoa(x):
    """Khoá dẫn chứng dạng chuỗi hoặc danh sách chuỗi → danh sách chuỗi (kiểu khác bỏ qua)."""
    if isinstance(x, str):
        return [x]
    return [d for d in (x or []) if isinstance(d, str)] if isinstance(x, (list, tuple)) else []


def _dan_chung_hop_le(ds, chi_muc):
    ds = _khoa(ds)
    return [d for d in ds if d in chi_muc], [d for d in ds if d not in chi_muc]


def kiem_ban_ghi(bg, chi_muc, ngay_du_lieu, bien_ben_ngoai):
    """{id, muc: luan_diem|quan_sat, loi, canh_bao} của một bản ghi. `chi_muc`: tập khoá dẫn chứng có thật; `bien_ben_ngoai`: tập khoá
    thẻ của biến cấp vĩ mô, ngành."""
    loi, cb, ha = [], [], []
    day0 = _ngay(ngay_du_lieu)
    for y in Y:
        if y not in bg:
            (ha if y in ("y2_nguyen_nhan", "y4_thi_truong_phan_anh", "y5_khac_biet") else loi).append(f"thiếu {y}")
    # ý 1
    if "y1_quan_sat" in bg and not _co_chu(bg["y1_quan_sat"]):
        loi.append("y1_quan_sat: thiếu chữ")
    # ý 2: hai phần, có nguồn
    nn = bg.get("y2_nguyen_nhan") or {}
    if nn:
        tot = []
        for phan in ("doanh_nghiep", "thi_truong"):
            p = nn.get(phan)
            if not _co_chu(p):
                cb.append(f"y2_nguyen_nhan: thiếu phần {phan}")
                continue
            ok, sai = _dan_chung_hop_le(p.get("dan_chung"), chi_muc)
            tot += ok
            if sai:
                loi.append(f"y2_nguyen_nhan.{phan}: dẫn chứng không có trong chỉ mục: {', '.join(sai)}")
        if not tot:
            ha.append("y2_nguyen_nhan: không có dẫn chứng hợp lệ")
            loi.append("y2_nguyen_nhan: phải có nguồn")
    # ý 3
    bv = bg.get("y3_ben_vung") or {}
    if bv and bv.get("loai") not in ("mot_lan", "lap_lai", "chua_ro"):
        loi.append("y3_ben_vung: loai phải là mot_lan, lap_lai hoặc chua_ro")
    # ý 4, 5
    for y in ("y4_thi_truong_phan_anh", "y5_khac_biet"):
        p = bg.get(y)
        if p is None:
            continue
        if not _co_chu(p):
            ha.append(f"{y}: thiếu chữ")
            continue
        ok, sai = _dan_chung_hop_le(p.get("dan_chung"), chi_muc)
        if sai:
            loi.append(f"{y}: dẫn chứng không có trong chỉ mục: {', '.join(sai)}")
        if not ok:
            ha.append(f"{y}: không có dẫn chứng hợp lệ")
    # ý 6: có ngày sắp tới, có nguồn
    xt = bg.get("y6_chat_xuc_tac")
    if xt is not None:
        if not isinstance(xt, list):
            loi.append("y6_chat_xuc_tac: phải là danh sách sự kiện")
        for i, s in enumerate(xt if isinstance(xt, list) else [], 1):
            if not isinstance(s, dict):
                loi.append(f"y6_chat_xuc_tac[{i}]: phải là {{su_kien, ngay, dan_chung}}")
                continue
            d = _ngay(s.get("ngay"))
            if d is None:
                loi.append(f"y6_chat_xuc_tac[{i}]: ngày {s.get('ngay')!r} không đọc được")
            elif day0 and d <= day0:
                loi.append(f"y6_chat_xuc_tac[{i}]: ngày {s.get('ngay')} không sau ngày dữ liệu")
            ok, sai = _dan_chung_hop_le(s.get("dan_chung"), chi_muc)
            if not ok:
                loi.append(f"y6_chat_xuc_tac[{i}]: phải có nguồn")
            if sai:
                loi.append(f"y6_chat_xuc_tac[{i}]: dẫn chứng không có trong chỉ mục: {', '.join(sai)}")
    # ý 7: biến bên ngoài có ngưỡng số
    ns = bg.get("y7_nguong_sai")
    if ns is not None and not isinstance(ns, dict):
        loi.append("y7_nguong_sai: phải là một đối tượng {bien, so, hien_tai, ky, chieu, chu, dan_chung}")
        ns = None
    if ns is not None and ns.get("bien") is None:
        chu = str(ns.get("chu") or "").strip().lower()
        if KHONG_CO_BIEN in chu:
            cb.append("y7_nguong_sai: chưa chọn biến phù hợp cho luận điểm")
        elif chu:
            loi.append("y7_nguong_sai: bỏ lời phản chứng khi chưa chọn được biến")
    elif ns is not None:
        if not isinstance(ns.get("bien"), str) or ns.get("bien") not in bien_ben_ngoai:
            loi.append(f"y7_nguong_sai: {ns.get('bien')!r} không phải biến bên ngoài của danh mục ngành (danh sách biến ngưỡng sai của thẻ)")
        if not isinstance(ns.get("so"), (int, float)) or isinstance(ns.get("so"), bool):
            loi.append("y7_nguong_sai: ngưỡng phải là số")
        if ns.get("chieu") not in ("duoi", "tren"):
            loi.append("y7_nguong_sai: chieu phải là duoi hoặc tren")
    muc = "quan_sat" if ha else "luan_diem"
    return {"id": bg.get("id"), "muc": muc, "ly_do_ha": ha, "loi": loi, "canh_bao": cb}


def nguoc_chieu(khuyen_nghi, gia_6t, gia_12t, nguong=NGUONG_NGUOC_CHIEU):
    """True khi khuyến nghị ngược chiều diễn biến giá 6–12 tháng (% thay đổi giá)."""
    vals = [v for v in (gia_6t, gia_12t) if isinstance(v, (int, float))]
    if khuyen_nghi in TICH_CUC:
        return any(v <= nguong for v in vals)
    if khuyen_nghi in TIEU_CUC:
        return any(v >= -nguong for v in vals)
    return False


def kiem_bai(ban_ghi, chi_muc, ngay_du_lieu, bien_ben_ngoai, khuyen_nghi=None, gia_6t=None, gia_12t=None):
    """Kiểm cả bài: từng bản ghi và luật ngược chiều. Trả {ban_ghi: [...], loi_bai: [...], dat: bool, nguoc_chieu: bool}."""
    kq = [kiem_ban_ghi(b, chi_muc, ngay_du_lieu, bien_ben_ngoai) for b in ban_ghi]
    loi_bai = []
    nc = nguoc_chieu(khuyen_nghi, gia_6t, gia_12t)
    if nc:
        du = [r for r, b in zip(kq, ban_ghi) if r["muc"] == "luan_diem"
              and not any(x.startswith(("y4", "y5")) for x in r["ly_do_ha"] + r["loi"])]
        if not du:
            loi_bai.append(f"khuyến nghị {khuyen_nghi} ngược chiều giá (6 tháng {gia_6t}%, 12 tháng {gia_12t}%): cần ít nhất một luận "
                           "điểm đủ ý 4–5 (thị trường đang phản ánh gì, mình khác ở đâu) có dẫn chứng")
    if not any(r["muc"] == "luan_diem" for r in kq):
        loi_bai.append("không có luận điểm nào đủ ý 2, 4, 5: mọi ý chỉ là quan sát")
    dat = not loi_bai and all(not r["loi"] for r in kq)
    return {"ban_ghi": kq, "loi_bai": loi_bai, "dat": dat, "nguoc_chieu": nc}


# ---------------------------------------------------------------------------------------------------- bản nền tảng (03/12/2026)
# Chủ dự án 03/12/2026 duyệt đưa bước lập luận lên nền tảng; bộ kiểm phải chặn thêm: số không khớp nguồn, ngưỡng sai không thể xảy ra.
# `chi_muc` là dict {khoá: mục}: dữ kiện {value, unit} (lib/the_gbq, dữ kiện của gói), tin và lịch {mo_ta, tom_tat, ngay}.
# - Mỗi ý 1, 2, 4, 5 có thể có `so`: [{gia_tri, dan_chung}]; số phải khớp giá trị dữ kiện (sai số theo SAI_SO) hoặc có trong chữ của tin.
# - Ý 7: `hien_tai` (số) và `ky` (kỳ của ngưỡng). Ngưỡng có thể xảy ra khi: kỳ sau ngày dữ liệu; biến là dữ kiện bên ngoài thì `hien_tai`
#   khớp giá trị dữ kiện; chieu duoi thì so < hien_tai, tren thì so > hien_tai. Biến của danh mục chưa có chuỗi số trên nền tảng
#   (khoá dm:<id>) được nhận khi `dan_chung` có tin chứa đúng số hiện tại (cảnh báo, chuyên viên xem).
# - Ý 6: ngày phải có trong chữ của tin được dẫn, hoặc trùng ngày của sự kiện lịch được dẫn (lịch dự kiến chỉ cần trùng tháng).
SAI_SO = 0.006  # tương đối, đủ cho làm tròn 1–2 chữ số khi in


def _so_vn(x):
    """Các cách viết một số trong chữ tiếng Việt: 1.774; 1.774,0; 6,9; 74,1; 74.1; 1774."""
    out = set()
    for d in (0, 1, 2):
        s = f"{abs(x):,.{d}f}"
        out.add(s.replace(",", "_").replace(".", ",").replace("_", "."))
        out.add(s.replace(",", ""))
    return out


def khop_so(x, muc, bo_dau=False):
    """True khi số x khớp mục nguồn: dữ kiện (value) trong sai số, hoặc số xuất hiện trong chữ của tin, lịch. bo_dau: chấp nhận số
    bỏ dấu âm của dữ kiện (chữ bài viết "chi phí tăng 2.189 tỷ" cho dữ kiện -2.189,2); ngưỡng ý 7 không dùng vì chiều so phụ thuộc dấu."""
    if not isinstance(x, (int, float)) or isinstance(x, bool):
        return False
    if isinstance(muc, dict) and isinstance(muc.get("value"), (int, float)):
        v = muc["value"]
        tol = max(abs(v) * SAI_SO, 0.051)
        return abs(x - v) <= tol or (bo_dau and abs(abs(x) - abs(v)) <= tol)
    text = " ".join(str((muc or {}).get(k) or "") for k in ("mo_ta", "tom_tat", "title")) if isinstance(muc, dict) else str(muc or "")
    return any(s in text for s in _so_vn(x))


def _ky_sau(ky, ngay_du_lieu):
    """Kỳ của ngưỡng ở sau ngày dữ liệu: Qn/YYYY (quý chưa kết thúc tính là sau), MM/YYYY, DD/MM/YYYY, YYYY."""
    s = str(ky or "").strip()
    day0 = _ngay(ngay_du_lieu)
    m = re.fullmatch(r"Q([1-4])/(\d{4})", s)
    if m:
        cuoi = dt.date(int(m.group(2)), int(m.group(1)) * 3, 28)
        return day0 is not None and cuoi > day0
    m = re.fullmatch(r"(\d{4})", s)
    if m:
        return day0 is not None and dt.date(int(m.group(1)), 12, 31) > day0
    d = _ngay(s)
    if d is None:
        return False
    if re.fullmatch(r"\d{1,2}/\d{4}", s):
        return (d.year, d.month) > (day0.year, day0.month) if day0 else False
    return day0 is not None and d > day0


def kiem_nen_tang(bg, chi_muc, ngay_du_lieu, bien_ben_ngoai, bat_buoc_moc=False):
    """Lỗi thêm của bản nền tảng cho một bản ghi (số khớp nguồn, ngưỡng có thể xảy ra, ngày chất xúc tác có trong nguồn)."""
    loi, cb = [], []
    for y in ("y1_quan_sat", "y2_nguyen_nhan", "y4_thi_truong_phan_anh", "y5_khac_biet"):
        parts = [bg.get(y) or {}]
        if y == "y2_nguyen_nhan":
            parts = [(bg.get(y) or {}).get(k) or {} for k in ("doanh_nghiep", "thi_truong")]
        for p in parts:
            for s in p.get("so") or [] if isinstance(p, dict) else []:
                if not isinstance(s, dict):
                    loi.append(f"{y}: mỗi phần tử của `so` phải là {{\"gia_tri\": số, \"dan_chung\": \"một khoá\"}}")
                    continue
                keys = _khoa(s.get("dan_chung"))
                if not keys:
                    loi.append(f"{y}: số {s.get('gia_tri')} thiếu `dan_chung` (một khoá dạng chuỗi)")
                    continue
                miss = [k for k in keys if k not in chi_muc]
                if miss:
                    loi.append(f"{y}: số {s.get('gia_tri')} dẫn khoá không có trong chỉ mục: {', '.join(miss)}")
                elif not any(khop_so(s.get("gia_tri"), chi_muc[k], bo_dau=True) for k in keys):
                    v = [chi_muc[k].get("value") for k in keys if isinstance(chi_muc[k], dict) and chi_muc[k].get("value") is not None]
                    loi.append(f"{y}: số {s.get('gia_tri')} không khớp nguồn {', '.join(keys)}" + (f" (giá trị {v[0]})" if v else ""))
    ns = bg.get("y7_nguong_sai") if isinstance(bg.get("y7_nguong_sai"), dict) else {}
    if ns and isinstance(ns.get("bien"), str):
        bien, so, ht = ns.get("bien"), ns.get("so"), ns.get("hien_tai")
        if not _ky_sau(ns.get("ky"), ngay_du_lieu):
            loi.append(f"y7_nguong_sai: kỳ {ns.get('ky')!r} không ở sau ngày dữ liệu: ngưỡng không thể xảy ra")
        if not isinstance(ht, (int, float)) or isinstance(ht, bool):
            loi.append("y7_nguong_sai: thiếu hien_tai (số hiện tại của biến)")
        elif isinstance(so, (int, float)) and not isinstance(so, bool):
            if ns.get("chieu") == "duoi" and not so < ht:
                loi.append(f"y7_nguong_sai: ngưỡng dưới {so} không thấp hơn mức hiện tại {ht}: đã vượt hoặc không thể xảy ra")
            if ns.get("chieu") == "tren" and not so > ht:
                loi.append(f"y7_nguong_sai: ngưỡng trên {so} không cao hơn mức hiện tại {ht}: đã vượt hoặc không thể xảy ra")
            muc = chi_muc.get(bien)
            if isinstance(muc, dict) and (bat_buoc_moc or "moc_nguong" in muc or "bien_goc" in muc):
                if not any(ns.get("chieu") == m["chieu"] and _khop_moc(so, m)
                           for m in muc.get("moc_nguong") or []):
                    loi.append("y7_nguong_sai: số và chiều phải khớp một mốc rủi ro của biến. Thiếu mốc phù hợp thì bỏ ý 7.")
            if isinstance(muc, dict) and isinstance(muc.get("value"), (int, float)):
                if not khop_so(ht, muc):
                    loi.append(f"y7_nguong_sai: hien_tai {ht} không khớp giá trị nguồn {bien} ({muc['value']})")
            elif str(bien or "").startswith("dm:"):
                tin = [chi_muc.get(k) for k in _khoa(ns.get("dan_chung")) if k.startswith("tin:")]
                if not any(khop_so(ht, t) for t in tin if t):
                    loi.append(f"y7_nguong_sai: biến {bien} chưa có chuỗi số; hien_tai {ht} phải có trong chữ của tin được dẫn")
                else:
                    cb.append(f"y7_nguong_sai: {bien} đo theo tin, chưa có chuỗi số: chuyên viên xem")
    for i, s in enumerate(bg.get("y6_chat_xuc_tac") or [] if isinstance(bg.get("y6_chat_xuc_tac"), list) else [], 1):
        if not isinstance(s, dict):
            continue
        d = _ngay(s.get("ngay"))
        ok = False
        for key in _khoa(s.get("dan_chung")):
            muc = chi_muc.get(key)
            if not isinstance(muc, dict) or d is None:
                continue
            if str(key).startswith("lich:"):
                md = _ngay(muc.get("ngay"))
                ok = ok or (md is not None and (md == d or (muc.get("du_kien") and (md.year, md.month) == (d.year, d.month))))
            elif str(key).startswith("tin:"):
                text = " ".join(str(muc.get(k) or "") for k in ("mo_ta", "tom_tat"))
                ok = ok or any(f in text for f in (d.strftime("%d/%m/%Y"), f"{d.day}/{d.month}", d.strftime("%d/%m"), d.strftime("%m/%Y")))
        if _khoa(s.get("dan_chung")) and d is not None and not ok:
            loi.append(f"y6_chat_xuc_tac[{i}]: ngày {s.get('ngay')} không có trong tin hoặc lịch được dẫn")
    return loi, cb


def _khop_moc(so, muc):
    le = len(str(so).partition(".")[2])
    dec = min(muc["decimals"], max(le, muc.get("so_le_it_nhat", muc["decimals"])))
    return abs(so - round(muc["so"], dec)) < 1e-9


def kiem_bai_nen_tang(ban_ghi, chi_muc, ngay_du_lieu, bien_ben_ngoai, khuyen_nghi=None, gia_6t=None, gia_12t=None,
                     bat_buoc_moc=False):
    """kiem_bai cộng các luật của bản nền tảng; `chi_muc` là dict."""
    kq = kiem_bai(ban_ghi, set(chi_muc), ngay_du_lieu, bien_ben_ngoai, khuyen_nghi, gia_6t, gia_12t)
    for r, b in zip(kq["ban_ghi"], ban_ghi):
        them, cb = kiem_nen_tang(b, chi_muc, ngay_du_lieu, bien_ben_ngoai, bat_buoc_moc)
        r["loi"] += them
        r["canh_bao"] += cb
    kq["dat"] = not kq["loi_bai"] and all(not r["loi"] for r in kq["ban_ghi"])
    return kq


NHOM = {
    "chi_phi_von": r"nợ vay|chi phí vốn|lãi vay|lãi suất|nợ xấu|dự phòng|huy động vốn|chi phí tài chính",
    "bien_gop": r"biên (?:lợi nhuận )?gộp|giá vốn|chi phí đầu vào|chi phí sản xuất|giá nguyên liệu",
    "doanh_thu": r"doanh thu|sản lượng|tiêu thụ|đơn hàng|bàn giao|mở bán|xuất khẩu|tín dụng|dịch vụ|phí môi giới|dự án",
    "dinh_gia": r"định giá|bội số|giá trị cơ bản|giá mục tiêu|cổ tức|\bROE\b|\bP/[BE]\b",
}
QUY = re.compile(r"\b(?:quý(?:\s+[1-4](?:/20\d{2}|\s+năm\s+20\d{2})?|\s+này|\s+gần nhất)?|Q[1-4](?:/20\d{2})?|20\d{2}Q[1-4])\b", re.I)
LUY_KE = re.compile(r"\b(?:lu[ỹy] kế|[369]\s+tháng(?: đầu năm)?|từ đầu năm)\b", re.I)
NHAN_QUA = re.compile(r"\b(?:vì|do|nhờ|khiến|dẫn (?:tới|đến)|làm|kéo|nên|phản ánh)\b", re.I)
LNST = re.compile(r"\b(?:LNST|lợi nhuận sau thuế|lãi ròng|lãi sau thuế)\b", re.I)
KHOAN_BAT_THUONG = re.compile(r"\b(?:hồi tố|một lần|không lặp lại|(?:khoản|lãi|thu nhập|doanh thu) [^.!?]{0,45}"
                             r"(?:bất thường|không thường xuyên|thoái vốn))\b", re.I)
QUY_ROMA = re.compile(r"\bquý\s+(IV|III|II|I)(?:\s*(?:/|năm)\s*(20\d{2}))?\b", re.I)
TIN_DEN_NGAY = re.compile(r"\b(?:tính đến|lũy kế đến|tới hết|đến hết|tại ngày)\s+(?:ngày\s+)?"
                         r"(\d{1,2}/\d{1,2})(?:/(20\d{2}))?\b", re.I)
VE_TIN = re.compile(r"[;\n]|(?<=[.!?])\s+|,\s+(?=(?:còn|nhưng|trong khi)\b)", re.I)
DO_TIN = re.compile(r"\b(?:vì|nhờ|do(?!anh))\b", re.I)
TIN_LAM = re.compile(r"\b(?:khiến|dẫn (?:đến|tới)|làm|kéo|nên|giúp)\b", re.I)


def _nhom(chu):
    return {k for k, mau in NHOM.items() if re.search(mau, chu, re.I)}


def _khoa_phan(phan):
    if not isinstance(phan, dict):
        return set()
    return set(_khoa(phan.get("dan_chung"))) | {
        k for r in phan.get("so") or [] if isinstance(r, dict) for k in _khoa(r.get("dan_chung"))}


def _muc_chu(muc):
    return " ".join(str((muc or {}).get(k) or "") for k in ("label", "mo_ta", "tom_tat", "title"))


def _cuoi_quy(ky):
    m = re.fullmatch(r"(20\d{2})Q([1-4])", str(ky or ""))
    if not m:
        m = re.fullmatch(r"(?:Q|quý\s+)([1-4])(?:/|\s+năm\s+)(20\d{2})", str(ky or ""), re.I)
        if not m:
            return None
        quy, nam = map(int, m.groups())
    else:
        nam, quy = map(int, m.groups())
    thang = quy * 3
    return dt.date(nam + (thang == 12), thang % 12 + 1, 1) - dt.timedelta(days=1)


def _tron_ky(cau, keys, chi):
    if not NHAN_QUA.search(cau):
        return False
    ky = [(k, str((chi.get(k) or {}).get("period") or ""), str((chi.get(k) or {}).get("label") or "")) for k in keys]
    quy = QUY.search(cau) or any(_cuoi_quy(p) or (QUY.search(p) and " vs " in p and "-" not in p) for _, p, _ in ky)
    luy_ke = LUY_KE.search(cau) or any(".ytd" in k or LUY_KE.search(n) or re.search(r"Q1-20\d{2}Q[2-4]", p) for k, p, n in ky)
    return bool(quy and luy_ke)


def _cac_quy(chu):
    return (q for m in QUY.finditer(str(chu or "")) if (q := _cuoi_quy(m[0].upper())))


def _quy_trong_chu(chu):
    return next(_cac_quy(chu), None)


def _co_khoan_bat_thuong(chu):
    return any(not re.search(r"\bkhông (?:có|ghi nhận|phát sinh)\b[^.!?]*$", chu[:m.start()], re.I)
               for m in KHOAN_BAT_THUONG.finditer(chu))


def _ky_tin(ev, pub, cau):
    """Ngày kết thúc của nội dung được dẫn, đọc từ sự kiện và mệnh đề chứa số."""
    for k in ("ngay_hoan_tat", "ngay_giao_dich", "ngay_thuc_hien"):
        if day := _ngay(ev.get(k)):
            return day
    chu = " ".join(str(ev.get(k) or "") for k in ("mo_ta", "tom_tat", "title"))
    so = {x[0].replace(" ", "") for x in re.finditer(r"\d+(?:,\d+)?\s*%", cau)}
    ve = VE_TIN.split(chu)
    lien_quan = [s for s in ve if any(x in s.replace(" ", "") for x in so)]
    for s in lien_quan or ve:
        if m := TIN_DEN_NGAY.search(s):
            if day := _ngay(m[1] + "/" + (m[2] or str(pub.year))):
                if not m[2] and day.month > pub.month:
                    day = _ngay(m[1] + "/" + str(pub.year - 1)) or day
                return day
    for s in lien_quan or ve:
        if q := _quy_trong_chu(s):
            return q
        if m := QUY_ROMA.search(s):
            q = ('I', 'II', 'III', 'IV').index(m[1].upper()) + 1
            den = _cuoi_quy(f"{m[2] or pub.year}Q{q}")
            return _cuoi_quy(f"{pub.year - 1}Q{q}") if not m[2] and q > (pub.month - 1) // 3 + 1 else den
    return pub


def _tin_sau_quy(ev, quy, cau):
    ngay = _ngay(ev.get("ngay_cong_bo") or ev.get("ngay_dang_tin") or ev.get("ngay"))
    if quy and ngay and _ky_tin(ev, ngay, cau) > quy:
        return f"Tin công bố {ngay:%d/%m/%Y} nêu diễn biến sau ngày cuối quý {quy:%d/%m/%Y} nên không giải thích thay đổi của quý."
    return None


def _ve_nhan_qua(cau):
    for mau, dao in ((DO_TIN, True), (TIN_LAM, False)):
        for m in mau.finditer(cau):
            a, b = cau[:m.start()], cau[m.end():]
            kq, ly_do = (a, b) if dao else (b, a)
            if (LNST.search(kq) or re.search(r"\b(?:doanh thu|lợi nhuận|biên gộp|NIM|chi phí|dư nợ|sản lượng)\b", kq, re.I)) and not re.search(
                    r"\b(?:cần theo dõi|dự phóng|dự kiến|kỳ vọng|có thể|sẽ)\b", kq, re.I):
                yield kq, ly_do


def loi_tin(text, chi, quy_goi=None):
    """Kiểm câu trong ô khi xác định được sự kiện và quan hệ nhân quả."""
    out = []
    for cau in VE_TIN.split(text):
        for key, ev in chi.items():
            if not key.startswith(("tin:", "lich:")):
                continue
            for kq, ly_do in _ve_nhan_qua(cau):
                quy = _quy_trong_chu(kq) or (quy_goi if QUY.search(kq) else None)
                if su_kien.nhan_ra(ly_do, ev) and (message := _tin_sau_quy(ev, quy, ly_do)):
                    out.append(("tin_sau_khoa_so", message))
            if ev.get("tac_dong_von_chu") == "khong_doi" and su_kien.noi_tang_von_chu(cau) and (
                    su_kien.nhan_ra(cau, ev) or su_kien.CO_PHIEU_TU_VON_CHU.search(cau)):
                out.append(("sai_von_chu", "Cổ tức bằng cổ phiếu hoặc cổ phiếu thưởng giữ nguyên tổng vốn chủ sở hữu."))
    return list(dict.fromkeys(out))


def kiem_lo9(kq, records, chi, answers, cfg, phap_ly=None, dan_so=None, quy_bat_thuong=None, loi_render=None, phu_thuoc=None):
    """Các luật về dữ kiện, thời điểm và quan hệ nguyên nhân của bước lập luận."""
    co = kq.setdefault("co", [])
    if (phap_ly or {}).get("co"):
        co.append({"ma": phap_ly["co"], "cau": phap_ly["cau"], "tin": phap_ly["tin"]})
        if kq["ban_ghi"]:
            kq["ban_ghi"][0]["canh_bao"].append(f"{phap_ly['co']} · {phap_ly['cau']}")

    def bao(r, ma, cau):
        if cfg.get(ma, "co") == "chan":
            if ma == "trung_nguong" and loi_render is not None:
                loi_render.setdefault(r["id"], []).append(cau)
            else:
                r["loi"].append(cau)
        else:
            r["canh_bao"].append(cau)
            co.append({"ma": ma, "o": r["id"], "cau": cau})

    tong = chi.get("bc.dong_gop.tong.dong_gop") or {}
    so_tong = tong.get("gia_tri_goc", tong.get("value"))
    dong = max(((k.split(".")[2], f) for k, f in chi.items() if k.startswith("bc.dong_gop.") and k.endswith(".dong_gop")
                and k.split(".")[2] not in ("tong", "con_lai", "fin_expense_tong") and f.get("value") is not None),
               key=lambda x: abs(x[1].get("gia_tri_goc", x[1]["value"])), default=None)
    ty_le = abs(dong[1].get("gia_tri_goc", dong[1]["value"]) / so_tong) * 100 if dong and so_tong else 0
    quy_moi = _cuoi_quy(tong.get("period"))
    trang_thai_bang = (phu_thuoc or {}).get("dong_gop") or {}
    nhom_the = {f["bien_goc"]: f.get("ap_cho") or [] for f in chi.values() if f.get("bien_goc")}
    seen = {}
    for r, bg in zip(kq["ban_ghi"], records):
        txt = str((answers or {}).get(r["id"]) or "").split("↳ Phản chứng", 1)[0]
        dau = txt.partition(":")[0] if ":" in txt else ""
        qs = bg.get("y1_quan_sat") or {}
        nn = bg.get("y2_nguyen_nhan") or {}
        causes = [nn.get(k) or {} for k in ("doanh_nghiep", "thi_truong")]
        chu_qs = str(qs.get("chu") or "")
        nhom = _nhom(dau) or _nhom(chu_qs) or set().union(*(_nhom(str(p.get("chu") or "")) for p in causes))
        ns = bg.get("y7_nguong_sai") or {}
        k = ns.get("bien")
        so = ns.get("so")
        if isinstance(k, str) and isinstance(so, (int, float)) and not isinstance(so, bool):
            f = chi.get(k) or {}
            goc = f.get("bien_goc") or k
            key = (goc, so)
            if key in seen:
                bao(r, "trung_nguong", f"Trùng biến và ngưỡng với {seen[key]}.")
            seen[key] = r["id"]
            ap_cho = set(f.get("ap_cho") or [])
            if nhom and ap_cho and nhom.isdisjoint(ap_cho):
                bao(r, "le_nhom_rui_ro", "Biến rủi ro lệch nhóm tác động của luận điểm.")
            if f.get("chieu_xau") and f["chieu_xau"] != ns.get("chieu"):
                bao(r, "sai_chieu_rui_ro", "Chiều ngưỡng ngược với chiều rủi ro của biến.")
        for ev in bg.get("y6_chat_xuc_tac") or []:
            keys = _khoa_phan(ev)
            mucs = [chi.get(x) or {} for x in keys]
            nhom_ev = _nhom(" ".join([str(ev.get("su_kien") or "")] + [_muc_chu(m) for m in mucs]))
            nhom_ev.update(g for m in mucs for g in nhom_the.get(m.get("bien"), []))
            if nhom and nhom.isdisjoint(nhom_ev):
                bao(r, "xuc_tac_le_nhom", "Chất xúc tác thiếu căn cứ cùng nhóm với luận điểm.")
                break
        cau_chu = [(p.get("chu") or "", _khoa_phan(p)) for p in causes]
        cau_chu += [(s, dan_so(s) if dan_so else ()) for s in re.split(r"(?<=[.!?])\s+", txt)]
        if any(_tron_ky(s, keys, chi) for s, keys in cau_chu):
            bao(r, "tron_ky", "Một câu nhân quả ghép số quý với số lũy kế.")
        lnst_quy = any(k.endswith(("npat_parent.q", "npat_parent.yoy", "dong_gop.tong.dong_gop")) for k in _khoa_phan(qs))
        chu_quy = chu_qs + " " + txt
        quy_dc = max((q for x in _khoa_phan(qs) if (q := _quy_trong_chu((chi.get(x) or {}).get("period")))), default=None)
        quy_dau = _quy_trong_chu(chu_qs + " " + dau)
        quy_chu = quy_dau or _quy_trong_chu(re.split(r"(?<=[.!?])\s+", txt, maxsplit=1)[0])
        quy_lnst = list(_cac_quy(chu_quy)) or [quy_dc or quy_moi]
        quy = quy_dau or quy_dc or quy_chu or quy_moi
        thay_doi = re.search(r"\b(?:tăng|giảm|phục hồi|thay đổi|cải thiện|sụt|đảo chiều|so cùng kỳ|so với cùng kỳ)\b", dau or chu_qs or txt, re.I)
        lnst_hien_tai = lnst_quy or (LNST.search(dau or chu_qs or txt) and not LUY_KE.search(dau or chu_qs or txt))
        if lnst_hien_tai and thay_doi and (not dong or not quy_moi or trang_thai_bang.get("trang_thai") in {"thieu", "chua_kiem"}):
            r.setdefault("bo_qua", []).append({
                "luat": "thieu_dong_gop", "ly_do": trang_thai_bang.get("ly_do") or "Thiếu bảng đóng góp hai quý để xếp hạng các dòng."})
        elif dong and quy_moi and quy == quy_moi and lnst_hien_tai and thay_doi and ty_le >= cfg.get("dong_gop_pct", 30):
            ident, f = dong
            ten = f["label"].removeprefix("Thẻ bối cảnh: ").split(" · ", 1)[0]
            mau = (cfg.get("dong_gop_dong_nghia") or {}).get(ident) or re.escape(ten)
            chu = txt or " ".join([chu_qs] + [p.get("chu") or "" for p in causes])
            if not any(not re.search(r"\b(?:không (?:phải )?(?:do|nhờ)|chưa thấy tác động của)\s*$", chu[:m.start()], re.I)
                       for m in re.finditer(rf"\b(?:{mau})\b", chu, re.I)):
                bao(r, "thieu_dong_gop", "Luận điểm thay đổi LNST quý thiếu dòng đóng góp lớn nhất là " + ten.lower() + ".")
        if any(q and f"{q.year}Q{q.month // 3}" in (quy_bat_thuong or ()) for q in quy_lnst) and (
                lnst_quy or (LNST.search(chu_quy) and (QUY.search(chu_quy) or not LUY_KE.search(chu_quy)))):
            chu = " ".join([chu_quy, str((bg.get("y3_ben_vung") or {}).get("chu") or "")]
                           + [p.get("chu") or "" for p in causes])
            if not _co_khoan_bat_thuong(chu) or (txt and not _co_khoan_bat_thuong(txt)):
                bao(r, "thieu_khoan_bat_thuong", "Luận điểm LNST quý cần nêu khoản bất thường vì LNTT vượt ngưỡng.")
        tac_dong = str((answers or {}).get(f"{r['id']}.tac_dong") or "")
        for p in causes:
            for key in sorted(_khoa_phan(p)):
                ev = chi.get(key) or {}
                if not key.startswith(("tin:", "lich:")):
                    continue
                chu = str(p.get("chu") or "")
                if su_kien.noi_tang_von_chu(chu) and ev.get("tac_dong_von_chu") == "khong_doi":
                    bao(r, "sai_von_chu", "Cổ tức bằng cổ phiếu hoặc cổ phiếu thưởng giữ nguyên tổng vốn chủ sở hữu.")
                if quy and (quy_dc or quy_chu or lnst_quy or re.search(r"\bquý\b", chu_qs + " " + dau, re.I)):
                    if message := _tin_sau_quy(ev, quy, chu):
                        bao(r, "tin_sau_khoa_so", message)
        for slot, answer in ((r["id"], txt), (f"{r['id']}.tac_dong", tac_dong)):
            for ma, message in loi_tin(answer, chi, quy):
                if loi_render is not None and cfg.get(ma) == "chan":
                    errors = loi_render.setdefault(slot, [])
                    if message not in errors:
                        errors.append(message)
                else:
                    bao(r, ma, message)
    kq["dat"] = not kq["loi_bai"] and all(not r["loi"] for r in kq["ban_ghi"])
