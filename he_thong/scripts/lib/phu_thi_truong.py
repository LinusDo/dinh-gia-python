"""Luật phủ thị trường có bậc tin cậy (lô 43, 03/12/2026, PROVISIONAL; khoá flow.json z2.phu_thi_truong). Bản L43-sửa của
ket-qua-chay/lo43-phu-thi-truong/LUAT-CHON.md (mục 1, 6) và KIEM-BAC-BO.md (mục 5, 8): bậc B thiếu mép dưới kháng cự 1 thì sang bậc C,
không lấp bằng giá ngày dữ liệu.

Mỗi lượt (mã, ngày dữ liệu D) một bậc:
- Bậc A: mã của rổ 100 mã (nhan_diem.ro()) và mã ngoài rổ thuộc chứng khoán, bảo hiểm (khong_du_phong.nhom) giữ nguyên giá ghép và
  nhãn theo điểm hiện nay. Độ tin cậy: rổ "cao", ngoài rổ "trung bình". Rổ thiếu giá 12 tháng giữ như hiện nay (không nhãn, không giá
  tham khảo); ngoài rổ thiếu giá thì bậc C.
- Bậc B (độ tin cậy trung bình): mã ngoài rổ còn lại, không phải bất động sản, lãi 4 quý (LNST cổ đông mẹ 4 quý công bố tới D > 0 và P/E
  của FIIN hôm nay > 0), có giá trị cơ bản (FA3) và có mép dưới vùng kháng cự 1 (KC1) của ZT-24:
      giá mục tiêu = 0,5 × FA3 + 0,5 × KC1 (KC1 quy về thang giá của giá mục tiêu, như ZT-27 quy mục tiêu kỹ thuật)
      điểm         = tổng lợi suất kỳ vọng + 0,25 × (0,5 − vị trí P/E hôm nay trong lịch sử 5 năm của chính mã)
  chặn ngược phía: điểm từ +10% mà giá mục tiêu không cao hơn giá thì 9,99%; từ −10% mà không thấp hơn giá thì −9,99%.
- Bậc C "Chưa xếp hạng": không nhãn, không giá mục tiêu; giá tham khảo 12 tháng = 0,5 × (FA3, thiếu thì P/B trung vị 5 năm × BVPS theo
  P/B của FIIN) + 0,5 × (KC1, thiếu thì giá ngày dữ liệu), chưa kiểm chứng; một lý do: bất động sản ngoài rổ, lỗ 4 quý, chưa có giá trị
  cơ bản, chưa có mục tiêu kỹ thuật.
- Nhánh tuỳ chọn `nhanh_l1_lo` (mặc định tắt): mã lỗ 4 quý có FA3 và KC1 vào bậc B, độ tin cậy "thấp".

Chỗ nối: qm.price_12m (ap: giá bậc B, bỏ giá bậc C, giữ kết quả ZT-27 gốc ở `zt27`), nhan_diem.ket_qua (tham số bac), label.title_branch
("Chưa xếp hạng" đi nhánh Cập nhật nhanh), z2doc, f2_data, f2, f2_bang5 (truyền bac). Hàm thuần ở đầu tệp; cùng đầu vào cho cùng kết quả.
Đối chiếu: trien-khai/lo43_luat_chon.lam_luat và lo43_kiem_bac_bo.luat_l43(bo_c_kc1_thieu=True) trên cùng đầu vào.

Lô 43d (03/12/2026, PROVISIONAL; ket-qua-chay/lo43d-manh-hon/LUAT-L43D.md, sửa theo KIEM-BAC-BO-L43D.md mục 10: L43d-sửa = L43d với nhánh
lỗ tắt). Ba khoá của z2.phu_thi_truong:
- `diem_bac_b.cach` = "hang_4": điểm bậc B (mọi nhánh B, U, LO) = he_so × (h_tb − 0,5), h_tb = trung bình hạng của E/P (EPS 4 quý ÷ giá), tỷ suất
  cổ tức tiền 12 tháng, giá trị ÷ giá − 1 (FA3, nhánh U: V) và độ rẻ P/E so với 5 năm của chính mã (kc_ls); hạng tra bảng hằng số 101
  điểm references/<tep_phan_vi> (HỌC 2023–2024), nội suy; chặn ngược phía như cũ. Tổng lợi suất kỳ vọng vẫn tính để hiện, không vào điểm.
  "tong_loi_suat": điểm L43-sửa.
- `nhanh_thieu_fa3` (nhánh U, độ tin cậy thấp): mã ngoài rổ không lỗ, thiếu FA3 hoặc thiếu EPS 4 quý / P/E, có V = kdp_tham_khao (P/B
  trung vị 5 năm × giá ÷ P/B FIIN): giá mục tiêu = ½ V + ½ giá ngày dữ liệu. Phần lớn mã U có định giá bị từ chối (không có FA3) nên
  không qua qm.price_12m: bậc, giá, điểm tính ở cua_job như bậc C, F2 đọc giá từ đó (f2_data, f2_bang5.target_parts).
  Như nền tảng: EPS 4 quý thiếu báo cáo quý thì lấy EPS FIIN (market_snapshot.json eps_ttm; hôm nay 87/125 mã U), EPS FIIN ≤ 0 thì vào
  "lỗ"; độ rẻ P/E dùng P/E FIIN (pe_bo_sung). Backtest dùng P/E điểm thời gian; IC KIỂM vẫn trong +0,143 đến +0,151 (kiểm bác bỏ mục 7).
- `nhanh_l1_lo`: TẮT theo kiểm bác bỏ (IC riêng không bền theo mã, âm ở 400 mã KIỂM). Bật thì mã lỗ có FA3 và KC1 vào bậc B độ tin thấp,
  chấm cùng điểm hạng; không thì bậc C lý do "lo".
Theo dõi riêng mặt bằng nhãn: bảng mốc cố định nên nhãn trôi theo mặt bằng định giá chung (27/11/2026 bậc B báo tăng 39,8%, backtest
7–17% mỗi ngày).
"""
import bisect
import copy
import csv
import datetime as dt
import json
import os

from lib import config, job, label, su_kien
from lib.roles import FLOW, resolve

CFG = FLOW["z2"].get("phu_thi_truong") or {}
# getattr: lô đẩy có tệp này trước lib/label.py mới (bảng kê lô 43) vẫn import được.
NHAN = getattr(label, "CHUA_XEP_HANG", "Chưa xếp hạng")
LY_DO = {  # mã lý do bậc C: (lý do ngắn cho bảng, câu F2)
    "bds": ("bất động sản cần định giá theo dự án",
            "Doanh nghiệp bất động sản cần định giá theo từng dự án. Báo cáo này chưa có phần đó."),
    "lo": ("lỗ 4 quý gần nhất", "Công ty lỗ trong 4 quý gần nhất. Bội số lợi nhuận chưa dùng được để xếp hạng."),
    "thieu_lai": ("thiếu số lợi nhuận 4 quý hoặc P/E hiện tại",
                  "Chưa đủ số lợi nhuận 4 quý gần nhất hoặc P/E hiện tại để xếp hạng."),
    "thieu_fa3": ("chưa có giá trị cơ bản từ mô hình", "Chưa có giá trị cơ bản từ mô hình dự phóng."),
    "thieu_kc1": ("chưa có mục tiêu kỹ thuật", "Chưa có mục tiêu kỹ thuật nên chưa ghép được giá 12 tháng chuẩn."),
    "thieu_ta": ("chưa có mục tiêu kỹ thuật", "Chưa có mục tiêu kỹ thuật nên chưa ghép được giá 12 tháng chuẩn."),
    # lô 4: câu F2 của lý do này là câu bỏ FA3 có số của lượt (cau_bo_fa3), không dùng câu cố định
    "bo_fa3": ("chưa đủ lịch sử định giá của chính mã", "Chưa đủ lịch sử định giá của chính mã nên không dùng giá trị cơ bản."),
}
CAU_KDP = "Giá tham khảo dùng P/B mức giữa 5 năm qua."
NOTE_B_CU = ("Giá 12 tháng của mã ngoài rổ 100 mã theo dõi chính: {fa} giá trị cơ bản và {ta} biên dưới vùng kháng cự gần nhất của phân tích "
             "kỹ thuật (luật phủ thị trường, PROVISIONAL).")
# Lô 43d (LUAT-L43D.md mục 5.4): ghi chú máy khi điểm theo mức rẻ tổng hợp (diem_bac_b.cach = hang_4) và của nhánh U.
NOTE_B = ("Giá 12 tháng của mã ngoài rổ 100 mã theo dõi chính: {fa} giá trị cơ bản và {ta} biên dưới vùng kháng cự gần nhất. Nhãn theo mức "
          "rẻ tổng hợp (luật phủ thị trường, PROVISIONAL).")
NOTE_U = ("Giá 12 tháng: 50% giá trị theo P/B mức giữa 5 năm qua và 50% giá hiện tại. Độ tin cậy thấp (luật phủ thị trường, "
          "PROVISIONAL).")
NOTE_C = "Chưa xếp hạng: không có giá mục tiêu 12 tháng, chỉ có giá tham khảo chưa kiểm chứng (luật phủ thị trường, PROVISIONAL)."
W_U = 0.5  # nhánh U: giá mục tiêu = ½ V + ½ giá ngày dữ liệu (LUAT-L43D.md mục 1.2, hằng số của luật)
TEN_KDP = "giá trị theo P/B mức giữa 5 năm qua"
# Lô 4 (09/12/2026, PROVISIONAL; [đã ẩn] duyệt "sửa gì sửa hết lỗi"): forecast_flow.l1_choose KHÔNG dùng FA3 khi đủ cả ba điều kiện:
# (a) chưa đủ lịch sử cho cách định giá chính của ngành (P/B dưới phien_toi_thieu phiên trong cửa sổ, hoặc P/E, P/B không có mốc 5 năm),
# (b) cách còn dùng được nằm ngoài thực đơn ngành (ngoai_thuc_don_tam), (c) FA3 ngoài khoang_gia_tri lần giá (trước đây cờ
# GIA_TRI_BAT_THUONG, giữ giá trị gần giá nhất). Cờ FA3_BO_CHUA_DU_LICH_SU, value.bo_fa3. Giá 12 tháng = mục tiêu kỹ thuật (TA của ZT-27),
# in là giá tham khảo, không gọi là giá mục tiêu: mã rổ 100 mã bậc B nhánh U độ tin cậy thấp (nhãn theo điểm của rổ tính trên giá tham
# khảo), mã ngoài rổ bậc C "Chưa xếp hạng" với giá tham khảo = TA (mã ngoài rổ không có FA3 vốn về bậc C). Ca thật: VPL 27/11/2026 (237/250
# phiên P/B, P/B theo ROE ngoài thực đơn bất động sản cho 0,06 lần giá). Các trường hợp khác giữ nguyên số.
CO_BO_FA3 = "FA3_BO_CHUA_DU_LICH_SU"
NOTE_BO_FA3 = ("Không dùng giá trị cơ bản (chưa đủ lịch sử định giá của chính mã, phương pháp còn lại cho giá trị quá xa giá): giá tham khảo "
               "12 tháng = mục tiêu kỹ thuật, độ tin cậy thấp, không phải giá mục tiêu (PROVISIONAL, lô 4).")
TRANG_THAI_BO = "PROVISIONAL · lô 4 (09/12/2026)"


def bat():
    return bool(CFG.get("bat"))


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x and x not in (float("inf"), float("-inf")) else None


def _w():
    return float(CFG.get("ty_trong_fa", 0.5))


def w_re():
    return float(CFG.get("w_re_lich_su", 0.25))


def nhanh_lo():
    """Cấu hình nhánh tuỳ chọn "mã lỗ vào bậc B" ({bat, do_tin})."""
    return CFG.get("nhanh_l1_lo") or {}


def nhanh_u():
    """Cấu hình nhánh U "thiếu FA3 hoặc thiếu lãi, có V" ({bat, do_tin}; lô 43d)."""
    return CFG.get("nhanh_thieu_fa3") or {}


def cach_diem():
    """Cách tính điểm bậc B (diem_bac_b.cach): "hang_4" (lô 43d) hay "tong_loi_suat" (L43-sửa, cũng là mặc định khi thiếu khoá)."""
    return (CFG.get("diem_bac_b") or {}).get("cach") or "tong_loi_suat"


def he_so_hang():
    return float((CFG.get("diem_bac_b") or {}).get("he_so", 0.5))


_BANG = {}


def bang_phan_vi():
    """Bảng hằng số 4 × 101 điểm (ey, ct, tn, re) của references/<diem_bac_b.tep_phan_vi>, đọc một lần mỗi tiến trình. Tệp thiếu hay
    hỏng thì báo lỗi rõ (không lặng lẽ quay về L43-sửa)."""
    ten = (CFG.get("diem_bac_b") or {}).get("tep_phan_vi") or "phu-thi-truong-bang-phan-vi.json"
    path = os.path.join(config.REFERENCES, ten)
    if path not in _BANG:
        try:
            with open(path, encoding="utf-8") as f:
                bang = json.load(f)["bang_101"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise RuntimeError(f"phu_thi_truong: không đọc được bảng mốc điểm bậc B {path} ({type(error).__name__}: {error})") from error
        if any(len(bang.get(k) or []) != 101 or list(bang[k]) != sorted(bang[k]) for k in ("ey", "ct", "tn", "re")):
            raise RuntimeError(f"phu_thi_truong: bảng mốc {path} phải có 4 cột ey, ct, tn, re, mỗi cột 101 điểm tăng dần")
        _BANG[path] = {k: [float(x) for x in bang[k]] for k in ("ey", "ct", "tn", "re")}
    return _BANG[path]


# ------------------------------------------------------------------------------------------------------------ hàm thuần
def trong_ro(ticker):
    """Mã thuộc rổ 100 mã (nhan_diem.ro(), references/ro-acbs100.json)."""
    from lib import nhan_diem
    return str(ticker or "").strip().upper() in set(nhan_diem.ro())


def _pe_rows(path, day):
    """{ngày: P/E} của tệp bội số (cột date, pe), ngày không sau D; P/E trống là None."""
    out = {}
    if path and os.path.exists(path):
        with open(path, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                d = (r.get("date") or "").strip()
                if d and d <= day:
                    out[d] = _num(r.get("pe"))
    return out


def vi_tri_pe(path, day, bo_sung=None):
    """Vị trí P/E hôm nay trong lịch sử P/E của chính mã, từ valuation_history.csv của bundle (cột date, pe): {pe_hom_nay, ngay_hom_nay,
    vi_tri, so_phien, so_phien_bo_sung, dau, cuoi, tep}. Cửa sổ khong_du_phong.cua_so(day, lich_su_nam), chỉ phiên P/E dương; vi_tri = (số
    phiên nhỏ hơn + ½ số phiên bằng) ÷ số phiên, 0 rẻ nhất, 1 đắt nhất. P/E hôm nay là P/E của phiên cuối không sau D, trong
    pe_hom_nay_toi_da_ngay ngày (phiên đó không có P/E thì None). Dưới lich_su_phien_toi_thieu phiên, P/E hôm nay không dương hoặc thiếu:
    vi_tri None.
    `bo_sung` (pe_bo_sung, valuation_daily.csv: P/E của FIIN RATIO_TTM_DAILY): phiên mà valuation_history.csv không có (hoặc không có P/E)
    thì lấy ở tệp này. Hai
    tệp là cùng một chuỗi P/E của FIIN (lô 43, 03/12/2026: trùng 17.734/17.734 phiên chung của 1.077 bundle 27/11/2026); ANL_V_METRIC_DAILY
    ngừng ở 15/04/2026 với khoảng 150 mã nhỏ, nên thiếu tệp bổ sung thì các mã đó không có P/E hôm nay."""
    from lib import khong_du_phong as kdp
    out = {"pe_hom_nay": None, "ngay_hom_nay": None, "vi_tri": None, "so_phien": 0, "so_phien_bo_sung": 0, "dau": None, "cuoi": None,
           "tep": os.path.basename(path or "")}
    hist = _pe_rows(path, day)
    them = {d: v for d, v in _pe_rows(bo_sung, day).items() if hist.get(d) is None and v is not None} if bo_sung else {}
    if not hist and not them:
        out["ly_do"] = "không có tệp lịch sử P/E"
        return out
    d0 = kdp.cua_so(day, int(CFG.get("lich_su_nam", 5)))
    rows = sorted({**hist, **them}.items())
    out["so_phien_bo_sung"] = sum(1 for d, v in them.items() if d0 <= d and v is not None and v > 0)
    if rows:
        d_last, pe_last = max(rows, key=lambda x: x[0])
        if (dt.date.fromisoformat(day) - dt.date.fromisoformat(d_last)).days <= int(CFG.get("pe_hom_nay_toi_da_ngay", 31)):
            out.update(pe_hom_nay=pe_last, ngay_hom_nay=d_last)
    xs = sorted(v for d, v in rows if d0 <= d and v is not None and v > 0)
    out.update(so_phien=len(xs), dau=min((d for d, v in rows if d0 <= d and v is not None and v > 0), default=None),
               cuoi=max((d for d, v in rows if d0 <= d and v is not None and v > 0), default=None))
    hn = out["pe_hom_nay"]
    if hn is None or hn <= 0 or len(xs) < int(CFG.get("lich_su_phien_toi_thieu", 60)):
        return out
    nho = sum(1 for v in xs if v < hn)
    bang = sum(1 for v in xs if v == hn)
    out["vi_tri"] = (nho + 0.5 * bang) / len(xs)
    return out


def re_lich_su(vt):
    """Độ rẻ P/E so với lịch sử của chính mã (kc_ls): P/E hôm nay không dương −0,5; thiếu vị trí 0; còn lại 0,5 − vị trí."""
    vt = vt or {}
    pe = vt.get("pe_hom_nay")
    if pe is not None and pe <= 0:
        return -0.5
    if vt.get("vi_tri") is None:
        return 0.0
    return 0.5 - vt["vi_tri"]


def he_so_thang_gia(ta_doc=None, tp_doc=None):
    """Hệ số đưa mức kỹ thuật của ZT-24 về thang giá của giá mục tiêu, như ZT-27 làm với mục tiêu kỹ thuật: ta.value ÷
    ta.scale.value_on_adjusted_scale của tệp target_price.json khi có; không thì close_raw ÷ close của ta_score.json data.price_scale khi
    hai giá khác nhau; còn lại 1."""
    ta = (tp_doc or {}).get("ta") or {}
    v, adj = _num(ta.get("value")), _num((ta.get("scale") or {}).get("value_on_adjusted_scale"))
    if v and adj and v > 0 and adj > 0:
        return v / adj
    ps = ((ta_doc or {}).get("data") or {}).get("price_scale") or {}
    c, raw = _num(ps.get("close")), _num(ps.get("close_raw"))
    if c and raw and c > 0 and raw > 0 and not ps.get("adjusted_equals_raw", c == raw):
        return raw / c
    return 1.0


def kc1_tren_thang_gia(ta_doc, he_so=1.0):
    """Mép dưới vùng kháng cự 1 (zones.kc1.lo của ta_score.json) × hệ số thang giá; None khi không có vùng."""
    lo = _num((((ta_doc or {}).get("zones") or {}).get("kc1") or {}).get("lo"))
    return lo * he_so if lo is not None and lo > 0 else None


def gia_bac_b(fa3, kc1):
    """Giá mục tiêu bậc B = ty_trong_fa × FA3 + (1 − ty_trong_fa) × KC1 (L43-sửa: thiếu KC1 thì không có giá bậc B)."""
    if fa3 is None or kc1 is None:
        return None
    w = _w()
    return w * fa3 + (1 - w) * kc1


def chan(diem, tp, gia):
    """{diem, chan}: chặn ngược phía của bậc B (chan_nguoc_phia): báo tăng mà giá mục tiêu không cao hơn giá thì về ngay dưới ngưỡng tăng,
    báo giảm mà giá mục tiêu không thấp hơn giá thì về ngay trên ngưỡng giảm (Trung lập)."""
    up, down = float(CFG.get("nguong_tang", 0.10)), float(CFG.get("nguong_giam", -0.10))
    out = {"diem": diem, "chan": None}
    if not CFG.get("chan_nguoc_phia", True) or tp is None or not gia:
        return out
    if diem >= up and tp <= gia:
        out.update(diem=min(diem, up - 0.0001), chan="tang")
    elif diem <= down and tp >= gia:
        out.update(diem=max(diem, down + 0.0001), chan="giam")
    return out


def diem_tu_t(t, kc_ls, tp, gia):
    """Điểm bậc B từ tổng lợi suất kỳ vọng t (gồm cổ tức): t + w_re_lich_su × kc_ls, có chặn ngược phía."""
    return chan(t + w_re() * (kc_ls or 0.0), tp, gia)


def diem_bac_b(tp, gia, dps12, kc_ls):
    """Điểm bậc B = giá mục tiêu ÷ giá − 1 + cổ tức tiền 12 tháng ÷ giá + w_re_lich_su × kc_ls, có chặn ngược phía: {diem, chan}."""
    return diem_tu_t(label.total_return(tp, gia, dps12 or 0.0), kc_ls, tp, gia)


def hang_theo_bang(x, q):
    """Hạng 0–1 của x theo bảng 101 điểm tăng dần q (LUAT-L43D.md mục 1.4). Trùng một hay nhiều điểm: trung bình vị trí các điểm đó.
    Nằm giữa hai điểm kề: nội suy tuyến tính. Dưới điểm đầu: 0. Trên điểm cuối: 1. x None: None."""
    if x is None:
        return None
    n = len(q) - 1
    lt, rt = bisect.bisect_left(q, x), bisect.bisect_right(q, x)
    if rt > lt:
        return (lt + rt - 1) / 2 / n
    if lt == 0:
        return 0.0
    if lt > n:
        return 1.0
    return (lt - 1 + (x - q[lt - 1]) / (q[lt] - q[lt - 1])) / n


def diem_hang(ey, ct, tn, re, bang, he_so=0.5):
    """{hang, hang_tb, diem_tho}: hạng từng thành phần có số (bỏ thành phần None), h_tb = trung bình các hạng có được (3 hoặc 4), điểm thô
    = he_so × (h_tb − 0,5), trong [−he_so/2; +he_so/2] (LUAT-L43D.md mục 1.3–1.4)."""
    h = {k: hang_theo_bang(v, bang[k]) for k, v in (("ey", ey), ("ct", ct), ("tn", tn), ("re", re)) if v is not None}
    tb = sum(h.values()) / len(h)
    return {"hang": h, "hang_tb": tb, "diem_tho": he_so * (tb - 0.5)}


def thanh_phan(eps, dps12, gia, gia_tri, kc_ls):
    """Bốn thành phần của điểm hạng ở ngày dữ liệu: ey = EPS 4 quý ÷ giá (thiếu EPS: None, bỏ thành phần); ct = cổ tức tiền 12 tháng ÷
    giá (thiếu: 0); tn = giá trị ÷ giá − 1 (FA3; nhánh U: V); re = kc_ls (thiếu: 0)."""
    return {"ey": None if eps is None else eps / gia, "ct": (dps12 or 0.0) / gia, "tn": gia_tri / gia - 1,
            "re": kc_ls if kc_ls is not None else 0.0}


def diem_tu_bac(b, t, tp, price):
    """{diem, chan} của bậc B từ bậc đã tính: điểm theo mức rẻ tổng hợp (cach_diem "hang_4": chặn ngược phía của diem_tho) hay L43-sửa
    (tổng lợi suất t + w_re_lich_su × kc_ls). Đọc cách của chính bậc (cach_diem đã ghi), nên lượt tính trước lô 43d (bậc không có
    cach_diem) giữ điểm L43-sửa như lúc tính giá."""
    b = b or {}
    if b.get("cach_diem") == "hang_4" and b.get("diem_tho") is not None:
        return chan(b["diem_tho"], tp, price)
    return diem_tu_t(t, b.get("kc_ls") or 0.0, tp, price)


def gia_tham_khao(fa3, kdp, kc1, gia):
    """Giá tham khảo 12 tháng của bậc C = 0,5 × (FA3, thiếu thì giá trị không dự phóng) + 0,5 × (KC1, thiếu thì giá ngày dữ liệu); None khi
    không có giá trị cơ bản nào."""
    v = fa3 if fa3 is not None else kdp
    t = kc1 if kc1 is not None else gia
    if v is None or t is None:
        return None
    return 0.5 * v + 0.5 * t


def bac(ticker, nhom, fa3, eps_ttm, pe_hom_nay, co_gia_5050, kc1, co_kdp=False):
    """{bac A/B/C, nhanh (A/B/U/LO/None), do_tin, ly_do (mã của LY_DO hoặc None), trong_ro}. Thứ tự xét (LUAT-L43D.md mục 1.1, dừng ở
    dòng đầu khớp): rổ → A (thiếu giá ghép: C); chứng khoán, bảo hiểm ngoài rổ → A (thiếu giá: C); bất động sản → C; lỗ 4 quý (EPS 4
    quý ≤ 0 hoặc P/E ≤ 0) → B nhánh LO độ tin thấp khi nhanh_l1_lo bật và có FA3, KC1, không thì C lý do "lo" (mã lỗ không bao giờ vào
    U); thiếu EPS 4 quý hoặc P/E (không lỗ) → B nhánh U khi nhanh_thieu_fa3 bật và có V (`co_kdp`), không thì C; thiếu FA3 → U như trên,
    không thì C; thiếu KC1 → C; còn lại B nhánh B độ tin trung bình. `nhom`: tên họ của khong_du_phong.nhom (None = công ty, ngân hàng).
    Hai nhánh tắt: như L43-sửa."""
    do_tin = CFG.get("do_tin") or {}
    if trong_ro(ticker):
        return {"bac": "A" if co_gia_5050 else "C", "nhanh": "A" if co_gia_5050 else None, "do_tin": do_tin.get("ro", "cao"),
                "ly_do": None if co_gia_5050 else "thieu_ta", "trong_ro": True}
    ngoai = do_tin.get("ngoai_ro", "trung bình")
    if nhom in (CFG.get("nhom_giu_v4l_ngoai_ro") or []):
        return {"bac": "A" if co_gia_5050 else "C", "nhanh": "A" if co_gia_5050 else None, "do_tin": ngoai if co_gia_5050 else None,
                "ly_do": None if co_gia_5050 else "thieu_ta", "trong_ro": False}

    def c(ly_do):
        return {"bac": "C", "nhanh": None, "do_tin": None, "ly_do": ly_do, "trong_ro": False}
    u = nhanh_u()
    vao_u = bool(u.get("bat")) and bool(co_kdp)
    b_u = {"bac": "B", "nhanh": "U", "do_tin": u.get("do_tin") or "thấp", "ly_do": None, "trong_ro": False}
    if nhom in (CFG.get("nhom_chua_xep_hang") or []):
        return c("bds")
    if CFG.get("can_lai_4q", True) and not (eps_ttm is not None and eps_ttm > 0 and pe_hom_nay is not None and pe_hom_nay > 0):
        if (eps_ttm is not None and eps_ttm <= 0) or (pe_hom_nay is not None and pe_hom_nay <= 0):
            if nhanh_lo().get("bat") and fa3 is not None and kc1 is not None:
                return {"bac": "B", "nhanh": "LO", "do_tin": nhanh_lo().get("do_tin") or "thấp", "ly_do": None, "trong_ro": False}
            return c("lo")
        return b_u if vao_u else c("thieu_lai")
    if fa3 is None:
        return b_u if vao_u else c("thieu_fa3")
    if kc1 is None:
        return c("thieu_kc1")
    return {"bac": "B", "nhanh": "B", "do_tin": ngoai, "ly_do": None, "trong_ro": False}


# ------------------------------------------------------------------------------------------------------------ số của job
def _doc(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError, TypeError):
        return None


def eps_4q(snap):
    """(EPS 4 quý, nguồn): LNST cổ đông mẹ 4 quý liền nhau công bố tới ngày dữ liệu ÷ số cổ phiếu, từ dòng của chính mã trong truy vấn rổ
    của nhãn theo điểm (runs/<sid>/z2/ro/ro.json, nhan_diem.so_lieu_ma); không có thì EPS 4 quý của FIIN (market_snapshot.json eps_ttm)
    khi ảnh chụp là ngày dữ liệu; (None, lý do) khi không có số nào."""
    from lib import nhan_diem
    ticker, day = snap["ticker"].upper(), snap["data_as_of"]
    doc = _doc(os.path.join(config.ROOT, "runs", snap["snapshot_id"], "z2", "ro", "ro.json"))
    if isinstance(doc, dict) and doc.get("data_as_of") == day and isinstance(doc.get("rows"), list):
        e = nhan_diem.so_lieu_ma(doc["rows"], day).get(ticker) or {}
        if e.get("ln_me_4q") is not None and e.get("so_cp"):
            return e["ln_me_4q"] / e["so_cp"], f"LNST cổ đông mẹ 4 quý tới {e.get('ky')} ÷ số cổ phiếu (FIIN, công bố tới ngày dữ liệu)"
    ms = _doc(os.path.join(snap.get("bundle_dir") or "", "market_snapshot.json")) or {}
    if ms.get("price_date") == day and _num(ms.get("eps_ttm")) is not None:
        return _num(ms["eps_ttm"]), "EPS 4 quý của FIIN (market_snapshot.json)"
    return None, "không có LNST cổ đông mẹ 4 quý của mã"


def kdp_tham_khao(snap, close):
    """Giá trị không dự phóng cho giá tham khảo khi chưa có FA3: P/B trung vị 5 năm × BVPS theo P/B của FIIN (khong_du_phong.lich_su_pb,
    pb_fiin), cùng luật kiểm (đủ lịch sử, P/B dương, trong khoảng giá trị); (giá trị, lý do khi None)."""
    from lib import khong_du_phong as kdp
    try:
        hist = kdp.lich_su_pb(os.path.join(snap["bundle_dir"], kdp.CFG.get("lich_su") or "valuation_history.csv"), snap["data_as_of"])
    except kdp.KhongDinhGia as no:
        return None, no.why
    ngay_pb, pb, _ = kdp.pb_fiin(snap["bundle_dir"], snap["data_as_of"])
    if pb is None or pb <= 0 or not close:
        return None, "không có P/B dương của FIIN ngày dữ liệu"
    # 9.1: BVPS suy ngược = giá ngày dữ liệu ÷ P/B FIIN, nên P/B phải cùng thời với giá (như cu_ngay của nhánh không dự phóng chính)
    cu = (dt.date.fromisoformat(snap["data_as_of"]) - dt.date.fromisoformat(ngay_pb)).days
    if cu > int(kdp.CFG.get("cu_ngay", 10)):
        return None, f"P/B của FIIN chỉ đến {ngay_pb}, cũ {cu} ngày so với ngày dữ liệu {snap['data_as_of']}"
    value = float(hist["p50"]) * float(close) / float(pb)
    lo, hi = kdp.CFG.get("khoang_gia_tri") or [0.2, 3.0]
    if not lo <= value / close <= hi:
        return None, f"giá trị không dự phóng bằng {value / close:.2f} lần giá, ngoài {lo}–{hi} lần"
    return value, None


def _ta(snap, state):
    path, lacking = resolve(FLOW["z2"]["inputs"]["ta_score"], state, need_pass=False)
    return (_doc(path) if path and not lacking else None), path


def _tp_doc(price):
    f = (price or {}).get("file")
    return _doc(os.path.join(config.ROOT, f)) if f else None


def danh_gia(snap, state, fa3=None, price=None):
    """Bậc của lượt từ trạng thái job: {bac, do_tin, ly_do, ly_do_ngan, cau_ly_do, trong_ro, nhom, eps_4q, eps_nguon, pe_hom_nay, vi_tri_pe,
    so_phien_pe, kc_ls, kc1, he_so_thang_gia, gia, dps_12m, fa3, và theo bậc: gia_muc_tieu, diem, chan, nhan (B); gia_tham_khao,
    gia_tri_tham_khao, nguon_gia_tri (C)}. `price`: kết quả ZT-27 của qm.price_12m (None khi lượt không tới bước giá).
    Lô 43d: bậc B ghi thêm nhanh (B/U/LO), cach_diem, thanh_phan {ey, ct, tn, re}, diem_tho, nguon_gia_tri ("FA3" | "KDP"), gia_tri_kdp
    (V của nhánh U); khi cach_diem = "hang_4" thêm hang {ey, ct, tn, re}, hang_tb, he_so_diem. tong_loi_suat vẫn ghi để hiện."""
    from lib import khong_du_phong as kdp
    from lib import qm
    ticker, day = snap["ticker"].upper(), snap["data_as_of"]
    try:
        nhom = kdp.nhom(snap)
    except Exception:  # noqa: BLE001 - không đọc được ORGANIZATION: coi như công ty
        nhom = None
    bd = snap.get("bundle_dir") or ""
    vt = vi_tri_pe(os.path.join(bd, kdp.CFG.get("lich_su") or "valuation_history.csv"), day,
                   os.path.join(bd, CFG["pe_bo_sung"]) if CFG.get("pe_bo_sung") else None)
    eps, eps_src = eps_4q(snap)
    ta_doc, _ = _ta(snap, state)
    tp_doc = _tp_doc(price)
    he = he_so_thang_gia(ta_doc, tp_doc)
    kc1 = kc1_tren_thang_gia(ta_doc, he)
    try:
        close = qm.close(snap)[0]
    except (OSError, RuntimeError, ValueError, KeyError):
        close = None
    dps12 = qm.dps_12m(snap)[0]
    co_gia = _num((price or {}).get("tp")) is not None
    b = bac(ticker, nhom, _num(fa3), eps, vt.get("pe_hom_nay"), co_gia, kc1)
    v_kdp, why_kdp, da_tinh_kdp = None, None, False
    if b["bac"] == "C" and b["ly_do"] in ("thieu_fa3", "thieu_lai") and nhanh_u().get("bat"):
        # lô 43d, nhánh U: V (P/B trung vị 5 năm × giá ÷ P/B FIIN) tính trước khi xếp bậc lại; cùng hàm bậc C dùng cho giá tham khảo
        v_kdp, why_kdp = kdp_tham_khao(snap, close)
        da_tinh_kdp = True
        if v_kdp is not None:
            b = bac(ticker, nhom, _num(fa3), eps, vt.get("pe_hom_nay"), co_gia, kc1, co_kdp=True)
    kc_ls = re_lich_su(vt)
    out = {**b, "ly_do_ngan": LY_DO[b["ly_do"]][0] if b["ly_do"] else None, "cau_ly_do": LY_DO[b["ly_do"]][1] if b["ly_do"] else None,
           "nhom": nhom or "công ty", "eps_4q": eps, "eps_nguon": eps_src, "pe_hom_nay": vt.get("pe_hom_nay"),
           "ngay_pe": vt.get("ngay_hom_nay"), "vi_tri_pe": vt.get("vi_tri"), "so_phien_pe": vt.get("so_phien"),
           "so_phien_pe_bo_sung": vt.get("so_phien_bo_sung"), "kc_ls": kc_ls,
           "w_re_lich_su": w_re(), "kc1": kc1, "he_so_thang_gia": he, "gia": close, "dps_12m": dps12, "fa3": _num(fa3),
           "trang_thai": CFG.get("trang_thai") or "PROVISIONAL"}
    if b["bac"] == "B" and close:
        u = b.get("nhanh") == "U"
        tp = W_U * v_kdp + (1 - W_U) * close if u else gia_bac_b(_num(fa3), kc1)
        cach = cach_diem()
        tl = label.total_return(tp, close, dps12)
        tph = thanh_phan(eps, dps12, close, v_kdp if u else _num(fa3), kc_ls)
        if cach == "hang_4":
            dh = diem_hang(tph["ey"], tph["ct"], tph["tn"], tph["re"], bang_phan_vi(), he_so_hang())
            d = chan(dh["diem_tho"], tp, close)
            out.update(hang=dh["hang"], hang_tb=dh["hang_tb"], diem_tho=dh["diem_tho"], he_so_diem=he_so_hang())
        else:  # L43-sửa: tổng lợi suất + w_re_lich_su × kc_ls
            d = diem_bac_b(tp, close, dps12, kc_ls)
            out["diem_tho"] = label.total_return(tp, close, dps12 or 0.0) + w_re() * (kc_ls or 0.0)
        out.update(gia_muc_tieu=tp, diem=d["diem"], chan=d["chan"], nhan=label.label(d["diem"]), tong_loi_suat=tl, cach_diem=cach,
                   thanh_phan=tph, nguon_gia_tri="KDP" if u else "FA3", gia_tri_kdp=v_kdp if u else None)
    elif b["bac"] == "C" and not b["trong_ro"]:
        v, why = (_num(fa3), None) if fa3 is not None else ((v_kdp, why_kdp) if da_tinh_kdp else kdp_tham_khao(snap, close))
        out.update(nhan=NHAN, gia_tham_khao=gia_tham_khao(_num(fa3), None if fa3 is not None else v, kc1, close), gia_tri_tham_khao=v,
                   nguon_gia_tri="FA3" if fa3 is not None else ("KDP" if v is not None else None), ly_do_khong_gia_tri=why,
                   chan_tham_khao="kc1" if kc1 is not None else "gia")
        if b["ly_do"] == "thieu_fa3" and v is not None:
            out["cau_ly_do"] += " " + CAU_KDP
    return out


# ------------------------------------------------------------------------------------------------------------ chỗ nối
def _ghi_tep_b(snap, tp_doc, b, ta_path):
    """Tệp giá bậc B (cùng dạng target_price.json của ZT-27 để F2, Bảng 5, bài Định giá đọc thành phần): bản sao tệp ZT-27 gốc (khi có)
    đổi trọng số, mục tiêu kỹ thuật (mép dưới kháng cự 1 trên thang giá của giá mục tiêu) và giá. Trả đường dẫn tương đối."""
    doc = copy.deepcopy(tp_doc) if tp_doc else {"schema": "target_price.output@1", "ticker": snap["ticker"], "as_of": snap["data_as_of"],
                                                "reference_date": snap["data_as_of"], "case": 3, "unit": "VND/share", "horizon_months": 12,
                                                "fa": {"slot": "FA3", "provider": "standard"}}
    if b.get("nhanh") == "U":
        doc = tep_gia_u(snap, b, base=doc)
        target = os.path.join(job.next_dir("runs", snap["snapshot_id"], "z2", "qm", "phu_thi_truong"), "target_price.json")
        with open(target, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        return os.path.relpath(target, config.ROOT)
    w = _w()
    kc1 = b["kc1"]
    adj = kc1 / b["he_so_thang_gia"] if b["he_so_thang_gia"] else kc1
    scale = ((tp_doc or {}).get("ta") or {}).get("scale")
    doc["fa"] = {**(doc.get("fa") or {}), "value": b["fa3"]}
    doc["ta"] = {"basis": "kc1_lo", "basis_from": "phu_thi_truong", "field": "zones.kc1.lo", "slot": "TA_KC1", "value": kc1,
                 "label": {"vi": "biên dưới vùng kháng cự 1 của phân tích kỹ thuật (luật phủ thị trường)",
                           "en": "lower edge of the first resistance zone (market coverage rule)"},
                 "upstream_reason": {"field": "zones.kc1", "value": "KC1_LOWER_EDGE"}, "reason": None,
                 "source": {"file": os.path.basename(ta_path or "ta_score.json"), "schema": "ta_score.result@1"},
                 # Thang giá ghi ở khoá riêng (không phải `scale`): F2 (f2_bang5.parts) tính lại giá mục tiêu bằng
                 # scale.value_on_adjusted_scale, còn giá bậc B dùng KC1 đã quy về thang giá (`value`); 45 mã 27/11/2026 lệch
                 # khoảng 0,5 đồng vì close_raw làm tròn, F2 sẽ mất dòng Cách tính.
                 **({"thang_gia": {**scale, "value_on_adjusted_scale": adj, "he_so": b["he_so_thang_gia"]}}
                    if scale and abs(b["he_so_thang_gia"] - 1) > 1e-12 else {})}
    doc["weights"] = {"fa": w, "ta": 1 - w}
    doc["tp"] = b["gia_muc_tieu"]
    doc["tp_reason"] = None
    doc["formula"] = "tp = weights.fa * FA + weights.ta * TA (TA = zones.kc1.lo)"
    doc["phu_thi_truong"] = {"bac": "B", "nhanh": b.get("nhanh"), "trang_thai": b["trang_thai"], "zt27_tp": (tp_doc or {}).get("tp")}
    target = os.path.join(job.next_dir("runs", snap["snapshot_id"], "z2", "qm", "phu_thi_truong"), "target_price.json")
    with open(target, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    return os.path.relpath(target, config.ROOT)


def tep_gia_u(snap, b, base=None):
    """Nội dung tệp giá của nhánh U (lô 43d, cùng dạng target_price.json của ZT-27 để F2 đọc thành phần): fa = {slot "KDP", value V},
    ta = {basis "gia_ngay_du_lieu", value giá}, weights ½/½, tp. `base`: bản sao tệp ZT-27 gốc khi có (giữ khoá chung). Không ghi gì;
    F2 dùng trực tiếp khi lượt không qua qm.price_12m (định giá bị từ chối, bậc tính ở cua_job)."""
    doc = copy.deepcopy(base) if base else {"schema": "target_price.output@1", "ticker": snap["ticker"], "as_of": snap["data_as_of"],
                                            "reference_date": snap["data_as_of"], "case": 3, "unit": "VND/share", "horizon_months": 12}
    doc["fa"] = {"slot": "KDP", "provider": "phu_thi_truong", "value": b["gia_tri_kdp"],
                 "label": {"vi": TEN_KDP, "en": "5-year median P/B value (market coverage rule)"}}
    doc["ta"] = {"basis": "gia_ngay_du_lieu", "basis_from": "phu_thi_truong", "field": "close", "slot": "GIA", "value": b["gia"],
                 "label": {"vi": "giá hiện tại (luật phủ thị trường)", "en": "price on the data date (market coverage rule)"},
                 "upstream_reason": None, "reason": None, "source": {"file": "prices_daily.csv", "schema": "bundle"}}
    doc["weights"] = {"fa": W_U, "ta": 1 - W_U}
    doc["tp"] = b["gia_muc_tieu"]
    doc["tp_reason"] = None
    doc["formula"] = "tp = weights.fa * KDP + weights.ta * close (nhánh U)"
    doc["phu_thi_truong"] = {"bac": "B", "nhanh": "U", "trang_thai": b.get("trang_thai"), "zt27_tp": (base or {}).get("tp")}
    return doc


def ap(snap, state, value, out):
    """Áp luật lên kết quả giá 12 tháng của qm.price_12m (khoá bật): bậc A trả nguyên kết quả cộng `phu_thi_truong`; bậc B thay giá
    bằng giá bậc B (tệp riêng cùng dạng ZT-27), kết quả ZT-27 gốc ở `zt27`; bậc C (ngoài rổ) bỏ giá mục tiêu, thêm giá tham khảo, giữ
    ZT-27 gốc ở `zt27`. Khoá tắt: trả nguyên `out`.
    Lô 4: lượt bỏ FA3 (value.bo_fa3, cờ FA3_BO_CHUA_DU_LICH_SU) đi ap_bo_fa3 trước mọi bậc: không có giá mục tiêu, giá tham khảo = TA."""
    bo = bo_fa3(value)
    if bo:
        return ap_bo_fa3(snap, state, out, bo)
    if not bat():
        return out
    bundle_dir = snap.get("bundle_dir")
    if trong_ro(snap["ticker"]):  # rổ 100 mã: giữ nguyên giá và nhãn
        return {**out, "phu_thi_truong": do_tin_du_lieu(bac_ro(_num(out.get("tp")) is not None), bundle_dir)}
    fa3 = (value or {}).get("value_per_share")
    try:
        b = do_tin_du_lieu(danh_gia(snap, state, fa3, out), bundle_dir)
    except Exception as error:  # noqa: BLE001 - không tính được bậc: giữ kết quả ZT-27 như khoá tắt, ghi lỗi
        return {**out, "phu_thi_truong_loi": f"{type(error).__name__}: {str(error)[:300]}"}
    if b["bac"] == "A":
        return {**out, "phu_thi_truong": b}
    zt27 = {k: v for k, v in out.items()}
    if b["bac"] == "B" and b.get("gia_muc_tieu") is not None:
        ta_doc, ta_path = _ta(snap, state)
        rel = _ghi_tep_b(snap, _tp_doc(out), b, ta_path)
        if b.get("nhanh") == "U":  # lô 43d: có FA3 nhưng thiếu lãi 4 quý hay P/E: ½ V + ½ giá
            return {"case": out.get("case") or 3, "tp": b["gia_muc_tieu"], "active_layer": out.get("active_layer"), "fa3": None,
                    "gia_tri_kdp": b["gia_tri_kdp"], "ta": b["gia"], "weights": {"fa": W_U, "ta": 1 - W_U}, "file": rel,
                    "note_vi": NOTE_U, "chan_ky_thuat": "gia", "zt27": zt27, "phu_thi_truong": b}
        return {"case": out.get("case") or 3, "tp": b["gia_muc_tieu"], "active_layer": out.get("active_layer"), "fa3": fa3,
                "ta": b["kc1"], "weights": {"fa": _w(), "ta": 1 - _w()}, "file": rel,
                "note_vi": (NOTE_B if b.get("cach_diem") == "hang_4" else NOTE_B_CU).format(
                    fa=_vn(_w() * 100, 2).rstrip("0").rstrip(",") + "%", ta=_vn((1 - _w()) * 100, 2).rstrip("0").rstrip(",") + "%"), "chan_ky_thuat": "kc1",
                "zt27": zt27, "phu_thi_truong": b}
    if b["bac"] == "B":  # thiếu giá ngày dữ liệu: không tính được điểm, giữ như C
        b = {**b, "bac": "C", "ly_do": "thieu_kc1", "nhan": NHAN}
    return {"status": "chua_xep_hang", "tp": None, "fa3": fa3, "gia_tham_khao": b.get("gia_tham_khao"), "note_vi": NOTE_C,
            "zt27": zt27, "phu_thi_truong": b}


def gia_bds_de_ra_soat(price, value):
    """Trả giá đã tính theo P/B công bố và mục tiêu kỹ thuật khi bậc cũ giữ lại vì nhóm ngành."""
    price = price or {}
    b, raw = price.get("phu_thi_truong") or {}, price.get("zt27") or {}
    methods = (value or {}).get("methods") or []
    if (price.get("tp") is not None or b.get("ly_do") != "bds" or bo_fa3(price)
            or len(methods) != 1 or methods[0].get("id") != "pb_cong_bo_p50"):
        return None
    fa, ta, tp = (_num(raw.get(k)) for k in ("fa3", "ta", "tp"))
    weights = raw.get("weights") or {}
    w_fa, w_ta = (_num(weights.get(k)) for k in ("fa", "ta"))
    if (None in (fa, ta, tp, w_fa, w_ta) or min(fa, ta, tp, w_fa, w_ta) <= 0
            or abs(w_fa + w_ta - 1.0) > 1e-9
            or abs(tp - w_fa * fa - w_ta * ta) > 0.01
            or abs(fa - (_num((value or {}).get("value_per_share")) or 0.0)) > 0.01):
        return None
    return {**raw, "zt27": raw, "phu_thi_truong": {**b, "bac": "A", "nhanh": "A", "do_tin": "thấp",
                                                    "ly_do": None, "ly_do_ngan": None, "cau_ly_do": None}}


# ------------------------------------------------------------------------------------------------------------ lô 4: bỏ FA3
def bo_fa3(x):
    """Thông tin bỏ FA3 của lượt (value.bo_fa3 của forecast_flow, hay bo_fa3 của bậc đã lưu): {pb, khong_moc, ty_le_gia, phuong_phap,
    gia_tri, gia, cau}; None khi lượt không bỏ FA3."""
    v = x.get("bo_fa3") if isinstance(x, dict) else None
    return v if isinstance(v, dict) and v else None


def ap_bo_fa3(snap, state, out, bo):
    """Giá 12 tháng của lượt bỏ FA3 (lô 4): không có giá mục tiêu (tp None); giá tham khảo 12 tháng = mục tiêu kỹ thuật mà ZT-27 dùng
    (`ta` của kết quả, đã theo thang giá của giá mục tiêu). Mã rổ 100 mã: bậc B nhánh U, độ tin cậy thấp (nhãn theo điểm của rổ tính trên
    giá tham khảo); mã ngoài rổ: bậc C "Chưa xếp hạng" (lý do lỗ hay bất động sản giữ trước, không thì lý do bỏ FA3), giá tham khảo = TA.
    Thiếu mục tiêu kỹ thuật: không có giá nào (mã rổ như rổ thiếu giá). Kết quả ZT-27 gốc (ghép FA3 và TA) giữ ở `zt27`."""
    from lib import qm
    zt27 = dict(out or {})
    ta = _num(zt27.get("ta"))
    try:
        close = qm.close(snap)[0]
    except (OSError, RuntimeError, ValueError, KeyError):
        close = None
    chung = {"bo_fa3": bo, "nguon_gia_tri": "TA", "fa3": None, "gia": close, "ta": ta, "trang_thai": TRANG_THAI_BO}
    if trong_ro(snap["ticker"]):
        if ta is None:
            b = {**bac_ro(False), **chung}
        else:
            b = {"bac": "B", "nhanh": "U", "do_tin": nhanh_u().get("do_tin") or "thấp", "ly_do": None, "ly_do_ngan": None, "trong_ro": True,
                 **chung, "gia_muc_tieu": ta, "gia_tham_khao": ta, "gia_tri_kdp": None, "cau_ly_do": cau_bo_fa3(bo)}
    else:
        try:  # số mô tả của mã (EPS 4 quý, P/E, mục tiêu kỹ thuật gần nhất…) như bậc khi không có FA3; không tính được thì bỏ qua
            g = danh_gia(snap, state, None, out)
        except Exception:  # noqa: BLE001
            g = {}
        ly = g.get("ly_do") if g.get("bac") == "C" and g.get("ly_do") in ("bds", "lo") else "bo_fa3"
        giu = ("nhom", "eps_4q", "eps_nguon", "pe_hom_nay", "ngay_pe", "vi_tri_pe", "so_phien_pe", "so_phien_pe_bo_sung", "kc_ls", "kc1",
               "he_so_thang_gia", "dps_12m")
        b = {**{k: g.get(k) for k in giu if k in g}, "bac": "C", "nhanh": None, "do_tin": None, "ly_do": ly, "ly_do_ngan": LY_DO[ly][0],
             "trong_ro": False, **chung, "nhan": NHAN, "gia_tham_khao": ta, "gia_tri_tham_khao": None, "chan_tham_khao": "ta",
             "cau_ly_do": ("" if ly == "bo_fa3" else LY_DO[ly][1] + " ") + cau_bo_fa3(bo)}
    note = NOTE_BO_FA3 if ta is not None else (zt27.get("note_vi") or NOTE_BO_FA3)
    return {"status": "gia_tham_khao" if ta is not None else (zt27.get("status") or "missing"), "case": zt27.get("case"), "tp": None,
            "gia_tham_khao": ta, "active_layer": zt27.get("active_layer"), "fa3": None, "ta": ta, "weights": {"fa": 0.0, "ta": 1.0},
            "file": zt27.get("file"), "note_vi": note, "chan_ky_thuat": "ta", "bo_fa3": bo, "zt27": zt27, "phu_thi_truong": b,
            **({"ta_du_phong": zt27["ta_du_phong"]} if zt27.get("ta_du_phong") else {})}


def cau_bo_fa3(bo, nguon=False):
    """Câu lý do bỏ FA3 bằng lời thường (bài Định giá, F2, cờ): 'Chưa đủ lịch sử định giá của chính mã (237 phiên P/B), phương pháp còn
    lại cho giá trị bằng 0,06 lần giá nên không dùng; giá tham khảo theo phân tích kỹ thuật.' `nguon`: thêm dấu nguồn [S1] (lịch sử P/B
    của bundle), [S3] (giá trị của công cụ định giá) cho bài Định giá (tầng A)."""
    s1, s3 = (" [S1]", " [S3]") if nguon else ("", "")
    pb = (bo or {}).get("pb") or {}
    if pb.get("n") is not None and pb.get("can") and pb["n"] < pb["can"]:
        ls = f"{pb['n']} phiên P/B{s1}"
    else:  # P/B đủ phiên nhưng P/E, P/B chưa có mốc 5 năm của công cụ định giá
        ls = "P/E và P/B chưa đủ năm năm lịch sử"
    r = _num((bo or {}).get("ty_le_gia"))
    lan = f"bằng {_vn(r, 2)} lần giá{s3}" if r is not None else f"quá xa giá{s3}"
    return f"Chưa đủ lịch sử định giá của chính mã ({ls}), phương pháp còn lại cho giá trị {lan} nên không dùng; giá tham khảo theo phân tích kỹ thuật."


def bac_ro(co_gia):
    """Bậc của mã rổ 100 mã: A độ tin cậy cao khi có giá 12 tháng; không có giá thì C nhưng giữ như hiện nay (không nhãn, không giá tham
    khảo)."""
    return {"bac": "A" if co_gia else "C", "nhanh": "A" if co_gia else None, "do_tin": (CFG.get("do_tin") or {}).get("ro", "cao"),
            "ly_do": None if co_gia else "thieu_ta", "ly_do_ngan": None if co_gia else LY_DO["thieu_ta"][0], "trong_ro": True,
            "trang_thai": CFG.get("trang_thai") or "PROVISIONAL"}


def q6_data(bundle_dir, extras, plan, day=None, datasets=None):
    """Một nguồn chỉ được xác nhận không công bố khi có trạng thái rõ từ bước nạp."""
    plan_ok = (not day or str(plan.get("year")) == str(day)[:4]) and any(
        isinstance(row, dict) and (
            any(_num(row.get(k)) is not None for k in ("value", "growth_pct", "value_low", "bound_value"))
            or row.get("moc") == "không chia")
        for row in [*(plan.get("items") or []), *(plan.get("other_items") or [])])
    try:
        news = su_kien.read(bundle_dir, "news.csv")
    except (OSError, UnicodeDecodeError, csv.Error):
        news = None
    news_ok = any((r.get("title") or "").strip() for r in news or [])
    out = {}
    for key, name, has_data in (
        ("plan", "kế hoạch năm", plan_ok),
        ("consensus", "dự phóng đồng thuận", (extras.get("consensus") or {}).get("state") == "ok"),
        ("news", "tin doanh nghiệp", news_ok),
    ):
        status = (extras.get(key) or {}).get("state")
        empty_news = key == "news" and news == [] and ((datasets or {}).get("news") or {}).get("rows") == 0
        out[name] = "co" if has_data else "khong_cong_bo" if status == "not_published" or empty_news else "chua_nap"
    return out


def q6_sources(bundle_dir, day=None):
    manifest = (_doc(os.path.join(bundle_dir, "manifest.json")) or {}) if bundle_dir else {}
    plan = (_doc(os.path.join(bundle_dir, "plan.json")) or {}) if bundle_dir else {}
    return q6_data(bundle_dir, manifest.get("extras") or {}, plan, day or manifest.get("today"), manifest.get("datasets"))


def do_tin_du_lieu(bac, bundle_dir, co_khoan_mot_lan=False):
    """Q6 hạ bậc với nguồn đã xác nhận không có công bố. Khoản một lần hạ tối đa một bậc."""
    q6_on = config.LO9F_Q["q6"]["bat"]
    if not bac or not (bundle_dir or co_khoan_mot_lan or q6_on):
        return bac
    cfg = (CFG.get("do_tin") or {}).get("thieu_du_lieu") or {}
    thang = cfg.get("thang") or []
    muc_goc = bac.get("do_tin_goc", bac.get("do_tin"))
    if muc_goc not in thang:
        return bac
    if "do_tin_goc" in bac:  # Bundle có thể được bổ sung sau lần tính giá, tính lại từ bậc tin cậy gốc.
        bac = {k: v for k, v in bac.items() if k not in ("do_tin_goc", "ly_do_do_tin", "do_tin_du_lieu", "q6")}
        bac["do_tin"] = muc_goc
    reasons = []
    if co_khoan_mot_lan:
        from lib.qm import CAU_KHOAN_MOT_LAN

        reasons.append(CAU_KHOAN_MOT_LAN)
    if q6_on:
        sources = q6_sources(bundle_dir)
        missing = [key for key, value in sources.items() if value == "khong_cong_bo"]
        if missing:
            reasons.insert(0, f"Chưa có công bố về {', '.join(missing)}.")
        steps = max(min(len(missing), 2), int(bool(co_khoan_mot_lan)))
        return {**bac, "do_tin": thang[max(0, thang.index(muc_goc) - steps)], "do_tin_goc": muc_goc,
                "ly_do_do_tin": " ".join(reasons), "do_tin_du_lieu": "Q6", "q6": sources}
    if not reasons:
        return bac
    i = thang.index(muc_goc)
    return {**bac, "do_tin": thang[max(0, i - 1)], "do_tin_goc": muc_goc, "ly_do_do_tin": " ".join(reasons),
            "do_tin_du_lieu": "PROVISIONAL"}


def cua(z2_state):
    """Bậc đã lưu của lượt (price_12m.phu_thi_truong của trạng thái Z2); None khi khoá tắt hoặc chưa có."""
    if not bat():
        return None
    return ((z2_state or {}).get("price_12m") or {}).get("phu_thi_truong")


def gia_khi_chua_co_z2(snap, state):
    """Giá mục tiêu của luật phủ thị trường khi Z2 không có giá (định giá bị từ chối, chưa có FA3; nhánh U của lô 43d: ½ giá trị theo P/B
    mức giữa 5 năm + ½ giá), đúng điều kiện F2 dùng (f2_data._tp_phu_thi_truong): {tp, nhanh, gia_tri_kdp, gia, do_tin}; None khi không phải
    bậc B ngoài rổ hay khoá tắt. Sau chạy thử 03/12/2026 (A32): run_report và bài Tổng hợp nhận giá này như F2.
    Lô 4: mã rổ bỏ FA3 (bậc B nhánh U, giá tham khảo = mục tiêu kỹ thuật) cũng nhận, thêm nguon_gia "TA" để người đọc phân biệt."""
    try:
        b = cua_job(snap, state)
    except Exception:  # noqa: BLE001 - không tính được bậc thì như không có giá
        return None
    if not b or b.get("bac") != "B" or (b.get("trong_ro") and not bo_fa3(b)) or b.get("gia_muc_tieu") is None:
        return None
    return {"tp": b["gia_muc_tieu"], "nhanh": b.get("nhanh"), "gia_tri_kdp": b.get("gia_tri_kdp"), "gia": b.get("gia"),
            "do_tin": b.get("do_tin"), **({"nguon_gia": "TA", "bo_fa3": True} if bo_fa3(b) else {})}


def cua_job(snap, state):
    """Bậc của lượt cho F2, bài Định giá: bậc đã lưu ở price_12m; lượt chưa tới bước giá hay không có giá (định giá bị từ chối, chưa có
    FA3, thiếu mục tiêu kỹ thuật ở job cũ) thì tính ngay từ job (danh_gia với FA3 của trạng thái, không ghi gì). Giá của job tính trước lô 43
    (có giá, chưa có bậc) thì None: giữ như cũ cho tới khi định giá lại. None khi khoá tắt."""
    if not bat():
        return None
    z2 = (state or {}).get("z2") or {}
    bundle = snap.get("bundle_dir")
    co_mot_lan = bool(z2.get("co_khoan_mot_lan") or (z2.get("price_12m") or {}).get("khoan_mot_lan"))
    got = cua(z2)
    if got:
        return do_tin_du_lieu(got, bundle, co_mot_lan)
    if trong_ro(snap["ticker"]):
        return do_tin_du_lieu(bac_ro(_num((z2.get("price_12m") or {}).get("tp")) is not None), bundle, co_mot_lan)
    if _num((z2.get("price_12m") or {}).get("tp")) is not None:  # giá tính trước lô 43 (chưa qua luật): không xếp lại khi chưa định giá lại
        return None
    try:
        return do_tin_du_lieu(danh_gia(snap, state, z2.get("fa3"), z2.get("price_12m")), bundle, co_mot_lan)
    except Exception:  # noqa: BLE001 - thiếu bundle (job dựng dở): không có bậc
        return None


# ------------------------------------------------------------------------------------------------------------ câu chữ
def _vn(x, places=0):
    s = f"{abs(float(x)):,.{places}f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return ("-" if round(float(x), places) < 0 else "") + s


def _dau(x, places=1):
    s = _vn(abs(x), places)
    r = round(x, places)
    return ("−" if r < 0 else "+" if r > 0 else "") + s


def _pct(x):
    """Phần trăm một chữ số lẻ trong phép cộng; số âm trong ngoặc: (−3,1%)."""
    s = f"{_vn(abs(x) * 100, 1)}%"
    return f"(−{s})" if round(x * 100, 1) < 0 else s


def cau_do_tin(b):
    """", độ tin cậy cao." / ", độ tin cậy trung bình." theo bậc (thêm cuối câu khuyến nghị); rỗng khi không có."""
    return f", độ tin cậy {b['do_tin']}." if b and b.get("do_tin") and b.get("bac") in ("A", "B") else "."


def _so_ma(h):
    """Hạng h (0–1) đọc ra bằng lời: "cao hơn X% số mã" khi X ≥ 50, "thấp hơn (100 − X)% số mã" khi X < 50; X nguyên, một chữ số lẻ khi
    0 < X < 1 hay 99 < X < 100 (như câu P/E); hết thang thì "cao hơn mọi mã" / "thấp hơn mọi mã" (LUAT-L43D.md mục 5)."""
    x = h * 100
    chieu, y = ("thấp hơn", 100 - x) if x < 50 else ("cao hơn", x)
    if y >= 100:
        return f"{chieu} mọi mã"
    le = 1 if 0 < y < 1 or 99 < y < 100 else 0
    if le and round(y, 1) >= 100:
        y = 99.9
    return f"{chieu} {_vn(y, le)}% số mã"


def _cau_pe(b):
    """Câu vị trí P/E 5 năm (giữ cả hai nhánh "không dương" và "chưa đủ lịch sử")."""
    if b.get("pe_hom_nay") is not None and b["pe_hom_nay"] <= 0:
        return "P/E hiện tại không dương nên mức rẻ so với lịch sử là −50%."
    if b.get("vi_tri_pe") is None:
        return "Chưa đủ lịch sử P/E 5 năm nên mức rẻ so với lịch sử bằng 0."
    # P/E thấp hơn nửa lịch sử thì nói "thấp hơn (100 − x)%" cho dễ đọc (AAA lô 43: "cao hơn 0,1%" đọc ngược nghĩa)
    x = b["vi_tri_pe"] * 100
    chieu, y = ("thấp hơn", 100 - x) if x < 50 else ("cao hơn", x)
    return f"P/E hiện tại {chieu} {_vn(y, 1 if 0 < y < 1 or 99 < y < 100 else 0)}% số phiên trong 5 năm qua."


def cau_lech_khuyen_nghi(nhan, loi_suat, diem, dong_gop):
    """Giải thích đổi mức khi phần định giá rẻ/đắt đẩy điểm qua ngưỡng nhãn."""
    if None in (loi_suat, diem, dong_gop) or not dong_gop:
        return None
    rieng = label.label(loi_suat)
    if nhan == rieng or nhan != label.label(diem) or (diem - loi_suat) * dong_gop <= 0:
        return None
    chieu = "giảm" if dong_gop < 0 else "tăng"
    return f"Định giá tương đối làm {chieu} mức đánh giá so với khi chỉ xét lợi suất kỳ vọng."


def cau_bac_b(b, kq, t, tp, price):
    """Các câu ngắn của bậc B cho F2: kết luận trước, câu dưới 25 chữ, không chữ nội bộ. Lô 43d (bậc tính với cach_diem = "hang_4"):
    câu theo LUAT-L43D.md mục 5.1–5.3 (mức rẻ tổng hợp của bốn yếu tố, nhánh U, nhánh lỗ); bậc tính theo L43-sửa giữ câu cũ."""
    if b.get("cach_diem") == "hang_4" and b.get("hang_tb") is not None:
        return _cau_hang(b, kq, tp, price) + ([b["ly_do_do_tin"]] if b.get("ly_do_do_tin") else [])
    up = tp / price - 1
    out = [f"Khuyến nghị {kq['nhan']} với điểm {_dau(kq['diem'] * 100)}%, độ tin cậy {b.get('do_tin') or 'trung bình'}.",
           f"Giá mục tiêu 12 tháng {_vn(tp)} đồng, tiềm năng tăng giá {_dau(up * 100)}%.",
           f"Giá mục tiêu là trung bình của giá trị cơ bản {_vn(b['fa3'])} đồng và mục tiêu kỹ thuật gần nhất {_vn(b['kc1'])} đồng."]
    goc = t + w_re() * b["kc_ls"]
    out.append(f"Điểm = tổng lợi suất kỳ vọng {_pct(t)} + {_vn(w_re(), 2)} × mức rẻ so với lịch sử {_pct(b['kc_ls'])} = {_pct(goc)}.")
    if not kq.get("chan") and (cau := cau_lech_khuyen_nghi(kq["nhan"], t, kq["diem"], w_re() * b["kc_ls"])):
        out.append(cau)
    if kq.get("chan") == "tang":
        out.append("Điểm vượt ngưỡng tăng nhưng giá mục tiêu không cao hơn giá hiện tại, nên giữ Trung lập.")
    elif kq.get("chan") == "giam":
        out.append("Điểm vượt ngưỡng giảm nhưng giá mục tiêu không thấp hơn giá hiện tại, nên giữ Trung lập.")
    if b.get("pe_hom_nay") is not None and b["pe_hom_nay"] <= 0:
        out.append("P/E hiện tại không dương nên mức rẻ so với lịch sử là −50%.")
    elif b.get("vi_tri_pe") is None:
        out.append("Chưa đủ lịch sử P/E 5 năm nên mức rẻ so với lịch sử bằng 0.")
    else:
        # P/E thấp hơn nửa lịch sử thì nói "thấp hơn (100 − x)%" cho dễ đọc (AAA lô 43: "cao hơn 0,1%" đọc ngược nghĩa)
        x = b["vi_tri_pe"] * 100
        chieu, y = ("thấp hơn", 100 - x) if x < 50 else ("cao hơn", x)
        out.append(f"P/E hiện tại {chieu} {_vn(y, 1 if 0 < y < 1 or 99 < y < 100 else 0)}% số phiên trong 5 năm qua.")
    if b.get("nhanh") == "LO" or (not b.get("nhanh") and not b.get("ly_do_do_tin")
                                 and b.get("do_tin") == (nhanh_lo().get("do_tin") or "thấp")):
        out.append("Công ty lỗ trong 4 quý gần nhất và nằm ngoài rổ 100 mã theo dõi chính nên độ tin cậy thấp.")
    else:
        out.append("Mã nằm ngoài rổ 100 mã theo dõi chính nên độ tin cậy thấp hơn.")
    if b.get("ly_do_do_tin"):
        out.append(b["ly_do_do_tin"])
    return out


def _cau_hang(b, kq, tp, price):
    """Câu F2 của bậc B khi điểm theo mức rẻ tổng hợp (lô 43d, LUAT-L43D.md mục 5.1 nhánh B, 5.2 nhánh U, 5.3 nhánh lỗ)."""
    nhanh, tph, h = b.get("nhanh") or "B", b.get("thanh_phan") or {}, b.get("hang") or {}
    up = tp / price - 1
    d = kq["diem"] * 100  # điểm giữ Trung lập (±9,99%) in hai chữ số lẻ, không đọc thành ±10,0%
    out = [f"Khuyến nghị {kq['nhan']} với điểm {_dau(d, 2 if kq.get('chan') else 1)}%, độ tin cậy {b.get('do_tin') or 'trung bình'}.",
           f"Giá mục tiêu 12 tháng {_vn(tp)} đồng, tiềm năng tăng giá {_dau(up * 100)}%."]
    if nhanh == "U":
        out.append(f"Giá mục tiêu là trung bình của {TEN_KDP} {_vn(b['gia_tri_kdp'])} đồng và giá hiện tại {_vn(b['gia'])} đồng.")
    else:
        out.append(f"Giá mục tiêu là trung bình của giá trị cơ bản {_vn(b['fa3'])} đồng và mục tiêu kỹ thuật gần nhất {_vn(b['kc1'])} đồng.")
    out.append("Nhãn dựa trên mức rẻ tổng hợp so với các công ty có lãi ngoài rổ 100 mã.")
    ey = tph.get("ey")
    if ey is None:
        out.append("Chưa đủ lợi nhuận 4 quý gần nhất nên mức rẻ tổng hợp tính trên ba yếu tố.")
    elif ey < 0:
        out.append("Công ty lỗ trong 4 quý gần nhất nên E/P âm, thấp hơn mọi mã.")
    else:
        out.append(f"Tỷ suất lợi nhuận trên giá (E/P) {_vn(ey * 100, 1)}%, {_so_ma(h['ey'])}.")
    ct = tph.get("ct") or 0.0
    out.append(f"Tỷ suất cổ tức {_vn(ct * 100, 1)}%, {_so_ma(h['ct'])}." if ct > 0 else "Không trả cổ tức tiền trong 12 tháng qua.")
    tn = tph.get("tn")
    ten = (TEN_KDP[:1].upper() + TEN_KDP[1:]) if nhanh == "U" else "Giá trị cơ bản"
    so = "bằng giá hiện tại" if round(tn * 100, 1) == 0 else f"{'cao' if tn > 0 else 'thấp'} hơn giá hiện tại {_vn(abs(tn) * 100, 1)}%"
    out.append(f"{ten} {so}, mức chênh {_so_ma(h['tn'])}.")
    out.append(_cau_pe(b))
    he = float(b.get("he_so_diem") or he_so_hang())
    out.append(f"Mức rẻ tổng hợp {_vn(b['hang_tb'] * 100, 1)}%, nên điểm = {_vn(he, 1)} × ({_vn(b['hang_tb'] * 100, 1)}% − 50%) = "
               f"{_dau(b['diem_tho'] * 100)}%.")
    if kq.get("chan") == "tang":
        out.append("Điểm vượt ngưỡng tăng nhưng giá mục tiêu không cao hơn giá hiện tại, nên giữ Trung lập.")
    elif kq.get("chan") == "giam":
        out.append("Điểm vượt ngưỡng giảm nhưng giá mục tiêu không thấp hơn giá hiện tại, nên giữ Trung lập.")
    elif kq.get("nhan") == "Trung lập" and abs(up) >= 0.10:
        out.append(f"Tiềm năng tăng giá {'cao' if up > 0 else 'thấp'} nhưng mức rẻ tổng hợp ở mức giữa, nên giữ Trung lập.")
    if nhanh == "U":
        out.append("Chưa có giá trị cơ bản từ mô hình dự phóng nên độ tin cậy thấp." if b.get("fa3") is None else
                   "Chưa đủ lợi nhuận 4 quý gần nhất hoặc P/E hiện tại nên độ tin cậy thấp.")
    elif nhanh == "LO":
        out.append("Công ty lỗ trong 4 quý gần nhất và nằm ngoài rổ 100 mã theo dõi chính nên độ tin cậy thấp.")
    else:
        out.append("Mã nằm ngoài rổ 100 mã theo dõi chính nên độ tin cậy thấp hơn.")
    return out


def cau_bac_c(b):
    """Các câu của bậc C cho F2: "Chưa xếp hạng.", giá tham khảo (chưa kiểm chứng), một câu lý do."""
    out = [f"{NHAN}."]
    if b.get("gia_tham_khao") is not None:
        out.append(f"Giá tham khảo 12 tháng {_vn(b['gia_tham_khao'])} đồng, chưa kiểm chứng.")
    if b.get("cau_ly_do"):
        out.append(b["cau_ly_do"])
    return out


def cau_cach_tinh_c(b):
    """Câu cách tính giá tham khảo của bậc C: "Chưa có giá mục tiêu 12 tháng. Giá tham khảo là trung bình của giá trị cơ bản … đồng và mục
    tiêu kỹ thuật gần nhất (giá hiện tại) … đồng."; None khi không có giá tham khảo."""
    if bo_fa3(b) and b.get("gia_tham_khao") is not None:  # lô 4: không dùng giá trị cơ bản, giá tham khảo = mục tiêu kỹ thuật
        return f"Chưa có giá mục tiêu 12 tháng. Giá tham khảo bằng mục tiêu kỹ thuật {_vn(b['gia_tham_khao'])} đồng."
    if b.get("gia_tham_khao") is None or b.get("gia_tri_tham_khao") is None:
        return "Chưa có giá mục tiêu 12 tháng và giá tham khảo vì chưa có giá trị cơ bản dùng được."
    v = (f"giá trị cơ bản {_vn(b['gia_tri_tham_khao'])} đồng" if b.get("nguon_gia_tri") == "FA3"
         else f"giá trị theo P/B mức giữa 5 năm qua {_vn(b['gia_tri_tham_khao'])} đồng")
    t = (f"biên dưới vùng kháng cự gần nhất {_vn(b['kc1'])} đồng" if b.get("kc1") is not None
         else f"giá hiện tại {_vn(b['gia'])} đồng")
    return f"Chưa có giá mục tiêu 12 tháng. Giá tham khảo là trung bình của {v} và {t}."
