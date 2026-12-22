"""G356 (chủ dự án duyệt 21/12/2026): "Update thuật toán để giảm bớt nhảy phương pháp" — bốn điểm, hàm THUẦN (không đọc tệp, không gọi
mạng), dùng chung cho F2 (forecast_flow) và test mốc (review-v2/moc-thuat-toan.json, bản thử bt5q/G351 `C0+W1+Y0.75+U1.5+C2` + giu 4 tuần).

1. Mã hay đổi qua lại: tín hiệu P/E↔P/B gốc đổi ≥ 2 lần trong 8 quý gần nhất VÀ độ lệch chuẩn log(P/E) ≥ độ lệch chuẩn log(P/B) (cuối
   tháng, 60 tháng, cần ≥ 24 tháng, 0 < P/E < 200) thì khoá P/B; chỉ xét lại ở kỳ đầu mỗi năm (ra khi 8 quý không đổi hoặc hết điều kiện
   dao động).
2. ROE bốn quý ≤ 75% hoặc ≥ 150% ROE bình quân 20 quý của chính mã thì P/B; hết điều kiện thì về luật cũ ngay.
3. Bội số P/E tăng dần theo tăng trưởng EPS tới g: g ≤ 10% mức thấp, g ≥ 30% mức cao, ở giữa nội suy tuyến tính.
4. Thiếu dự phóng thật sự thì giữ giá trị và phương pháp của lần đủ dự phóng gần nhất, tối đa 28 ngày, khi giá trị giữ lại trong 0,2–3 lần
   thị giá.
Tín hiệu: 1 = P/E, 2 = P/B (như bảng của dashboard). Mã lý do: 1 khoá vì hay đổi, 2 lợi nhuận thấp, 3 lợi nhuận cao, 4 bội số P/E tăng dần,
5 giữ giá trị cũ."""
import math
from datetime import date
from statistics import mean, pstdev

MAC_DINH = {"bat": True,
            "doi_nhieu": {"bat": True, "so_quy": 8, "so_lan": 2, "ti_dao": 1.0, "so_thang": 60, "thang_toi_thieu": 24, "pe_tran": 200},
            "loi_nhuan_lech": {"bat": True, "duoi": 0.75, "tren": 1.5, "so_quy": 20, "diem_toi_thieu": 8},
            "thuong_pe": {"bat": True, "tu": 0.10, "den": 0.30},
            "giu_gia_tri": {"bat": True, "so_ngay": 28, "khoang": [0.2, 3.0]}}
DIEM = ("doi_nhieu", "loi_nhuan_lech", "thuong_pe", "giu_gia_tri")
# Câu lý do cho người đọc: không có công thức, ngưỡng hay hệ số (luật black box G215).
CAU = {1: "Giá cổ phiếu dao động theo lợi nhuận mạnh hơn theo giá trị sổ sách và phương pháp phù hợp đã đổi qua lại nhiều lần gần đây, "
          "nên ACBS dùng P/B để kết quả định giá ổn định hơn.",
       2: "Lợi nhuận của doanh nghiệp đang thấp hơn nhiều so với mức bình quân 5 năm nên ACBS dùng P/B.",
       3: "Lợi nhuận của doanh nghiệp đang cao hơn nhiều so với mức bình quân 5 năm nên ACBS dùng P/B.",
       4: "Bội số P/E được nâng dần theo mức tăng trưởng lợi nhuận dự phóng.",
       5: "Chưa đủ số liệu để dự phóng ở lần này nên ACBS giữ kết quả định giá và phương pháp của lần định giá gần nhất."}


def cau_hinh(cfg):
    """Gộp khoá `update_thuat_toan` của f2-config.json với mặc định; None (hoặc bat false) là tắt hẳn."""
    if not cfg or not cfg.get("bat"):
        return None
    return {**MAC_DINH, **{k: v for k, v in cfg.items() if k not in DIEM},
            **{k: {**MAC_DINH[k], **(cfg.get(k) or {})} for k in DIEM}}


def bat(cfg, diem):
    return bool(cfg and cfg.get("bat") and (cfg.get(diem) or {}).get("bat"))


def ma_quy(ky):
    """'2026Q3' → 2026×4 + 3 (cách mã hoá quý của bản thử thu.py); None khi sai dạng."""
    s = str(ky or "")
    return int(s[:4]) * 4 + int(s[-1]) if len(s) == 6 and s[:4].isdigit() and s[4] == "Q" and s[-1] in "1234" else None


def thang_cuoi_quy(q):
    """Tháng cuối của quý mã hoá q, dạng 'YYYY-MM'."""
    return f"{(q - 1) // 4:04d}-{((q - 1) % 4 + 1) * 3:02d}"


def doi_hien_tai(ls, q, tin_hieu):
    """Danh sách quý tín hiệu đổi: lịch sử `ls` ({doi, tin_hieu_cuoi, quy_cuoi}) cộng tín hiệu lần này khi quý q mới hơn quý cuối của
    lịch sử và tín hiệu khác tín hiệu cuối."""
    doi = list(ls.get("doi") or [])
    if q is not None and tin_hieu in (1, 2) and q > (ls.get("quy_cuoi") or 0) and ls.get("tin_hieu_cuoi") in (1, 2) \
            and tin_hieu != ls["tin_hieu_cuoi"]:
        doi.append(q)
    return doi


def so_lan_doi(doi, q, so_quy=8):
    return sum(t > q - so_quy for t in doi)


def cuoi_thang(dong, den_thang, so_thang=60):
    """[(pe, pb)] giá trị phiên cuối mỗi tháng ≤ `den_thang` ('YYYY-MM'), `so_thang` tháng gần nhất. `dong`: [(ngày ISO, pe, pb)]."""
    o = {}
    for d, pe, pb in sorted(dong):
        if d[:7] <= den_thang:
            o[d[:7]] = (pe, pb)
    return [o[k] for k in sorted(o)][-so_thang:]


def ti_le_dao_dong(thang, cfg=None):
    """Độ lệch chuẩn log(P/E) ÷ độ lệch chuẩn log(P/B) trên các tháng; None khi một bên dưới số tháng tối thiểu."""
    c = (cfg or MAC_DINH)["doi_nhieu"]
    pe = [math.log(a) for a, _ in thang if a and 0 < a < c["pe_tran"]]
    pb = [math.log(b) for _, b in thang if b and b > 0]
    if len(pe) < c["thang_toi_thieu"] or len(pb) < c["thang_toi_thieu"]:
        return None
    sb = pstdev(pb)
    return pstdev(pe) / sb if sb > 0 else None


def roe_so_binh_quan(quy, q, cfg=None):
    """(ROE bốn quý, ROE bình quân 20 quý) đến quý q. `quy`: {q: (LNST công ty mẹ, vốn chủ công ty mẹ)}. ROE quý t = LNST bốn quý đến t ÷
    bình quân vốn chủ công ty mẹ quý t−4 và t; cần ít nhất 8 điểm; (None, None) khi thiếu."""
    c = (cfg or MAC_DINH)["loi_nhuan_lech"]

    def ttm(t):
        v = [quy.get(k) for k in range(t - 3, t + 1)]
        return sum(x[0] for x in v) if all(x and x[0] is not None for x in v) else None
    ro = []
    for t in range(q - c["so_quy"] + 1, q + 1):
        a, e = ttm(t), [quy.get(k) for k in (t - 4, t)]
        if a is not None and all(x and x[1] for x in e):
            ro.append(a / ((e[0][1] + e[1][1]) / 2))
    if len(ro) < c["diem_toi_thieu"]:
        return None, None
    return ro[-1], mean(ro)


def xet_khoa(khoa, nam_khoa, nam, n8, ti_dao, co_pb, cfg=None):
    """(khoá, năm xét) của điểm 1 ở kỳ thuộc năm `nam`: đang khoá mà sang năm mới thì xét lại (ra khi 8 quý không đổi hoặc dao động P/E
    không còn ≥ P/B); chưa khoá thì vào khi đổi ≥ 2 lần trong 8 quý, dao động đủ và có P/B."""
    c = (cfg or MAC_DINH)["doi_nhieu"]
    du = ti_dao is not None and ti_dao >= c["ti_dao"]
    if khoa and nam_khoa != nam:
        khoa, nam_khoa = (False if n8 == 0 or not du else True), nam
    if not khoa and n8 >= c["so_lan"] and du and co_pb:
        khoa, nam_khoa = True, nam
    return khoa, nam_khoa


def boi_so_pe(lo, hi, g, cfg=None):
    """Bội số P/E theo tăng trưởng EPS tới g: điểm 3 bật thì tăng dần từ `lo` (g ≤ 10%) tới `hi` (g ≥ 30%), làm tròn 4 số; tắt thì luật cũ
    (g ≥ 20% dùng `hi`)."""
    if lo is None or hi is None:
        return hi if (g or 0) >= 0.2 else lo
    if not bat(cfg, "thuong_pe"):
        return hi if (g or 0) >= 0.2 else lo
    c = cfg["thuong_pe"]
    w = 0.0 if g is None else min(1.0, max(0.0, (g - c["tu"]) / (c["den"] - c["tu"])))
    return hi if w >= 1 else lo if w <= 0 else round(lo + (hi - lo) * w, 4)


def he_so_pe(g, cfg):
    """Hệ số nâng 0 → 1 của điểm 3 (None khi tắt)."""
    if not bat(cfg, "thuong_pe"):
        return None
    c = cfg["thuong_pe"]
    return 0.0 if g is None else min(1.0, max(0.0, (g - c["tu"]) / (c["den"] - c["tu"])))


def lech_loi_nhuan(roe, roe_tb, cfg):
    """2 (thấp), 3 (cao) hoặc None của điểm 2."""
    if not bat(cfg, "loi_nhuan_lech") or roe is None or not roe_tb or roe_tb <= 0:
        return None
    c, r = cfg["loi_nhuan_lech"], roe / roe_tb
    return 2 if r <= c["duoi"] else 3 if r >= c["tren"] else None


def chon(tin_hieu, *, khoa, roe, roe_tb, co_pb, cfg):
    """{pp, ly_do}: phương pháp sau điểm 1 và 2 (chưa xét khoảng giá trị). Chỉ đổi P/E → P/B, cần có P/B."""
    ly, pp = [], tin_hieu
    if co_pb and bat(cfg, "doi_nhieu") and khoa:
        ly.append(1)
    lr = lech_loi_nhuan(roe, roe_tb, cfg) if co_pb else None
    if lr:
        ly.append(lr)
    if ly and tin_hieu in (1, 2):
        pp = 2
    return {"pp": pp, "ly_do": ly}


def mot_moc(m, cfg, khoa):
    """Áp bốn điểm (trừ điểm 4) lên một mốc của moc-thuat-toan.json, như bản thử: {pp, fa, ly_do}. Đổi mà giá trị ngoài 0,2–3 lần giá hay
    P/E khi lỗ thì giữ kết quả cũ."""
    t = m["truoc"]
    tin, gia = t["pp"], m["gia"]
    co_pb = bool(m.get("pb_boi_so") and m.get("pb_co_so"))
    r = chon(tin, khoa=khoa, roe=m.get("roe"), roe_tb=m.get("roe_tb"), co_pb=co_pb, cfg=cfg)
    pp, ly = r["pp"], list(r["ly_do"])
    if pp == 2:
        base, mult = m["pb_co_so"], m["pb_boi_so"]
    else:
        base, mult = m.get("pe_co_so"), boi_so_pe(m.get("pe_thap"), m.get("pe_cao"), m.get("tang_truong"), cfg)
        if mult is not None and t.get("boi_so") is not None and abs(mult - t["boi_so"]) > 1e-9:
            ly.append(4)
    doi = pp != tin or (pp == 1 and 4 in ly)
    if not doi:
        return {"pp": tin, "fa": t["fa"], "ly_do": ly}
    k = cfg["giu_gia_tri"]["khoang"] if cfg else [0.2, 3.0]
    if not (base and base > 0 and mult and k[0] <= base * mult / gia <= k[1]):
        return {"pp": tin, "fa": t["fa"], "ly_do": [], "chan": True}
    return {"pp": pp, "fa": base * mult, "ly_do": ly}


def giu_gia_tri(cu, ngay, gia, thieu_so_lieu, cfg):
    """Điểm 4: True khi được giữ giá trị `cu` ({ngay, gia_tri, ...} của lần đủ dự phóng gần nhất) cho lượt ngày `ngay` giá `gia`: chỉ khi
    thật sự thiếu số liệu để dự phóng (`thieu_so_lieu`), lần cũ cách ≤ 28 ngày và giá trị cũ trong 0,2–3 lần thị giá."""
    if not bat(cfg, "giu_gia_tri") or not thieu_so_lieu or not cu or not gia or gia <= 0:
        return False
    c = cfg["giu_gia_tri"]
    try:
        n = (date.fromisoformat(ngay) - date.fromisoformat(cu["ngay"])).days
        v = float(cu["gia_tri"])
    except (KeyError, TypeError, ValueError):
        return False
    return 0 < n <= c["so_ngay"] and c["khoang"][0] <= v / gia <= c["khoang"][1]
