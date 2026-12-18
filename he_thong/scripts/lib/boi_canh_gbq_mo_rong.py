"""boi_canh_gbq_mo_rong — biến của danh mục bối cảnh có nguồn GBQ FIIN mà the_gbq chưa dựng (04/12/2026, PROVISIONAL).

Chủ dự án 03/12/2026: F2 trên nền tảng phải giống bản demo ở máy nhất có thể, "bên platform cũng có lấy data từ fiin nên tối ưu ở đó
luôn". Nền tảng không có FiinX, websearch; khảo sát GBQ FIIN ngày 04/12/2026 (ket-qua-chay/khao-sat-gbq-fiin-0412/BAO-CAO.md) tìm được:
- ANL_V_METRIC_BANK (chỉ số ngân hàng tính từ BCTC FIIN, 30 ngân hàng niêm yết, tới Q3/2026): dư nợ, tiền gửi, nợ xấu, chi phí vốn
  (COF), lợi suất tài sản sinh lãi (YOEA), tỷ trọng cho vay bất động sản. Tổng các ngân hàng niêm yết đại diện cho tín dụng, lãi suất,
  nợ xấu, tín dụng bất động sản toàn hệ thống (không phải số NHNN: nhãn ghi rõ).
- gacc_t13, gacc_t14, gacc_t16 (Hải quan Trung Quốc, tháng, tới 10/2026): giá trị / khối lượng xuất, nhập khẩu của Trung Quốc theo mặt
  hàng = giá bình quân (đại diện cho giá HRC, quặng sắt, than, urê, LNG, cao su, bông, bột giấy, đường, sữa bột, ngô, đậu tương, nhựa,
  vonfram); Trung Quốc nhập khẩu từ Việt Nam theo chương HS (cao su, thủy sản, rau quả).
- MARKET_INDEX (VNINDEX, TOTAL_AMT tỷ đồng): giá trị giao dịch bình quân phiên của HOSE.
- GET_NEWS: tin bản quyền nêu số của biến chưa có chuỗi số (CPI, tín dụng, lãi suất, FDI...), làm dẫn chứng ngưỡng sai dm:<id>.
Biến chỉ vào thẻ khi gắn ngành của mã (the_gbq.lien_ket), để gói lập luận không phình (đầu ra skill_run bị cắt quanh 32 KB).

Mọi số do code tính. Làn: số FIIN, số Hải quan Trung Quốc công bố công khai lưu trong GBQ FIIN và tin GET_NEWS là `ban_quyen` (in ra
khách hàng được, kèm nguồn). Mỗi biến ghi `dai_dien` (đo đúng cái gì, khác định nghĩa của danh mục ở đâu), `ngay_cong_bo` (ngày số có
trên GBQ hoặc kỳ BCTC), `lan`.

Điểm nối (một chỗ): lib/lap_luan_pack._apply gọi bo_sung(res, ...) ngay sau the_gbq.dung. bo_sung không bao giờ ném lỗi: lỗi thì trả res
như cũ kèm res["mo_rong_gbq"]["loi"]. Số GBQ lấy một lần mỗi ngày dữ liệu, lưu <out_dir>/mo_rong_gbq.json (chạy lại đọc tệp, không truy
vấn). RT_FIIN_OFF (kiểm thử ở máy) thì không truy vấn; BC_MR_GBQ_TEP=<thư mục> đọc <khối>.json (dòng như MCP trả) thay GBQ.

Biến → bảng/cột/khoá lọc/đơn vị/nguồn in ra/làn: bảng ánh xạ references/boi-canh/anh-xa-gbq.json (lib/anh_xa_gbq.py, 09/12/2026), mỗi
biến một dòng; code giữ cách tính của từng kiểu (ngan_hang, hq_gia, hq_vn, hq_chenh, thanh_khoan, khoi_ngoai, boi_thuong, chuoi,
bctc_tong). Bảng mới của team Data: thêm một dòng kiểu "chuoi" (cách thêm: docstring của lib/anh_xa_gbq.py), không sửa module này.

Lô 6 (09/12/2026, biến bên ngoài theo ngành): hq_vn đọc cả gacc_t15 (TQ xuất sang VN) và cộng các dòng của một biến (kim ngạch hai chiều
cho logistics, HS 61 + 62 cho dệt may); hq_chenh = hiệu hai giá bình quân cùng tháng, cùng cửa sổ (biên lọc dầu thô của TQ); bctc_tong =
tổng một dòng BCTC FIIN của các mã có số ở cả quý này và cùng quý năm trước (cùng mẫu), lọc theo ngày công bố, quý gần nhất có ít nhất
`so_ma_toi_thieu` mã (dư nợ ký quỹ của công ty chứng khoán, phí bảo hiểm thuần, dư nợ cho vay xây dựng). Bẫy gacc_t13 năm 2025 ghi RMB:
không quy đổi tiền tệ, dòng có `chua_so_cung_ky` ghi "chưa so cùng kỳ".
"""
import concurrent.futures as cf
import datetime as dt
import json
import os
import re
import sys

from lib import anh_xa_gbq as A
from lib.dong_luc import hoat_dong
from lib import boi_canh as B
from lib import the_gbq as G

PHIEN_BAN = "0.1.0-04-12-2026"
TEP = "mo_rong_gbq.json"
TRAN_GIAY = 45          # trần tổng chờ các truy vấn chạy song song (giây); quá thì khối đó vắng kèm lý do
# 04/12/2026 (phiên đẩy): hạ 90 → 45 giây, một lần thử: luồng truy vấn không phải daemon nên tiến trình chờ chúng khi thoát; role_pack
# phải xong trong trần 120 giây của skill_run (cùng ZT-71).
SAI_SO_TOI_DA = 0.02    # sai số làm tròn khối lượng tối đa của giá bình quân (Hải quan TQ làm tròn khối lượng lớn tới 10.000)
NGAY_CONG_BO_HQ = 20    # Hải quan TQ công bố bảng chi tiết khoảng ngày 20 tháng sau: tháng M dùng được từ ngày 20 tháng M+1
CHUOI_THANG = 27        # kiểu chuoi: lấy 27 tháng gần nhất (đủ so cùng kỳ và xu hướng 12 tháng)
DON_VI_PCT = ("%", "pct_nam", "pp")   # kiểu chuoi: đơn vị là tỷ lệ thì so cùng kỳ bằng chênh điểm %
# Tin nêu số cho biến chưa có chuỗi số (khoá dm:<id> của ngưỡng sai): từ khoá tiêu đề theo biến (thêm vào gbq_tin của danh mục).
TU_KHOA_TIN = {"vm.cpi": r"cpi|lạm phát", "dn2.cpi": r"cpi|lạm phát", "vm.tin_dung": r"tín dụng", "vm.tin_dung_xay_dung": r"tín dụng",
               "xd.tin_dung_nganh": r"tín dụng", "vm.pmi": r"\bpmi\b", "vm.ban_le": r"bán lẻ hàng hóa|tổng mức bán lẻ",
               "bl.tong_muc_ban_le": r"bán lẻ hàng hóa|tổng mức bán lẻ", "tp.ban_le": r"bán lẻ hàng hóa|tổng mức bán lẻ",
               "dn2.ban_le": r"bán lẻ hàng hóa|tổng mức bán lẻ", "vm.xuat_khau": r"xuất khẩu", "lg.xuat_nhap_khau": r"xuất nhập khẩu|xuất khẩu",
               "vm.fdi": r"\bfdi\b|vốn đầu tư nước ngoài", "bds.fdi_kcn": r"\bfdi\b|vốn đầu tư nước ngoài",
               "cs.fdi": r"\bfdi\b|vốn đầu tư nước ngoài", "vm.gdp": r"\bgdp\b|tăng trưởng kinh tế", "vm.iip": r"sản xuất công nghiệp|\biip\b",
               "vm.lai_suat_dieu_hanh": r"lãi suất điều hành|tái cấp vốn", "th.tieu_thu_xd_nganh": r"tiêu thụ thép|thép xây dựng",
               "dm.xuat_khau": r"dệt may", "ts.gia_ca_tra_xk": r"cá tra", "tp.gia_heo_hoi": r"giá heo|giá lợn",
               "dn2.gia_heo_hoi": r"giá heo|giá lợn", "bh.doanh_thu_phi": r"phí bảo hiểm", "ck.du_no_margin": r"margin|cho vay ký quỹ",
               "ck.tai_khoan_moi": r"tài khoản chứng khoán", "xd.tieu_thu_xi_mang": r"xi măng", "dien.phu_tai": r"sản lượng điện|phụ tải"}
TIN_NGAY = 60
TIN_MOI_BIEN = 2


# --------------------------------------------------------------------------------------------------- tiện ích
def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x


def _pct(a, b):
    return None if a in (None, 0) or b is None else (b / a - 1) * 100


def _vn(day):
    return dt.date.fromisoformat(day).strftime("%d/%m/%Y")


def _ky_q(y, q):
    return f"Q{q}/{y}"


def _thang_lui(y, m, k):
    i = y * 12 + m - 1 - k
    return i // 12, i % 12 + 1


def nhom_tu_khoa(tu_khoa):
    """[(regex, [biến])] theo thứ tự regex: các biến chung một từ khoá gộp một nhánh của câu tin."""
    g = {}
    for bid, rx in sorted(tu_khoa.items()):
        g.setdefault(rx, []).append(bid)
    return sorted(g.items())


def tach_tin(rows, tu_khoa):
    """Dòng của khối tin (cột bien = từ khoá khớp) thành [(biến, dòng)] cho các biến của `tu_khoa` dùng từ khoá đó."""
    nhom = dict(nhom_tu_khoa(tu_khoa))
    return [(bid, r) for r in rows or [] for bid in nhom.get(str(r.get("bien") or ""), [])]


def nguon_spec_tin(dm, bid):
    """Từ khoá tin của biến: gbq_tin của danh mục, sau đó TU_KHOA_TIN."""
    for b in [x for x in dm.get("vi_mo") or []] + [x for k in (dm.get("nganh") or {}).values() for x in k.get("bien") or []]:
        if b.get("id") == bid:
            for s in b.get("nguon_spec") or []:
                if isinstance(s, dict) and s.get("loai") == "gbq_tin" and s.get("tu_khoa"):
                    return s["tu_khoa"]
    return TU_KHOA_TIN.get(bid)


# --------------------------------------------------------------------------------------------------- câu truy vấn
def recipes(as_of, khoi=None, tu_khoa=None):
    """{khối: SQL} chỉ đọc. `khoi`: tập khối cần (None = tất cả); `tu_khoa`: {biến: regex tiêu đề} cho khối tin. Bảng, cột, khoá lọc, hệ số
    đổi đơn vị lấy từ dòng của bảng ánh xạ (lib/anh_xa_gbq); khối không có dòng nào thì không có câu."""
    y = int(as_of[:4])
    D = f"DATE '{as_of}'"
    out = {}
    d = A.doc()
    ds = A.dong(d=d)
    nh = [r for r in ds if r["kieu"] == "ngan_hang"]
    if nh and (khoi is None or "ngan_hang" in khoi):
        # m: một dòng mỗi ngân hàng, mỗi quý đã kết thúc trước ngày dữ liệu, từ Q3 của hai năm trước. Tỷ lệ cho vay BĐS bằng 0 là ngân hàng
        # không công bố (VCB, CTG, BID): bỏ. w: tỷ lệ bình quân gia quyền mỗi quý (nợ xấu, lợi suất theo dư nợ; chi phí vốn theo tiền gửi).
        # p: tổng cùng mẫu (ngân hàng có số ở cả hai quý) so với Q4 năm trước (từ đầu năm) và cùng quý năm trước. Một dòng mỗi quý.
        v = A.vai_ngan_hang(nh)
        val = nh[0]["cot"]
        codes = {k: v[k] for k in ("loans", "deposits", "npl", "cof", "yoea")}
        cols = ", ".join(f"MAX(IF(METRIC_CODE = '{c}', {val}, NULL)) {k}" for k, c in codes.items())
        m = (f"SELECT TICKER t, YEAR_REPORT y, LENGTH_REPORT q, {cols}, MAX(IF(METRIC_CODE = '{v['re']}' AND {val} > 0, {val}, NULL)) re "
             f"FROM {A.sql_bang(nh[0]['bang'])} WHERE LENGTH_REPORT BETWEEN 1 AND 4 AND YEAR_REPORT * 10 + LENGTH_REPORT >= {(y - 2) * 10 + 3} "
             f"AND DATE_ADD(DATE(YEAR_REPORT, LENGTH_REPORT * 3, 1), INTERVAL 1 MONTH) <= {D} "
             f"AND METRIC_CODE IN ({', '.join(repr(c) for c in list(codes.values()) + [v['re']])}) GROUP BY t, y, q")

        def bq(col, w):
            c = f"{col} IS NOT NULL AND {w} > 0"
            return f"SAFE_DIVIDE(SUM(IF({c}, {col} * {w}, 0)), SUM(IF({c}, {w}, 0))) {col}, COUNTIF({c}) n_{col}"

        def cap(b, col, ten, extra=""):
            c = f"a.{col} > 0 AND {b}.{col} > 0{extra}"
            return f"COUNTIF({c}) n_{ten}, SUM(IF({c}, a.{col}, 0)) {ten}1, SUM(IF({c}, {b}.{col}, 0)) {ten}0"
        c_re = "a.re > 0 AND bq.re > 0 AND a.loans > 0 AND bq.loans > 0"
        out["ngan_hang"] = (f"WITH m AS ({m}), w AS (SELECT y, q, COUNTIF(loans > 0) n, {bq('npl', v['w']['npl'])}, {bq('cof', v['w']['cof'])}, "
                            f"{bq('yoea', v['w']['yoea'])} FROM m GROUP BY y, q), "
                            f"p AS (SELECT a.y, a.q, {cap('b4', 'loans', 'ytd')}, {cap('b4', 'deposits', 'gui')}, {cap('bq', 'loans', 'yoy')}, "
                            f"COUNTIF({c_re}) n_bds, SUM(IF({c_re}, a.re * a.loans, 0)) bds1, SUM(IF({c_re}, bq.re * bq.loans, 0)) bds0, "
                            f"SUM(IF({c_re}, a.loans, 0)) bds_du_no FROM m a LEFT JOIN m b4 ON b4.t = a.t AND b4.y = a.y - 1 AND b4.q = 4 "
                            f"LEFT JOIN m bq ON bq.t = a.t AND bq.y = a.y - 1 AND bq.q = a.q GROUP BY a.y, a.q) "
                            f"SELECT * FROM w JOIN p USING (y, q) ORDER BY y, q")
    gia = [r for r in ds if r["kieu"] == "hq_gia"]
    vn = [r for r in ds if r["kieu"] == "hq_vn"]
    chenh = [r for r in ds if r["kieu"] == "hq_chenh"]
    if (gia or vn or chenh) and (khoi is None or "hai_quan" in khoi):
        # Tháng M chỉ dùng khi đã qua ngày 20 tháng M+1 (Hải quan TQ công bố bảng chi tiết khoảng ngày 20); 27 tháng gần nhất.
        # Một dòng mỗi mặt hàng (chương HS): tháng gần nhất (i = năm × 12 + tháng − 1), các cửa sổ tháng, 3 tháng, từ đầu năm của kỳ này và
        # cùng kỳ năm trước; e = sai số làm tròn khối lượng; xu = mốc 0, 3, 6, 9,
        # 12 tháng trước (i|khối lượng|giá trị). Cột b = nhãn bảng (khoa của dòng ánh xạ: t13 TQ xuất khẩu, t14 TQ nhập khẩu, t16 TQ nhập từ VN).
        moc = (f"DATE_ADD(DATE_ADD(DATE(year, month, 1), INTERVAL 1 MONTH), INTERVAL {NGAY_CONG_BO_HQ - 1} DAY) <= {D} "
               f"AND DATE(year, month, 1) > DATE_SUB({D}, INTERVAL 27 MONTH)")
        # Mặt hàng của hq_gia và hai phần của hq_chenh (lô 6) cùng nhánh của bảng t13, t14.
        pg = [(r["khoa"], r["bang"], r["ma"]) for r in gia] + [(k, b, m) for r in chenh for k, b, m, _ in A.phan_chenh(r)]
        bang = {k: b for k, b, _ in pg}
        hang = {b: sorted({m for k, _, m in pg if k == b}) for b in sorted(bang)}
        # Bẫy dữ liệu (kiểm 04/12/2026): gacc_t13 năm 2025 ghi giá trị bằng RMB (2024, 2026 bằng USD) nên chỉ nhận value_unit 'US$' (giá trị
        # khác đơn vị thành NULL: cửa sổ thiếu số thì không so cùng kỳ); t13 có dòng trùng (mặt hàng, tháng): giữ dòng cập nhật sau cùng, ưu
        # tiên US$. insert_time, update_time là ngày nạp vào GBQ (cả bảng nạp lại 03/12/2026), không phải ngày Hải quan TQ công bố.
        cn = "FORMAT_TIMESTAMP('%F', COALESCE(update_time, insert_time)) cap_nhat"
        usd = "value_unit = 'US$'"
        parts = [f"SELECT '{b}' b, commodity k, year * 12 + month - 1 i, quantity_unit dv, quantity qty, IF({usd}, value, NULL) val, "
                 f"ytd_quantity yqty, IF({usd}, ytd_value, NULL) yval, {cn} FROM {A.sql_bang(bang[b])} WHERE commodity IN ({', '.join(repr(k) for k in hang[b])}) "
                 f"AND {moc} QUALIFY ROW_NUMBER() OVER (PARTITION BY commodity, year, month ORDER BY IF({usd}, 0, 1), update_time DESC, insert_time DESC) = 1"
                 for b in hang]
        for kv in dict.fromkeys(r["khoa"] for r in vn):   # một nhánh mỗi bảng (t16 TQ nhập từ VN; t15 TQ xuất sang VN, lô 6)
            rv = [r for r in vn if r["khoa"] == kv]
            parts.append(f"SELECT '{kv}' b, hs_section_division k, year * 12 + month - 1 i, CAST(NULL AS STRING) dv, CAST(NULL AS NUMERIC) qty, "
                         f"IF({usd}, value, NULL) val, CAST(NULL AS NUMERIC) yqty, IF({usd}, ytd_value, NULL) yval, {cn} "
                         f"FROM {A.sql_bang(rv[0]['bang'])} WHERE {rv[0]['loc']} AND hs_section_division IN "
                         f"({', '.join(repr(c) for c in dict.fromkeys(r['ma'] for r in rv))}) AND {moc} QUALIFY ROW_NUMBER() OVER (PARTITION BY hs_section_division, year, month "
                         f"ORDER BY IF({usd}, 0, 1), update_time DESC, insert_time DESC) = 1")
        # Hải quan TQ ghi khối lượng theo vạn tấn (10.000 tấn): số tròn 10.000 sai số ±5.000 (sữa bột 40.000 tấn: ±12,5%).
        e = "CASE WHEN MOD(CAST(qty AS INT64), 10000) = 0 THEN 5000 WHEN MOD(CAST(qty AS INT64), 1000) = 0 THEN 500 ELSE 0.5 END"
        win = {"m1": "lui = 0", "m1p": "lui = 12", "m3": "lui BETWEEN 0 AND 2", "m3p": "lui BETWEEN 12 AND 14"}
        ok = "qty > 0 AND val IS NOT NULL"
        cols = ", ".join(f"SUM(IF({c} AND {ok}, qty, NULL)) q_{w}, SUM(IF({c} AND {ok}, val, NULL)) v_{w}, "
                         f"COUNTIF({c} AND {ok}) n_{w}, SUM(IF({c} AND {ok}, e, NULL)) e_{w}, SUM(IF({c}, val, NULL)) gt_{w}, "
                         f"COUNTIF({c} AND val IS NOT NULL) ngt_{w}"
                         for w, c in win.items())
        out["hai_quan"] = (f"WITH s AS ({' UNION ALL '.join(parts)}), l AS (SELECT b, k, MAX(i) i FROM s GROUP BY b, k), "
                           f"x AS (SELECT s.*, l.i - s.i lui, IF(qty > 0, {e}, NULL) e FROM s JOIN l USING (b, k)) "
                           f"SELECT b, k, MAX(IF(lui = 0, i, NULL)) i, ANY_VALUE(IF(lui = 0, dv, NULL)) dv, MAX(IF(lui = 0, cap_nhat, NULL)) cap_nhat, "
                           f"{cols}, MAX(IF(lui = 0, yqty, NULL)) yq, MAX(IF(lui = 0, yval, NULL)) yv, MAX(IF(lui = 12, yqty, NULL)) yqp, "
                           f"MAX(IF(lui = 12, yval, NULL)) yvp, STRING_AGG(IF(lui IN (0, 3, 6, 9, 12), FORMAT('%d|%s|%s', i, "
                           f"IFNULL(CAST(qty AS STRING), ''), IFNULL(CAST(val AS STRING), '')), NULL), ';' ORDER BY i) xu FROM x GROUP BY b, k ORDER BY b, k")
    tk = [r for r in ds if r["kieu"] == "thanh_khoan"]
    if tk and (khoi is None or "thanh_khoan" in khoi):
        r = tk[0]
        nd, c = r["cot_ngay"], r["cot"]
        out["thanh_khoan"] = (f"SELECT IF({nd} > DATE_SUB({D}, INTERVAL 3 MONTH), 'hien_tai', 'cung_ky') w, COUNT(*) phien, "
                              f"AVG({c}){A.nhan_sql(r.get('he_so'))} gtgd, FORMAT_DATE('%F', MAX({nd})) ngay FROM {A.sql_bang(r['bang'])} WHERE {r['loc']} "
                              f"AND {c} > 0 AND ({nd} BETWEEN DATE_ADD(DATE_SUB({D}, INTERVAL 3 MONTH), INTERVAL 1 DAY) AND {D} "
                              f"OR {nd} BETWEEN DATE_ADD(DATE_SUB({D}, INTERVAL 15 MONTH), INTERVAL 1 DAY) AND DATE_SUB({D}, INTERVAL 12 MONTH)) "
                              f"GROUP BY w")
    kn = [r for r in ds if r["kieu"] == "khoi_ngoai"]
    if kn and (khoi is None or "khoi_ngoai" in khoi):
        # Tổng mua ròng của khối ngoại trên mọi mã 3 ký tự, 3 tháng tới ngày dữ liệu (đơn vị STOCK_PRICE: nghìn đồng; he_so 1e-6 ra tỷ đồng).
        r = kn[0]
        nd = r["cot_ngay"]
        out["khoi_ngoai"] = (f"SELECT ROUND(SUM({r['cot']}){A.nhan_sql(r.get('he_so'))}, 1) kn3_bn, "
                             f"COUNT(DISTINCT {nd}) phien, FORMAT_DATE('%F', MAX({nd})) ngay FROM {A.sql_bang(r['bang'])} "
                             f"WHERE {r['loc']} AND {nd} > DATE_SUB({D}, INTERVAL 3 MONTH) AND {nd} <= {D}")
    bt = [r for r in ds if r["kieu"] == "boi_thuong"]
    if bt and (khoi is None or "boi_thuong" in khoi):
        # Mỗi quý đã kết thúc trước ngày dữ liệu (từ năm trước): tổng chi bồi thường (tử của `cot`, ISI111, âm) chia phí bảo hiểm thuần (mẫu,
        # ISI105) của các doanh nghiệp có cả hai số; n = số doanh nghiệp.
        tu, mau = bt[0]["cot"].split(" / ")
        out["boi_thuong"] = (f"SELECT y, q, COUNT(*) n, SUM(-bt) bt, SUM(phi) phi FROM (SELECT TICKER t, YEAR_REPORT y, LENGTH_REPORT q, "
                             f"MAX({tu}) bt, MAX({mau}) phi FROM {A.sql_bang(bt[0]['bang'])} WHERE LENGTH_REPORT BETWEEN 1 AND 4 AND YEAR_REPORT >= {y - 1} "
                             f"AND DATE_ADD(DATE(YEAR_REPORT, LENGTH_REPORT * 3, 1), INTERVAL 1 MONTH) <= {D} AND {mau} > 0 AND {tu} < 0 "
                             f"GROUP BY t, y, q) GROUP BY y, q ORDER BY y, q")
    ch = [r for r in ds if r["kieu"] == "chuoi"]
    if ch and (khoi is None or "chuoi" in khoi):
        # Bảng mới (kiểu chuoi): mọi dòng một câu, một nhánh mỗi biến; kỳ có trên GBQ trước ngày dữ liệu (ngày của kỳ + tre_ngay), 27 tháng,
        # giữ quan sát cuối mỗi tháng (chuỗi ngày, tuần).
        parts = []
        for r in ch:
            nd = f"DATE({r['cot_ngay']})"
            tre = int(r.get("tre_ngay") or 0)
            loc = f"({r['loc']}) AND " if r.get("loc") else ""
            parts.append(f"SELECT '{r['id']}' bien, {nd} d, CAST({r['cot']} AS FLOAT64){A.nhan_sql(r.get('he_so'))} v FROM {A.sql_bang(r['bang'])} "
                         f"WHERE {loc}{nd} <= {f'DATE_SUB({D}, INTERVAL {tre} DAY)' if tre else D} "
                         f"AND {nd} > DATE_SUB({D}, INTERVAL {CHUOI_THANG} MONTH)")
        out["chuoi"] = (f"WITH s AS ({' UNION ALL '.join(parts)}) SELECT bien, FORMAT_DATE('%F', d) ngay, v FROM s WHERE v IS NOT NULL "
                        f"QUALIFY ROW_NUMBER() OVER (PARTITION BY bien, FORMAT_DATE('%Y-%m', d) ORDER BY d DESC) = 1 ORDER BY bien, ngay")
    bt2 = [r for r in ds if r["kieu"] == "bctc_tong"]
    if bt2 and (khoi is None or "bctc_tong" in khoi):
        # Lô 6: mỗi nguồn (dòng gốc; dòng `giong` dùng chung) một CTE: một dòng mỗi mã, mỗi quý (1–4) từ hai năm trước, chỉ bản đã công bố
        # trước ngày dữ liệu (cot_ngay), bản cập nhật sau cùng (cot_cap_nhat); giá trị dương. Mỗi quý: tổng của các mã có số ở cả quý này và
        # cùng quý năm trước (cùng mẫu), n = số mã. Đơn vị của bảng (đồng) giữ nguyên; code đổi ra tỷ đồng.
        nguon = {}
        for r in bt2:
            nguon.setdefault(r.get("giong") or r["id"], r)
        ctes, sels = [], []
        for j, (key, r) in enumerate(nguon.items()):
            ctes.append(f"x{j} AS (SELECT TICKER t, YEAR_REPORT y, LENGTH_REPORT q, CAST({r['cot']} AS FLOAT64) v FROM {A.sql_bang(r['bang'])} "
                        f"WHERE ({r['loc']}) AND {r['cot']} > 0 AND LENGTH_REPORT BETWEEN 1 AND 4 AND YEAR_REPORT >= {y - 2} "
                        f"AND DATE({r['cot_ngay']}) <= {D} QUALIFY ROW_NUMBER() OVER (PARTITION BY TICKER, YEAR_REPORT, LENGTH_REPORT "
                        f"ORDER BY {r['cot_cap_nhat']} DESC) = 1)")
            sels.append(f"SELECT '{key}' bien, a.y, a.q, COUNT(*) n, SUM(a.v) tong1, SUM(b.v) tong0 FROM x{j} a JOIN x{j} b "
                        f"ON a.t = b.t AND b.y = a.y - 1 AND b.q = a.q GROUP BY a.y, a.q")
        out["bctc_tong"] = f"WITH {', '.join(ctes)} {' UNION ALL '.join(sels)} ORDER BY bien, y, q"
    if (khoi is None or "tin" in khoi) and tu_khoa:
        # Một nhánh mỗi từ khoá; cột bien trả chính từ khoá, nhiều biến chung từ khoá nhận cùng tin (tach_tin).
        case = " ".join(f"WHEN REGEXP_CONTAINS(LOWER(NEWS_TITLE), r'{rx}') THEN r'{rx}'" for rx, _ in nhom_tu_khoa(tu_khoa))
        out["tin"] = (f"SELECT bien, id, ngay, source, title FROM (SELECT CASE {case} END bien, CAST(NEWS_ID AS STRING) id, "
                      f"FORMAT_DATE('%F', DATE(PUBLIC_DATE)) ngay, NEWS_SOURCE source, NEWS_TITLE title, PUBLIC_DATE p FROM "
                      f"{A.sql_bang(A.nguon_the(d)['tin']['bang'])} "
                      f"WHERE STATUS = 1 AND TICKER IS NULL AND DATE(PUBLIC_DATE) <= {D} AND DATE(PUBLIC_DATE) > DATE_SUB({D}, INTERVAL {TIN_NGAY} DAY) "
                      f"AND REGEXP_CONTAINS(NEWS_TITLE, r'[0-9]')) WHERE bien IS NOT NULL "
                      f"QUALIFY ROW_NUMBER() OVER (PARTITION BY bien ORDER BY p DESC, id DESC) <= {TIN_MOI_BIEN}")
    return out


# --------------------------------------------------------------------------------------------------- tính từ dòng
def ngan_hang(rows, he_so=None):
    """Chỉ số tổng các ngân hàng niêm yết ở quý gần nhất đủ mẫu (số ngân hàng có dư nợ ≥ 80% số lớn nhất của các quý), từ các dòng mỗi
    quý của khối ngan_hang: {tin_dung, cof, yoea, npl, bds} mỗi mục {gia_tri, ky, so_nh, don_vi, ten, them: [(khoá, nhãn, số, đơn vị,
    kỳ)], xu_huong, dai_dien}. `he_so`: {khoá: hệ số} đổi tỷ lệ của bảng ra % cho cof, yoea, npl (mặc định: he_so của dòng ánh xạ)."""
    hs = he_so or {r["khoa"]: r.get("he_so") for r in A.dong("ngan_hang")}
    q = {(int(_f(r["y"])), int(_f(r["q"]))): r for r in rows or []}
    n = {k: int(_f(r.get("n")) or 0) for k, r in q.items()}
    if not n or not max(n.values()):
        return {}
    L = sorted(k for k in q if n[k] >= 0.8 * max(n.values()))[-1]
    y, k = L
    r, r0 = q[L], q.get((y - 1, k)) or {}
    KY, KY0, Q4 = _ky_q(y, k), _ky_q(y - 1, k), f"Q4/{y - 1}"

    def g(ten):
        return _pct(_f(r.get(f"{ten}0")), _f(r.get(f"{ten}1"))), int(_f(r.get(f"n_{ten}")) or 0)

    out = {}
    tg_ytd, n1 = g("ytd")
    tg_yoy, n2 = g("yoy")
    gui_ytd, n3 = g("gui")
    if tg_ytd is not None and n1:
        out["tin_dung"] = {"gia_tri": tg_ytd, "ky": KY, "so_nh": n1, "don_vi": "%",
                           "ten": f"Dư nợ cho vay khách hàng tăng từ đầu năm, tổng {n1} ngân hàng niêm yết ({KY} so với {Q4})",
                           "them": [("yoy", f"Dư nợ cho vay khách hàng tăng so với cùng kỳ, tổng {n2} ngân hàng niêm yết ({KY} so với {KY0})",
                                     tg_yoy, "%", f"{KY} so với {KY0}"),
                                    ("tien_gui_ytd", f"Tiền gửi khách hàng tăng từ đầu năm, tổng {n3} ngân hàng niêm yết ({KY} so với {Q4})",
                                     gui_ytd, "%", f"{KY} so với {Q4}")],
                           "xu_huong": [], "dai_dien": "tổng các ngân hàng niêm yết trên BCTC (không phải số tín dụng toàn hệ thống của NHNN)"}
    for key, ten, dd in (("cof", "Chi phí vốn bình quân", "chi phí vốn (lãi phải trả / nợ chịu lãi) của ngân hàng niêm yết, bình quân theo "
                          "tiền gửi; không phải lãi suất huy động niêm yết kỳ hạn 12 tháng"),
                         ("yoea", "Lợi suất tài sản sinh lãi bình quân", "lợi suất tài sản sinh lãi của ngân hàng niêm yết, bình quân theo "
                          "dư nợ; không phải lãi suất cho vay niêm yết"),
                         ("npl", "Tỷ lệ nợ xấu (nhóm 3–5) bình quân", "nợ xấu nội bảng của ngân hàng niêm yết, bình quân theo dư nợ; không "
                          "phải số toàn hệ thống của NHNN")):
        v, v0, nn, h = _f(r.get(key)), _f(r0.get(key)), int(_f(r.get(f"n_{key}")) or 0), float(hs.get(key) or 1)
        if v is None or not nn:
            continue
        xu = [{"ky": _ky_q(*kk), "gia_tri": round(_f(q[kk][key]) * h, 4)} for kk in sorted(q) if kk <= L and _f(q[kk].get(key)) is not None][-5:]
        out[key] = {"gia_tri": v * h, "ky": KY, "so_nh": nn, "don_vi": "%" if key == "npl" else "%/năm",
                    "ten": f"{ten}, {nn} ngân hàng niêm yết ({KY})", "xu_huong": xu, "dai_dien": dd,
                    "them": [("thay_doi", f"{ten}, thay đổi {KY} so với {KY0} (điểm %)", None if v0 is None else (v - v0) * h, "pp",
                              f"{KY} so với {KY0}")]}
    b1, b0, du_no, nb = _f(r.get("bds1")), _f(r.get("bds0")), _f(r.get("bds_du_no")), int(_f(r.get("n_bds")) or 0)
    if nb and b0:
        thieu = hoat_dong()["thieu_ty_le_bds"].get(KY, [])
        pham_vi = f" ({', '.join(thieu)} không công bố)" if thieu else ""
        out["bds"] = {"gia_tri": _pct(b0, b1), "ky": KY, "so_nh": nb, "don_vi": "%",
                      "ten": f"Dư nợ cho vay bất động sản tăng so với cùng kỳ, tổng {nb} ngân hàng niêm yết có công bố ({KY} so với {KY0})",
                      "them": [("ty_trong", f"Tỷ trọng cho vay bất động sản trên dư nợ, {nb} ngân hàng niêm yết có công bố ({KY})",
                                b1 / du_no * 100 if du_no else None, "%", KY),
                               ("ty_dong", f"Dư nợ cho vay bất động sản, {nb} ngân hàng niêm yết có công bố ({KY})", b1 / 1e9, "bn_vnd", KY)],
                      "xu_huong": [], "dai_dien": "dư nợ bất động sản (tỷ lệ cho vay BĐS × dư nợ) của các ngân hàng niêm yết có công bố tỷ lệ"
                                                  f"{pham_vi}; không phải số NHNN"}
    return out


def _sai_so(qty):
    """Sai số làm tròn tuyệt đối của khối lượng: số tròn 10.000 thì ±5.000 (Hải quan TQ ghi theo vạn tấn), tròn 1.000 thì ±500 (như cột e
    của SQL)."""
    if not qty:
        return None
    if qty % 10000 == 0:
        return 5000
    if qty % 1000 == 0:
        return 500
    return 0.5


def _thang(i):
    i = int(_f(i))
    return i // 12, i % 12 + 1


def _dong(rows, bang, hang):
    return next((r for r in rows or [] if r.get("b") == bang and r.get("k") == hang and r.get("i") is not None), None)


def _gia_cua_so(r, kieu):
    """Giá bình quân của dòng `r` (khối hai_quan) ở một cửa sổ (thang, 3thang, ytd) khi đủ tháng và sai số làm tròn khối lượng ≤ 2%:
    {gia_tri, ky, cua_so, yoy, sai_so, ky_cung_ky, gia_cung_ky}; không đạt thì None. gia_cung_ky None khi cùng kỳ thiếu số (giá trị
    không phải US$: gacc_t13 năm 2025 ghi RMB)."""
    y, m = _thang(r["i"])
    y3, m3 = _thang(int(_f(r["i"])) - 2)
    c = {"thang": (f"{m:02d}/{y}", f"{m:02d}/{y - 1}", "m1", 1), "3thang": (f"{m3:02d}/{y3}–{m:02d}/{y}", f"{m3:02d}/{y3 - 1}–{m:02d}/{y - 1}", "m3", 3)}
    if kieu == "ytd":
        qa, va, qb, vb = (_f(r.get(x)) for x in ("yq", "yv", "yqp", "yvp"))
        ea = _sai_so(qa)
        ky, ky0, ok, okp = f"01–{m:02d}/{y}", f"01–{m:02d}/{y - 1}", bool(qa and va is not None), bool(qb and vb is not None)
    else:
        ky, ky0, w, so = c[kieu]
        qa, va, qb, vb = (_f(r.get(f"{x}_{w}{p}")) for p, x in (("", "q"), ("", "v"), ("p", "q"), ("p", "v")))
        ea = _f(r.get(f"e_{w}"))
        ok = bool(qa and va is not None and int(_f(r.get(f"n_{w}")) or 0) == so)
        okp = bool(qb and vb is not None and int(_f(r.get(f"n_{w}p")) or 0) == so)
    if not ok or ea is None or ea / qa > SAI_SO_TOI_DA:
        return None
    return {"gia_tri": va / qa, "ky": ky, "cua_so": kieu, "yoy": _pct(vb / qb, va / qa) if okp else None, "sai_so": ea / qa,
            "ky_cung_ky": ky0, "gia_cung_ky": vb / qb if okp else None}


def _xu_gia(r):
    """{i tháng: giá bình quân} của các mốc xu hướng (0, 3, 6, 9, 12 tháng trước) có sai số làm tròn ≤ 5%."""
    out = {}
    for p in str(r.get("xu") or "").split(";"):
        parts = p.split("|")
        if len(parts) == 3 and _f(parts[1]) and _f(parts[2]) is not None and (_sai_so(_f(parts[1])) or 0) / _f(parts[1]) <= 0.05:
            out[int(_f(parts[0]))] = _f(parts[2]) / _f(parts[1])
    return out


def gia_binh_quan(rows, bang, hang):
    """Giá bình quân (USD/đơn vị khối lượng) của một mặt hàng từ dòng của khối hai_quan: tháng gần nhất khi sai số làm tròn ≤ 2%, không thì
    3 tháng, không thì từ đầu năm. {gia_tri, ky, cua_so, yoy, sai_so, ky_cung_ky, xu_huong, cap_nhat, dv} hoặc None."""
    r = _dong(rows, bang, hang)
    if not r:
        return None
    for kieu in ("thang", "3thang", "ytd"):
        g = _gia_cua_so(r, kieu)
        if not g:
            continue
        xu = []
        for i, v in _xu_gia(r).items():
            yy, mm = _thang(i)
            xu.append({"ky": f"{mm:02d}/{yy}", "gia_tri": round(v, 2)})
        g.pop("gia_cung_ky")
        return dict(g, xu_huong=xu, cap_nhat=r.get("cap_nhat"), dv=r.get("dv"))
    return None


def chenh_gia(rows, phan):
    """Kiểu hq_chenh (lô 6): hiệu hai giá bình quân (phần đầu trừ phần sau; `phan` = anh_xa_gbq.phan_chenh) cùng tháng gần nhất, cùng
    cửa sổ (tháng, 3 tháng, từ đầu năm: cửa sổ đầu tiên mà cả hai phần đạt sai số làm tròn). {gia_tri, ky, cua_so, sai_so, thanh_phan:
    [giá phần đầu, giá phần sau], thay_doi (hiệu so với hiệu cùng kỳ, cùng đơn vị; None khi cùng kỳ thiếu số), ky_cung_ky, xu_huong,
    cap_nhat, dv} hoặc None (thiếu một phần, tháng gần nhất của hai phần khác nhau, khác đơn vị khối lượng)."""
    if len(phan) != 2:
        return None
    ra, rb = (_dong(rows, k, m) for k, _, m, _ in phan)
    if not ra or not rb or int(_f(ra["i"])) != int(_f(rb["i"])) or ra.get("dv") != rb.get("dv"):
        return None
    for kieu in ("thang", "3thang", "ytd"):
        a, b = _gia_cua_so(ra, kieu), _gia_cua_so(rb, kieu)
        if not a or not b:
            continue
        xa, xb = _xu_gia(ra), _xu_gia(rb)
        xu = [{"ky": f"{_thang(i)[1]:02d}/{_thang(i)[0]}", "gia_tri": round(xa[i] - xb[i], 2)} for i in sorted(xa) if i in xb]
        co0 = a["gia_cung_ky"] is not None and b["gia_cung_ky"] is not None
        cap = [x for x in (ra.get("cap_nhat"), rb.get("cap_nhat")) if x]
        return {"gia_tri": a["gia_tri"] - b["gia_tri"], "ky": a["ky"], "cua_so": kieu, "sai_so": max(a["sai_so"], b["sai_so"]),
                "thanh_phan": [a["gia_tri"], b["gia_tri"]], "ky_cung_ky": a["ky_cung_ky"],
                "thay_doi": (a["gia_tri"] - b["gia_tri"]) - (a["gia_cung_ky"] - b["gia_cung_ky"]) if co0 else None,
                "xu_huong": xu, "cap_nhat": max(cap) if cap else None, "dv": ra.get("dv")}
    return None


def nhap_tu_vn(rows, chuong, bang="t16"):
    """Hải quan TQ theo chương HS với Việt Nam, từ dòng của khối hai_quan (`bang`: t16 TQ nhập từ VN, t15 TQ xuất sang VN): {gia_tri: %
    lũy kế so cùng kỳ, ky, luy_ke, luy_ke_cung_ky (triệu USD), thang_yoy, thang_ky, thang, thang_cung_ky (triệu USD), i, cap_nhat,
    xu_huong (giá trị tháng, triệu USD)}."""
    r = _dong(rows, bang, chuong)
    if not r or _f(r.get("yv")) is None:
        return None
    y, m = _thang(r["i"])
    xu = []
    for p in str(r.get("xu") or "").split(";"):
        parts = p.split("|")
        if len(parts) == 3 and _f(parts[2]) is not None:
            yy, mm = _thang(parts[0])
            xu.append({"ky": f"{mm:02d}/{yy}", "gia_tri": round(_f(parts[2]) / 1e6, 1)})
    thang_ok = int(_f(r.get("ngt_m1p")) or 0) == 1
    return {"gia_tri": _pct(_f(r.get("yvp")), _f(r["yv"])), "ky": f"01–{m:02d}/{y}", "luy_ke": _f(r["yv"]) / 1e6,
            "thang_yoy": _pct(_f(r.get("gt_m1p")), _f(r.get("gt_m1"))) if thang_ok else None, "thang_ky": f"{m:02d}/{y}", "cap_nhat": r.get("cap_nhat"), "xu_huong": xu,
            "luy_ke_cung_ky": _f(r["yvp"]) / 1e6 if _f(r.get("yvp")) is not None else None, "i": int(_f(r["i"])),
            "thang": _f(r["gt_m1"]) / 1e6 if _f(r.get("gt_m1")) is not None else None,
            "thang_cung_ky": _f(r["gt_m1p"]) / 1e6 if thang_ok and _f(r.get("gt_m1p")) is not None else None}


def bctc_tong(rows, dong):
    """Kiểu bctc_tong (lô 6): từ dòng {bien, y, q, n, tong1, tong0} của khối bctc_tong (tổng cùng mẫu mỗi quý, đơn vị đồng), cho biến của
    `dong` (dòng ánh xạ; dòng `giong` đọc nhánh của dòng gốc): quý gần nhất có ít nhất `so_ma_toi_thieu` mã cùng mẫu. {gia_tri: % so cùng
    kỳ, ky, ky_cung_ky, so_ma, tong, tong_cung_ky (tỷ đồng), xu_huong (% so cùng kỳ các quý đủ mẫu, tối đa 5)} hoặc None."""
    key = dong.get("giong") or dong["id"]
    toi_thieu = int(dong["so_ma_toi_thieu"])
    q = {}
    for r in rows or []:
        if r.get("bien") == key and _f(r.get("tong0")) and _f(r.get("tong1")) is not None and int(_f(r.get("n")) or 0) >= toi_thieu:
            q[(int(_f(r["y"])), int(_f(r["q"])))] = r
    if not q:
        return None
    k = max(q)
    r = q[k]
    t1, t0 = _f(r["tong1"]), _f(r["tong0"])
    return {"gia_tri": _pct(t0, t1), "ky": _ky_q(*k), "ky_cung_ky": _ky_q(k[0] - 1, k[1]), "so_ma": int(_f(r["n"])), "tong": t1 / 1e9,
            "tong_cung_ky": t0 / 1e9,
            "xu_huong": [{"ky": _ky_q(*kk), "gia_tri": round(_pct(_f(q[kk]["tong0"]), _f(q[kk]["tong1"])), 2)} for kk in sorted(q)][-5:]}


def thanh_khoan(rows):
    d = {r["w"]: r for r in rows or []}
    now, old = _f((d.get("hien_tai") or {}).get("gtgd")), _f((d.get("cung_ky") or {}).get("gtgd"))
    if now is None:
        return None
    return {"gia_tri": now, "yoy": _pct(old, now), "ngay": (d.get("hien_tai") or {}).get("ngay"), "phien": (d.get("hien_tai") or {}).get("phien")}


def khoi_ngoai(rows):
    r = (rows or [{}])[0]
    v = _f(r.get("kn3_bn"))
    return None if v is None else {"gia_tri": v, "ngay": r.get("ngay"), "phien": r.get("phien")}


def boi_thuong(rows, he_so=None):
    """Tỷ lệ bồi thường (%) của quý gần nhất đủ mẫu (số doanh nghiệp ≥ 80% số lớn nhất của các quý) và cùng quý năm trước. `he_so`: đổi
    tỷ số chi bồi thường / phí ra % (mặc định: he_so của dòng ánh xạ)."""
    h = float(he_so if he_so is not None else next((r.get("he_so") for r in A.dong("boi_thuong")), None) or 1)
    q = {(int(_f(r["y"])), int(_f(r["q"]))): r for r in rows or [] if _f(r.get("phi"))}
    if not q:
        return None
    nmax = max(int(_f(r.get("n")) or 0) for r in q.values())
    du = [k for k, r in q.items() if (_f(r.get("n")) or 0) >= 0.8 * nmax]
    if not du:
        return None
    k = max(du)
    tl = lambda kk: (_f(q[kk]["bt"]) / _f(q[kk]["phi"]) * h) if kk in q else None
    return {"gia_tri": tl(k), "ky": _ky_q(*k), "so_dn": int(_f(q[k].get("n"))), "cung_ky": tl((k[0] - 1, k[1])),
            "ky_cung_ky": _ky_q(k[0] - 1, k[1])}


def _ky_chuoi(day, tan_suat):
    d = dt.date.fromisoformat(day)
    return {"tháng": f"{d.month:02d}/{d.year}", "quý": _ky_q(d.year, (d.month - 1) // 3 + 1), "năm": str(d.year)}.get(tan_suat,
                                                                                                             d.strftime("%d/%m/%Y"))


def chuoi(rows, dong, as_of):
    """Kiểu chuoi (bảng mới của team Data): từ dòng {bien, ngay, v} của khối chuoi (SQL giữ quan sát cuối mỗi tháng), cho biến của `dong`
    (dòng ánh xạ): kỳ gần nhất, cùng kỳ năm trước (quan sát của cùng tháng năm trước), chênh (điểm % khi đơn vị là tỷ lệ, không thì %), xu
    hướng 12 tháng (mỗi 3 tháng), ngày số có trên GBQ (ngày của kỳ + tre_ngay, không sau ngày dữ liệu). Không có số thì None."""
    s = sorted((r["ngay"], _f(r.get("v"))) for r in rows or [] if r.get("bien") == dong["id"] and _f(r.get("v")) is not None and r.get("ngay"))
    if not s:
        return None
    ngay, v = s[-1]
    cu = [x for x in s if x[0][:7] == f"{int(ngay[:4]) - 1}{ngay[4:7]}"]
    v0, ts = (cu[-1][1] if cu else None), dong["tan_suat"]
    pct = dong["don_vi"] in DON_VI_PCT
    chenh = pct or dong.get("so_cung_ky") == "chenh"   # lô 6: chỉ số dị thường (ONI) so cùng kỳ bằng hiệu cùng đơn vị
    cong_bo = min((dt.date.fromisoformat(ngay) + dt.timedelta(days=int(dong.get("tre_ngay") or 0))).isoformat(), as_of)
    return {"gia_tri": v, "ky": _ky_chuoi(ngay, ts), "ky_cung_ky": _ky_chuoi(cu[-1][0], ts) if cu else None, "pct": pct, "chenh": chenh,
            "thay_doi": None if v0 is None else (v - v0 if chenh else _pct(v0, v)), "ngay": cong_bo,
            "xu_huong": [{"ky": _ky_chuoi(x[0], ts), "gia_tri": round(x[1], 4)} for x in s[-13:][::3]]}


# --------------------------------------------------------------------------------------------------- lấy số
def _doc_tep(tep):
    if tep and os.path.exists(tep):
        with open(tep, encoding="utf-8") as f:
            return json.load(f)
    return None


def lay(as_of, khoi, tu_khoa=None, out_dir=None, query=None):
    """{khối: dòng | {"error": lý do}} của các khối cần; đọc <out_dir>/mo_rong_gbq.json nếu đã có cùng ngày dữ liệu, đủ khối và câu SQL
    của mỗi khối trùng câu hiện tại (lô 6: bảng ánh xạ thêm dòng thì khối đã lưu bằng câu cũ, như hai_quan thiếu HS 61, 62, phải truy vấn
    lại, không dùng tệp cũ)."""
    tep = os.path.join(out_dir, TEP) if out_dir else None
    cu = _doc_tep(tep) or {}
    sqls = recipes(as_of, set(khoi), tu_khoa)
    if cu.get("as_of") == as_of and all(k in (cu.get("khoi") or {}) and (cu.get("sql") or {}).get(k) == sqls.get(k) for k in khoi):
        return cu["khoi"]
    thu_muc = os.environ.get("BC_MR_GBQ_TEP")
    out = {}
    if thu_muc:
        for k in sqls:
            p = os.path.join(thu_muc, f"{k}.json")
            out[k] = _doc_tep(p) if os.path.exists(p) else {"error": f"không có tệp {p}"}
    elif os.environ.get("RT_FIIN_OFF"):
        out = {k: {"error": "không truy vấn FIIN ở máy (RT_FIIN_OFF)"} for k in sqls}
    else:
        if query is None:
            from lib import fiin

            def query(sql):  # timeoutMs 55 giây: khối ngân hàng quét view ANL_V_METRIC_BANK (khoảng 60 MB)
                return fiin.query(sql, attempts=1, timeout=50, timeout_ms=45000)
        pool = cf.ThreadPoolExecutor(max_workers=max(1, len(sqls)))
        futs = {k: pool.submit(query, s) for k, s in sqls.items()}
        done, _ = cf.wait(list(futs.values()), timeout=TRAN_GIAY)
        for k, fu in futs.items():
            if fu not in done:
                out[k] = {"error": f"quá {TRAN_GIAY} giây"}
                continue
            try:
                out[k] = fu.result()
            except Exception as e:  # noqa: BLE001 — khối lỗi thì vắng kèm lý do
                out[k] = {"error": f"{type(e).__name__}: {e}"[:300]}
        pool.shutdown(wait=False)
    if tep and not any(isinstance(v, dict) for v in out.values()):
        os.makedirs(out_dir, exist_ok=True)
        with open(tep, "w", encoding="utf-8") as f:
            cung = cu.get("as_of") == as_of
            json.dump({"as_of": as_of, "phien_ban": PHIEN_BAN, "khoi": dict(cu.get("khoi") or {}, **out) if cung else out,
                       "sql": dict(cu.get("sql") or {}, **sqls) if cung else sqls}, f, ensure_ascii=False, sort_keys=True)
    return out


# --------------------------------------------------------------------------------------------------- dựng biến
def bien_can(lk_ids):
    """{khối: [biến]} của các biến gắn ngành có dòng ánh xạ thuộc kiểu của module này (kiểu bundle do the_gbq dựng)."""
    tb = A.theo_bien()
    out = {}
    for bid in sorted(lk_ids):
        k = A.KHOI.get(tb[bid][0]["kieu"]) if bid in tb else None
        if k:
            out.setdefault(k, []).append(bid)
    return out


def _muc(bid, r, gia_tri, don_vi, ky, ngay, ngay_cong_bo, dai_dien, xu_huong, nguon=None):
    """Mục biến của thẻ; nguồn, làn từ dòng ánh xạ `r`."""
    return {"id": bid, "gia_tri": gia_tri, "don_vi": don_vi, "ky": ky, "nguon": nguon or r["nguon_in"], "loai_nguon": r["lan"], "lan": r["lan"],
            "ngay": ngay, "ngay_cong_bo": ngay_cong_bo, "dai_dien": dai_dien, "xu_huong": xu_huong}


def _chua_so(r, so_cung_ky):
    """(hậu tố nhãn dữ kiện, hậu tố đại diện) "chưa so cùng kỳ" khi dòng ánh xạ có `chua_so_cung_ky` và không so được cùng kỳ (lô 6:
    gacc_t13 năm 2025 ghi RMB; không tự quy đổi tiền tệ); không thì chuỗi rỗng."""
    if so_cung_ky is not None or not r.get("chua_so_cung_ky"):
        return "", ""
    return "; chưa so cùng kỳ", f"; chưa so cùng kỳ: {r['chua_so_cung_ky']}"


def _hq_vn_tong(bid, ds, rows, as_of):
    """Kiểu hq_vn nhiều dòng (lô 6): cộng các dòng (hai chiều TQ–VN của logistics, HS 61 + 62 của dệt may) cùng tháng gần nhất. Mục biến
    là % lũy kế so cùng kỳ của tổng; dữ kiện thêm tổng lũy kế, tháng so cùng kỳ, từng dòng (khoá <bảng>_<mã>). Thiếu một dòng hay các
    dòng khác tháng thì None (không cộng thiếu)."""
    gs = [(r, nhap_tu_vn(rows, r["ma"], r["khoa"])) for r in ds]
    if any(not g or g["gia_tri"] is None or g["luy_ke_cung_ky"] is None for _, g in gs) or len({g["i"] for _, g in gs}) != 1:
        return None
    r0, g0 = gs[0]
    ky, ten = g0["ky"], r0["ten"]
    yv, yvp = sum(g["luy_ke"] for _, g in gs), sum(g["luy_ke_cung_ky"] for _, g in gs)
    facts = [(bid, f"{ten}, lũy kế {ky} so với cùng kỳ", _pct(yvp, yv), r0["don_vi"], f"{ky} so với cùng kỳ"),
             (f"{bid}.luy_ke", f"{ten}, lũy kế {ky}", yv, "trieu_usd", ky)]
    if all(g["thang"] is not None and g["thang_cung_ky"] for _, g in gs):
        facts.append((f"{bid}.thang_yoy", f"{ten}, tháng {g0['thang_ky']} so với cùng kỳ",
                      _pct(sum(g["thang_cung_ky"] for _, g in gs), sum(g["thang"] for _, g in gs)), "%", g0["thang_ky"]))
    for r, g in gs:
        hau = f"{bid}.{r['khoa']}_{re.sub(r'[^a-z0-9]+', '_', str(r['ma']).lower()).strip('_')[:20]}"
        ten_p = r.get("ten_phan") or f"{r['ten']} ({r['khoa']}, {r['ma']})"
        facts += [(hau, f"{ten_p}, lũy kế {ky} so với cùng kỳ", g["gia_tri"], r0["don_vi"], f"{ky} so với cùng kỳ"),
                  (f"{hau}.luy_ke", f"{ten_p}, lũy kế {ky}", g["luy_ke"], "trieu_usd", ky)]
    tong = {}
    for _, g in gs:
        for x in g["xu_huong"]:
            tong.setdefault(x["ky"], []).append(x["gia_tri"])
    xu = [{"ky": k, "gia_tri": round(sum(v), 1)} for k, v in tong.items() if len(v) == len(gs)]
    cap = [g["cap_nhat"] for _, g in gs if g.get("cap_nhat")]
    cap_nhat = max(cap) if cap and max(cap) <= as_of else as_of
    return _muc(bid, r0, round(facts[0][2], 2), r0["don_vi_chu"], ky, cap_nhat, cap_nhat,
                r0.get("dai_dien") or f"{ten} theo số Hải quan Trung Quốc (một thị trường, không phải tổng của Việt Nam)", xu), facts


def dung_bien(bid, data, as_of):
    """(mục biến của thẻ, [dữ kiện]) của biến `bid` từ dòng các khối; không có số thì None. Dữ kiện chưa có tiền tố bc. và cờ ben_ngoai.
    Bảng, khoá, nhãn, đơn vị, nguồn, làn: dòng của biến trong bảng ánh xạ (lib/anh_xa_gbq)."""
    ds = A.theo_bien().get(bid) or []
    kieu = ds[0]["kieu"] if ds else None
    if kieu not in A.KHOI or not A.KHOI[kieu]:
        return None
    r = ds[0]
    rows = data.get(A.KHOI[kieu])
    if not isinstance(rows, list):
        return None
    vd = _vn(as_of)
    if kieu == "ngan_hang":
        a = ngan_hang(rows).get(r["khoa"])
        if not a or a["gia_tri"] is None:
            return None
        facts = [(bid, a["ten"], a["gia_tri"], r["don_vi"], a["ky"])]
        facts += [(f"{bid}.{k}", ten, v, u, ky) for k, ten, v, u, ky in a.get("them") or [] if v is not None]
        return _muc(bid, r, round(a["gia_tri"], 4), r["don_vi_chu"], a["ky"], as_of, f"BCTC {a['ky']} của {a['so_nh']} ngân hàng (số lấy {vd})",
                    a["dai_dien"], a.get("xu_huong") or []), facts
    if kieu == "hq_gia":
        # một biến có thể có nhiều mặt hàng (ngô, đậu tương): mục biến lấy mặt hàng đầu có số, dữ kiện đủ các mặt hàng
        muc, facts = None, []
        for r2 in ds:
            g = gia_binh_quan(rows, r2["khoa"], r2["ma"])
            if not g:
                continue
            dv = r2["don_vi_chu"] if g.get("dv") in ("T", None) else f"USD/{g.get('dv')}"
            hau = re.sub(r"[^a-z0-9]+", "_", r2["ma"].lower()).strip("_")[:24]
            fid = bid if not facts else f"{bid}.{hau}"
            chua = _chua_so(r2, g.get("yoy"))
            facts.append((fid, f"{r2['ten']} ({g['ky']}, {dv}; giá trị / khối lượng{chua[0]})", g["gia_tri"], r2["don_vi"], g["ky"]))
            if g.get("yoy") is not None:
                facts.append((f"{fid}.yoy", f"{r2['ten']}, {g['ky']} so với {g['ky_cung_ky']}", g["yoy"], "%", f"{g['ky']} so với {g['ky_cung_ky']}"))
            if muc is None:
                cap_nhat = g.get("cap_nhat") if g.get("cap_nhat") and g["cap_nhat"] <= as_of else as_of
                muc = _muc(bid, r2, round(g["gia_tri"], 2), dv, g["ky"], cap_nhat, cap_nhat,
                           f"{r2['ten']}: giá trị chia khối lượng trên số Hải quan Trung Quốc ({'tháng' if g['cua_so'] == 'thang' else 'bình quân ' + g['ky']}, "
                           f"sai số làm tròn khối lượng {g['sai_so'] * 100:.1f}%); không phải giá giao ngay của danh mục"
                           + (f"; {r2['dai_dien']}" if r2.get("dai_dien") else "") + chua[1], g.get("xu_huong") or [])
        return (muc, facts) if muc else None
    if kieu == "hq_vn" and len(ds) > 1:
        return _hq_vn_tong(bid, ds, rows, as_of)
    if kieu == "hq_vn":
        g = nhap_tu_vn(rows, r["ma"], r["khoa"])
        if not g or g["gia_tri"] is None:
            return None
        cap_nhat = g.get("cap_nhat") if g.get("cap_nhat") and g["cap_nhat"] <= as_of else as_of
        ten = r["ten"]
        facts = [(bid, f"{ten}, lũy kế {g['ky']} so với cùng kỳ", g["gia_tri"], r["don_vi"], f"{g['ky']} so với cùng kỳ"),
                 (f"{bid}.luy_ke", f"{ten}, lũy kế {g['ky']}", g["luy_ke"], "trieu_usd", g["ky"])]
        if g.get("thang_yoy") is not None:
            facts.append((f"{bid}.thang_yoy", f"{ten}, tháng {g['thang_ky']} so với cùng kỳ", g["thang_yoy"], "%", g["thang_ky"]))
        return _muc(bid, r, round(g["gia_tri"], 2), r["don_vi_chu"], g["ky"], cap_nhat, cap_nhat,
                    r.get("dai_dien") or f"{ten} theo số Hải quan Trung Quốc (một thị trường, không phải tổng xuất khẩu của Việt Nam)",
                    g.get("xu_huong") or []), facts
    if kieu == "hq_chenh":
        g = chenh_gia(rows, A.phan_chenh(r))
        if not g:
            return None
        (_, _, ma, ten_a), (_, _, mb, ten_b) = A.phan_chenh(r)
        dv = r["don_vi_chu"] if g.get("dv") in ("T", None) else f"USD/{g.get('dv')}"
        chua = _chua_so(r, g["thay_doi"])
        cs = "tháng" if g["cua_so"] == "thang" else "bình quân " + g["ky"]
        facts = [(bid, f"{r['ten']} ({g['ky']}, {dv}; hiệu hai giá bình quân cùng {cs}{chua[0]})", g["gia_tri"], r["don_vi"], g["ky"])]
        for (ten_p, ma_p), v in zip(((ten_a, ma), (ten_b, mb)), g["thanh_phan"]):
            facts.append((f"{bid}.{re.sub(r'[^a-z0-9]+', '_', ma_p.lower()).strip('_')[:24]}", f"{ten_p} ({g['ky']}, {dv}; giá trị / khối lượng)",
                          v, r["don_vi"], g["ky"]))
        if g["thay_doi"] is not None:
            facts.append((f"{bid}.thay_doi", f"{r['ten']}, {g['ky']} so với {g['ky_cung_ky']} (chênh, {dv})", g["thay_doi"], r["don_vi"],
                          f"{g['ky']} so với {g['ky_cung_ky']}"))
        cap_nhat = g["cap_nhat"] if g.get("cap_nhat") and g["cap_nhat"] <= as_of else as_of
        return _muc(bid, r, round(g["gia_tri"], 2), dv, g["ky"], cap_nhat, cap_nhat,
                    f"{r['ten']}: {ten_a} trừ {ten_b} trên số Hải quan Trung Quốc ({cs}, sai số làm tròn khối lượng tối đa "
                    f"{g['sai_so'] * 100:.1f}%)" + (f"; {r['dai_dien']}" if r.get("dai_dien") else "") + chua[1], g["xu_huong"]), facts
    if kieu == "bctc_tong":
        g = bctc_tong(rows, r)
        if not g or g["gia_tri"] is None:
            return None
        ky, ky0, n, dt_ = g["ky"], g["ky_cung_ky"], g["so_ma"], r["doi_tuong"]
        facts = [(bid, f"{r['ten']}: {ky} so với {ky0}, tổng {n} {dt_} có số cả hai kỳ", g["gia_tri"], r["don_vi"], f"{ky} so với {ky0}"),
                 (f"{bid}.tong", f"{r['ten_muc']}, tổng {n} {dt_} ({ky})", g["tong"], "bn_vnd", ky),
                 (f"{bid}.cung_ky", f"{r['ten_muc']}, tổng {n} {dt_} ({ky0}, cùng mẫu)", g["tong_cung_ky"], "bn_vnd", ky0)]
        return _muc(bid, r, round(g["gia_tri"], 2), r["don_vi_chu"], ky, as_of, f"BCTC {ky} của {n} {dt_} (số lấy {vd})",
                    r["dai_dien"], g["xu_huong"]), facts
    if kieu == "thanh_khoan":
        g = thanh_khoan(rows)
        if not g:
            return None
        ky = f"3 tháng tới {vd}"
        facts = [(bid, f"{r['ten']}, 3 tháng tới {vd}", g["gia_tri"], r["don_vi"], ky)]
        if g.get("yoy") is not None:
            facts.append((f"{bid}.yoy", f"{r['ten']}, 3 tháng so với cùng kỳ", g["yoy"], "%", ky))
        ngay = min(g.get("ngay") or as_of, as_of)
        return _muc(bid, r, round(g["gia_tri"], 1), r["don_vi_chu"], ky, ngay, ngay, r["dai_dien"], []), facts
    if kieu == "khoi_ngoai":
        g = khoi_ngoai(rows)
        if not g:
            return None
        ky = f"3 tháng tới {vd}"
        ngay = min(g.get("ngay") or as_of, as_of)
        facts = [(bid, f"{r['ten']}, 3 tháng tới {vd}", g["gia_tri"], r["don_vi"], ky)]
        return _muc(bid, r, round(g["gia_tri"], 1), r["don_vi_chu"], ky, ngay, ngay, r["dai_dien"], []), facts
    if kieu == "boi_thuong":
        g = boi_thuong(rows)
        if not g or g["gia_tri"] is None:
            return None
        facts = [(bid, f"Tỷ lệ bồi thường của {g['so_dn']} doanh nghiệp bảo hiểm niêm yết (chi bồi thường / phí thuần), {g['ky']}", g["gia_tri"],
                  r["don_vi"], g["ky"])]
        if g.get("cung_ky") is not None:
            facts.append((f"{bid}.cung_ky", f"{r['ten']}, {g['ky_cung_ky']}", g["cung_ky"], r["don_vi"], g["ky_cung_ky"]))
        return _muc(bid, r, round(g["gia_tri"], 2), r["don_vi_chu"], g["ky"], as_of, f"BCTC {g['ky']} của {g['so_dn']} doanh nghiệp (số lấy {vd})",
                    r["dai_dien"], []), facts
    g = chuoi(rows, r, as_of)   # kiểu chuoi
    if not g:
        return None
    facts = [(bid, f"{r['ten']} ({g['ky']})", g["gia_tri"], r["don_vi"], g["ky"])]
    if g["thay_doi"] is not None:
        ky2 = f"{g['ky']} so với {g['ky_cung_ky']}"
        facts.append((f"{bid}.thay_doi", f"{r['ten']}, thay đổi {ky2} (điểm %)", g["thay_doi"], "pp", ky2) if g["pct"] else
                     (f"{bid}.thay_doi", f"{r['ten']}, thay đổi {ky2} (chênh, {r.get('don_vi_chu') or r['don_vi']})", g["thay_doi"],
                      r["don_vi"], ky2) if g.get("chenh") else
                     (f"{bid}.yoy", f"{r['ten']}, {ky2}", g["thay_doi"], "%", ky2))
    return _muc(bid, r, round(g["gia_tri"], 4), r.get("don_vi_chu") or r["don_vi"], g["ky"], g["ngay"], g["ngay"],
                r.get("dai_dien") or f"{r['ten']} (bảng {r['bang']})", g["xu_huong"]), facts


def _cap_cua(dm, bid):
    return "vi_mo" if any(b.get("id") == bid for b in dm.get("vi_mo") or []) else "nganh"


def _dang_ky_don_vi():
    """Đơn vị mới cho lib/lap_luan_pack.UNIT (chữ hiển thị, số lẻ) từ bảng ánh xạ: đăng ký khi bo_sung chạy, không sửa tệp đó."""
    lp = sys.modules.get("lib.lap_luan_pack")
    if lp is not None and isinstance(getattr(lp, "UNIT", None), dict):
        for k, v in A.don_vi().items():
            lp.UNIT.setdefault(k, v)


def no_xau_bang_nganh(res, trung_vi):
    """Chỉ dùng trung vị của bảng ngành, kể cả khi thẻ cũ có bình quân theo dư nợ."""
    bid = "nh.no_xau"
    fid = f"bc.{bid}"
    for key in ("facts", "ben_ngoai"):
        res[key] = [x for x in res.get(key) or [] if not re.match(r"^bc\.(?:the\.)?nh\.no_xau(?:\.|$)",
                                                                 x["id"] if key == "facts" else x)]
    res.get("dm_ngoai", {}).pop(f"dm:{bid}", None)
    res.get("noi_bo", {}).pop(f"noi:{bid}", None)
    nganh = res["the"]["nganh"]
    nganh["bien"] = [x for x in nganh.get("bien") or [] if x["id"] != bid]
    res["thieu"] = [x for x in res.get("thieu") or [] if x != f"nganh:{bid}"]
    if trung_vi is None or res.get("nganh_danh_muc") != "ngan_hang":
        return
    ten = "Trung vị tỷ lệ nợ xấu theo bảng ngành"
    v, ky = trung_vi["value"], trung_vi.get("period")
    nguon = "Bảng so sánh ngành của bài Định giá"
    nganh["bien"].append({"id": bid, "ten": ten, "gia_tri": v, "don_vi": "%", "ky": ky, "nguon": nguon, "du_kien": [fid]})
    res["facts"].append({"id": fid, "label": ten, "value": v, "period": ky, "unit": "%", "cap": "nganh",
                         "nguon": nguon, "ben_ngoai": True})
    res["ben_ngoai"].append(fid)


def bo_sung(res, bundle_dir, ticker, as_of, sector_key=None, out_dir=None, query=None, dm=None, bo_bien=()):
    """res của the_gbq.dung cộng biến gắn ngành có nguồn GBQ ở module này: thay mục "chưa có dữ liệu" của biến trong thẻ, thêm dữ kiện
    bc.<id biến>[.<phần>] (biến chính là biến ngưỡng sai: vào ben_ngoai, bỏ khỏi dm_ngoai), tin nêu số của biến còn thiếu (su_kien của
    thẻ, khoá tin:<id>). Không ném lỗi; ghi tóm tắt ở res["mo_rong_gbq"]."""
    try:
        return _bo_sung(res, bundle_dir, ticker, as_of, sector_key, out_dir, query, dm, bo_bien)
    except Exception as e:  # noqa: BLE001 — PROVISIONAL, không chặn bước lập luận
        res.setdefault("mo_rong_gbq", {})["loi"] = {"bo_sung": f"{type(e).__name__}: {e}"[:300]}
        return res


def _bo_sung(res, bundle_dir, ticker, as_of, sector_key, out_dir, query, dm, bo_bien=()):
    dm = dm or B.danh_muc()
    _dang_ky_don_vi()
    nganh_key = res.get("nganh_danh_muc")
    lk_ids = {i for i, _ in G.lien_ket(dm, nganh_key)} - set(bo_bien)
    # Thứ tự ưu tiên (04/12/2026): số bản quyền của thẻ dựng ở máy (bc.the.<id>, cầu nối thẻ) > GBQ của module > số nội bộ của thẻ (noi:<id>).
    the_may = {f["id"][len("bc.the."):] for f in res.get("facts") or [] if str(f.get("id", "")).startswith("bc.the.")}
    can = {k: [b for b in v if b not in the_may] for k, v in bien_can(lk_ids).items()}
    can = {k: v for k, v in can.items() if v}
    con_thieu = [i for i in sorted(lk_ids) if f"dm:{i}" in (res.get("dm_ngoai") or {}) and not any(i in v for v in can.values())]
    tu_khoa = {i: rx for i in con_thieu for rx in [nguon_spec_tin(dm, i)] if rx}
    khoi = sorted(set(can) | ({"tin"} if tu_khoa else set()))
    tom = {"phien_ban": PHIEN_BAN, "nganh": nganh_key, "bien": [], "tin": [], "loi": {}}
    res["mo_rong_gbq"] = tom
    if not khoi:
        tom["ly_do"] = "ngành không có biến gắn ngành nào có nguồn GBQ mở rộng"
        return res
    data = lay(as_of, khoi, tu_khoa, out_dir or bundle_dir, query)
    tom["loi"] = {k: v["error"] for k, v in data.items() if isinstance(v, dict)}
    facts = res.setdefault("facts", [])
    co = {f["id"] for f in facts}
    for bid in sorted({b for v in can.values() for b in v}):
        kq = dung_bien(bid, data, as_of)
        if not kq:
            continue
        muc, fs = kq
        cap = _cap_cua(dm, bid)
        the = res["the"][cap]
        ids = []
        if muc["lan"] == "noi_bo":   # làn nội bộ (bảng ánh xạ): số chính vào bản ghi lập luận (noi:<id>, như cầu nối thẻ), không in ra bài
            fs = [x for x in fs[:1] if x[2] is not None]
            for _, ten, v, _, ky in fs:
                res.setdefault("noi_bo", {})[f"noi:{bid}"] = {"label": ten, "value": round(float(v), 6), "don_vi": muc["don_vi"], "ky": ky,
                                                             "nguon": muc["nguon"], "loai": "noi_bo", "ben_ngoai": True}
                ids.append(f"noi:{bid}")
            fs = []
        for i, (fid, ten, v, u, ky) in enumerate(fs):
            fid = f"bc.{fid}"
            if v is None or fid in co:
                continue
            facts.append({"id": fid, "label": ten, "value": round(float(v), 6), "unit": u, "period": ky, "nguon": muc["nguon"], "cap": cap,
                          "ben_ngoai": i == 0})
            co.add(fid)
            ids.append(fid)
        if not ids:
            continue
        muc["du_kien"] = ids
        the["bien"] = [b for b in the.get("bien") or [] if b.get("id") != bid] + [muc]
        if ids[0].startswith("bc.") and ids[0] not in res.setdefault("ben_ngoai", []):
            res["ben_ngoai"].append(ids[0])
        (res.get("dm_ngoai") or {}).pop(f"dm:{bid}", None)
        res["thieu"] = [x for x in res.get("thieu") or [] if x != f"{cap}:{bid}"]
        tom["bien"].append(bid)
    rows = data.get("tin")
    lan_tin = A.nguon_the()["tin"]["lan"]
    if isinstance(rows, list):
        for bid, r in tach_tin(rows, tu_khoa):
            if f"dm:{bid}" not in (res.get("dm_ngoai") or {}):
                continue
            cap = _cap_cua(dm, bid)
            sid = f"tin:{r['id']}"
            ds = res["the"][cap].setdefault("su_kien", [])
            if not any(s.get("id") == sid for s in ds):
                ds.insert(0, {"id": sid, "ngay": r["ngay"], "mo_ta": r["title"], "tom_tat": "", "nguon": f"GET_NEWS {r['id']} ({r.get('source')})",
                              "loai": lan_tin, "bien": bid})
            for b in res["the"][cap].get("bien") or []:
                if b.get("id") == bid and b.get("gia_tri") == B.CHUA_CO:
                    b.setdefault("tin_lien_quan", []).append(sid)
            tom["tin"].append(sid)
    return res
