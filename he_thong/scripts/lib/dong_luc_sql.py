"""Các khối chuỗi dùng chung theo ngày. Chia theo nguồn để thiếu một bảng vẫn còn các khối khác."""
from datetime import date
import os
import re


def recipes(as_of, T, codes):
    day = date.fromisoformat(as_of).isoformat()
    out = {
        "dl_don_gia": f"""WITH gm AS (SELECT * FROM UNNEST([
  STRUCT('hh.gia_hrc' AS id,'t13' AS t,'sheetsandplatesofsteeloriron' AS k),
  ('hh.gia_quang_sat','t14','ironoresandconcentrates'),
  ('hh.gia_than_coc','t13','cokeandsemicoke'),
  ('hh.gia_than_nhiet','t14','coalandlignite'),
  ('hh.gia_khi_lng','t14','naturalgasesinliquefiedstate'),
  ('hh.gia_khi_lng','t14','liquefiednaturalgas'),
  ('hh.gia_ure','t13','urea'),
  ('hh.gia_hat_nhua','t14','plasticsinprimaryforms'),
  ('hh.gia_cao_su','t14','naturalandsyntheticrubberincludinglatex'),
  ('hh.gia_bong_soi','t14','cotton'),
  ('hh.gia_bot_giay_occ','t14','paperpulp'),
  ('hh.gia_duong','t14','sugars'),
  ('hh.gia_sua_bot','t14','powderedmilk'),
  ('hh.gia_ngo_dau_tuong.dau_tuong','t14','soyabeans'),
  ('hh.gia_ngo_dau_tuong.ngo','t14','maize'),
  ('hh.gia_ngo_dau_tuong.ngo','t14','maizeandmaizeflour'),
  ('hh.gia_vlxd.thep_thanh','t13','barsandrodsofsteeloriron'),
  ('hh.gia_vlxd.xi_mang','t13','cementandcementclinkers'),
  ('hh.gia_vonfram','t13','tungstenoresandarticles'),
  ('ng.duoc_nuoc_etc.don_gia','t13','antibioticsexcludingpreparations'),
  ('ng.duoc_nuoc_etc.don_gia','t13','antibioticsotherthanpreparations')])),
ga AS (
  SELECT 't13' AS t, year, month, LOWER(REGEXP_REPLACE(commodity, r'[^A-Za-z]', '')) AS k, quantity, value, update_time
  FROM {T}gacc_t13_major_export_commodities` WHERE value_unit = 'US$' AND quantity > 0
  UNION ALL
  SELECT 't14', year, month, LOWER(REGEXP_REPLACE(commodity, r'[^A-Za-z]', '')), quantity, value, update_time
  FROM {T}gacc_t14_major_import_commodities` WHERE value_unit = 'US$' AND quantity > 0),
uv AS (
  SELECT gm.id, LAST_DAY(DATE(ga.year, ga.month, 1)) AS ky, CAST(ga.value / ga.quantity AS FLOAT64) AS gia_tri,
         'US$/tan (gacc value/quantity, value_unit=US$)' AS don_vi, CONCAT('FIIN.gacc_', ga.t, ' ', gm.k) AS nguon
  FROM ga JOIN gm ON ga.t = gm.t AND ga.k = gm.k
  WHERE DATE(ga.year, ga.month, 1) BETWEEN DATE '2019-01-01' AND DATE '{day}'
  QUALIFY ROW_NUMBER() OVER (PARTITION BY gm.id, ga.year, ga.month ORDER BY ga.update_time DESC) = 1)
SELECT * FROM uv WHERE gia_tri IS NOT NULL AND ky BETWEEN DATE '2019-01-01' AND DATE '{day}' ORDER BY id, ky""",
        "dl_duoc": f"""WITH api AS (
  SELECT 'ng.duoc_nuoc_etc' AS id, LAST_DAY(DATE(year, month, 1)) AS ky, CAST(value AS FLOAT64) AS gia_tri,
         'US$ (gia tri xuat khau Antibiotics API cua TQ)' AS don_vi, 'FIIN.gacc_t13 antibiotics(excluding preparations)' AS nguon
  FROM {T}gacc_t13_major_export_commodities`
  WHERE value_unit = 'US$' AND LOWER(REGEXP_REPLACE(commodity, r'[^A-Za-z]', '')) IN ('antibioticsexcludingpreparations','antibioticsotherthanpreparations')
    AND DATE(year, month, 1) BETWEEN DATE '2019-01-01' AND DATE '{day}'
  QUALIFY ROW_NUMBER() OVER (PARTITION BY year, month ORDER BY update_time DESC) = 1)
SELECT * FROM api WHERE gia_tri IS NOT NULL AND ky BETWEEN DATE '2019-01-01' AND DATE '{day}' ORDER BY id, ky""",
        "dl_thuong_mai": f"""WITH dm AS (SELECT * FROM UNNEST([
  STRUCT('vm.xuat_khau.vn_xk_tq' AS id,'t16' AS t,'TOTAL' AS dv), ('vm.xuat_khau.vn_nk_tq','t15','TOTAL'),
  ('ng.dm_xuat_khau_don_hang','t16','61'),('ng.dm_xuat_khau_don_hang','t16','62'),
  ('ng.ts_xuat_khau','t16','03'),('ng.cs_xuat_khau_dat','t16','40'),('ng.giay_xuat_khau','t16','48'),
  ('ng.rq_xuat_khau','t16','08')])),
dvr AS (
  SELECT 't16' AS t, year, month, TRIM(hs_section_division) AS dv, value, update_time
  FROM {T}gacc_t16_import_from_vietnam_by_division` WHERE value_unit = 'US$' AND country = 'Viet Nam'
  UNION ALL
  SELECT 't15', year, month, TRIM(hs_section_division), value, update_time
  FROM {T}gacc_t15_export_to_vietnam_by_division` WHERE value_unit = 'US$' AND country = 'Viet Nam'),
dvd AS (
  SELECT dm.id, r.year, r.month, r.value, dm.dv, r.update_time
  FROM dvr r JOIN dm ON r.t = dm.t AND r.dv = dm.dv
  WHERE DATE(r.year, r.month, 1) BETWEEN DATE '2019-01-01' AND DATE '{day}'
    AND (dm.id <> 'ng.rq_xuat_khau' OR DATE(r.update_time) <= DATE '{day}')
  QUALIFY ROW_NUMBER() OVER (PARTITION BY dm.id, dm.dv, r.year, r.month ORDER BY r.update_time DESC) = 1),
dvs AS (
  SELECT id, LAST_DAY(DATE(year, month, 1)) AS ky, CAST(SUM(value) AS FLOAT64) AS gia_tri,
         IF(id = 'ng.rq_xuat_khau', 'US$ (GACC, HS 08, tháng)', 'US$ (gacc value_unit=US$, hang thang)') AS don_vi,
         IF(id = 'ng.rq_xuat_khau', 'FIIN.gacc_t16_import_from_vietnam_by_division HS 08',
            'FIIN.gacc_t15/t16 (HS division, country=Viet Nam)') AS nguon,
         IF(id = 'ng.rq_xuat_khau', MAX(DATE(update_time)), NULL) AS ngay_cong_bo
  FROM dvd GROUP BY id, year, month
  HAVING COUNT(DISTINCT dv) = IF(id = 'ng.dm_xuat_khau_don_hang', 2, 1))
SELECT * FROM dvs WHERE gia_tri IS NOT NULL AND ky BETWEEN DATE '2019-01-01' AND DATE '{day}' ORDER BY id, ky""",
        "dl_oni": f"""WITH oni AS (
  SELECT 'ng.dien_thuy_van_enso' AS id, LAST_DAY(DATE(year, month, 1)) AS ky, CAST(oni_anomaly AS FLOAT64) AS gia_tri,
         'do C (ONI, trung binh truot 3 thang, thang giua mua)' AS don_vi, 'FIIN.noaa_oni_index.oni_anomaly' AS nguon
  FROM {T}noaa_oni_index`
  WHERE oni_anomaly IS NOT NULL AND DATE(year, month, 1) BETWEEN DATE '2019-01-01' AND DATE '{day}'
  QUALIFY ROW_NUMBER() OVER (PARTITION BY year, month ORDER BY update_time DESC) = 1)
SELECT * FROM oni WHERE gia_tri IS NOT NULL AND ky BETWEEN DATE '2019-01-01' AND DATE '{day}' ORDER BY id, ky""",
        "dl_thi_truong": f"""WITH vni AS (
  SELECT TRADE_DATE AS d, CAST(MARKET_INDEX AS FLOAT64) AS v, CAST(TOTAL_AMT AS FLOAT64) AS a
  FROM {T}MARKET_INDEX`
  WHERE CODE = 'VNINDEX' AND TRADE_DATE BETWEEN DATE '2019-01-01' AND DATE '{day}'
  QUALIFY ROW_NUMBER() OVER (PARTITION BY TRADE_DATE ORDER BY LAST_UPDATE DESC) = 1),
fg AS (
  SELECT TRADE_DATE AS d, CAST(SUM(BUY_FOREIGN_AMT - SELL_FOREIGN_AMT) AS FLOAT64) AS v
  FROM (SELECT * FROM {T}STOCK_PRICE`
        WHERE TRADE_DATE BETWEEN DATE '2019-01-01' AND DATE '{day}' AND BUY_FOREIGN_AMT IS NOT NULL AND SELL_FOREIGN_AMT IS NOT NULL
        QUALIFY ROW_NUMBER() OVER (PARTITION BY TRADE_DATE, SEC_CD, MARKET_CD ORDER BY LAST_UPDATE DESC) = 1)
  GROUP BY d),
wc AS (
  SELECT DATE(TRADING_DATE) AS d, COMMODITY_CODE AS c, CAST(COALESCE(PRICE, CLOSE_PRICE) AS FLOAT64) AS v
  FROM {T}WORLD_COMMODITY`
  WHERE STATUS = 1 AND COMMODITY_CODE IN ('OilBrent','OilWTI','GoldS') AND DATE(TRADING_DATE) BETWEEN DATE '2019-01-01' AND DATE '{day}'
  QUALIFY ROW_NUMBER() OVER (PARTITION BY COMMODITY_CODE, DATE(TRADING_DATE) ORDER BY UPDATE_DATE DESC) = 1),
wi AS (
  SELECT DATE(TRADING_DATE) AS d, WORLD_INDEX_CODE AS c, CAST(COALESCE(INDEX_VALUE, CLOSE_INDEX) AS FLOAT64) AS v
  FROM {T}WORLD_INDEX`
  WHERE STATUS = 1 AND WORLD_INDEX_CODE IN ('DXY','VIX') AND DATE(TRADING_DATE) BETWEEN DATE '2019-01-01' AND DATE '{day}'
  QUALIFY ROW_NUMBER() OVER (PARTITION BY WORLD_INDEX_CODE, DATE(TRADING_DATE) ORDER BY UPDATE_DATE DESC) = 1),
dly AS (
  SELECT 'vm.vnindex' AS id, d, v, 'last' AS agg, 'diem; dong cua ngay GD cuoi thang' AS don_vi, 'FIIN.MARKET_INDEX.MARKET_INDEX (VNINDEX)' AS nguon FROM vni
  UNION ALL SELECT 'vm.thanh_khoan', d, a, 'avg', 'tỷ đồng/phiên', 'FIIN.MARKET_INDEX.TOTAL_AMT (VNINDEX)' FROM vni
  UNION ALL SELECT 'vm.khoi_ngoai', d, v, 'sum', 'VND; mua rong NDTNN (BUY-SELL_FOREIGN_AMT) toan thi truong, tong thang', 'FIIN.STOCK_PRICE.BUY_FOREIGN_AMT-SELL_FOREIGN_AMT' FROM fg
  UNION ALL SELECT 'hh.dau_brent', d, v, 'last', 'USD/thung; cuoi thang', 'FIIN.WORLD_COMMODITY.OilBrent' FROM wc WHERE c = 'OilBrent'
  UNION ALL SELECT 'hh.dau_brent.wti', d, v, 'last', 'USD/thung; cuoi thang', 'FIIN.WORLD_COMMODITY.OilWTI' FROM wc WHERE c = 'OilWTI'
  UNION ALL SELECT 'hh.vang', d, v, 'last', 'USD/oz; cuoi thang', 'FIIN.WORLD_COMMODITY.GoldS' FROM wc WHERE c = 'GoldS'
  UNION ALL SELECT 'vm.ty_gia_usd', d, v, 'last', 'diem DXY; cuoi thang', 'FIIN.WORLD_INDEX.DXY' FROM wi WHERE c = 'DXY'
  UNION ALL SELECT 'vm.thue_quan_dia_chinh_tri', d, v, 'last', 'diem VIX; cuoi thang', 'FIIN.WORLD_INDEX.VIX' FROM wi WHERE c = 'VIX'),
mon AS (
  SELECT id, DATE_TRUNC(d, MONTH) AS m, ANY_VALUE(agg) AS agg, ANY_VALUE(don_vi) AS don_vi, ANY_VALUE(nguon) AS nguon,
         ARRAY_AGG(v ORDER BY d DESC LIMIT 1)[OFFSET(0)] AS last_v, AVG(v) AS avg_v, SUM(v) AS sum_v
  FROM dly GROUP BY id, m),
dmon AS (
  SELECT id, LEAST(LAST_DAY(m), DATE '{day}') AS ky,
         CASE agg WHEN 'last' THEN last_v WHEN 'avg' THEN avg_v ELSE sum_v END AS gia_tri, don_vi, nguon FROM mon)
SELECT * FROM dmon WHERE gia_tri IS NOT NULL AND ky BETWEEN DATE '2019-01-01' AND DATE '{day}' ORDER BY id, ky""",
    }
    out.update(nhom(day, T))
    dataset = os.getenv("RT_DONG_LUC_DATASET", "").strip()
    keys = ", ".join(repr(k) for k in sorted(codes) if re.fullmatch(r"D[0-9]+(?:[.][A-Za-z0-9_-]+)?", k))
    if keys and re.fullmatch(r"(?:[A-Za-z0-9_-]+[.])?[A-Za-z0-9_]+", dataset):
        out["dl_kho"] = f"""SELECT c.ma, c.ky, c.gia_tri, COALESCE(c.don_vi, m.don_vi) don_vi,
          COALESCE(c.nguon, m.nguon) nguon, c.ngay_cong_bo, c.lan_sua, m.ten, m.tan_suat
          FROM `{dataset}.chuoi` c JOIN `{dataset}.danh_muc` m USING (ma)
          WHERE c.ma IN ({keys}) AND DATE(c.ky) <= DATE '{day}' AND DATE(c.ngay_cong_bo) <= DATE '{day}'
          AND c.gia_tri IS NOT NULL
          QUALIFY ROW_NUMBER() OVER (PARTITION BY c.ma, c.ky ORDER BY c.lan_sua DESC, c.ngay_cong_bo DESC, c.ngay_nap DESC) = 1
          ORDER BY ma, ky"""
    return out


def nhom(day, T):
    # Ghép cùng mã trước khi cộng hoặc lấy trung vị. Chỉ trả một dòng mỗi kỳ, tránh bị cắt trang.
    bank = {"YOEA": "vm.lai_suat_cho_vay", "COF": "vm.lai_suat_huy_dong", "NIM_TTM": "ng.nh_nim",
            "NPL": "ng.nh_no_xau", "CIR": "ng.nh_cir_noii.cir", "NON_INTEREST_INCOME_TO_TOI": "ng.nh_cir_noii.noii",
            "RE_LOAN_TO_LOAN": "ng.nh_tin_dung_bds", "CUSTOMER_LOANS": "vm.tin_dung",
            "CUSTOMER_LOANS_YOY": "vm.tin_dung.yoy_median"}
    keys = " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in bank.items())
    cond = f"LENGTH_REPORT BETWEEN 1 AND 4 AND DATE(END_DATE) BETWEEN DATE '2019-01-01' AND DATE '{day}'"
    known = f"DATE(PUBLIC_DATE) <= DATE '{day}'"
    raw = {
        "nh": f"""SELECT b.TICKER t, DATE(b.END_DATE) ky, CASE METRIC_CODE {keys} END id,
            CAST(b.VALUE AS FLOAT64) v, CAST(NULL AS FLOAT64) w FROM {T}ANL_V_METRIC_BANK` b
            WHERE {cond} AND METRIC_CODE IN ({", ".join(map(repr, bank))}) AND b.VALUE IS NOT NULL
            AND (METRIC_CODE <> 'RE_LOAN_TO_LOAN' OR b.VALUE > 0)
            AND EXISTS (SELECT 1 FROM {T}ANL_V_STG_BS` s WHERE s.TICKER = b.TICKER
                AND s.END_DATE = b.END_DATE AND s.LENGTH_REPORT = b.LENGTH_REPORT AND {known})""",
        "ck": f"""SELECT TICKER t, DATE(END_DATE) ky, 'ng.ck_margin' id, BSS215 v, NULL w FROM {T}ANL_V_STG_BS`
            WHERE {cond} AND {known} AND COM_TYPE_CODE = 'CK' AND BSS215 IS NOT NULL""",
        "bh": f"""SELECT TICKER t, DATE(END_DATE) ky, id, ISI105 v, ISI111 w FROM {T}ANL_V_STG_IS`
            CROSS JOIN UNNEST(['ng.bh_doanh_thu_phi','ng.bh_boi_thuong']) id
            WHERE {cond} AND {known} AND COM_TYPE_CODE = 'BH' AND ISI105 IS NOT NULL
            AND (id <> 'ng.bh_boi_thuong' OR ISI111 IS NOT NULL)""",
        "bds": f"""SELECT TICKER t, DATE(END_DATE) ky, 'ng.bds_mo_ban_gia_ban' id, BSA58 v, NULL w
            FROM {T}ANL_V_STG_BS` WHERE {cond} AND {known} AND BSA58 IS NOT NULL
            AND TICKER IN (SELECT TICKER FROM {T}ANL_V_STG_COMPANY` WHERE ICB_CODE = '8600')""",
    }

    out = {}
    for key, sql in raw.items():
        def tinh(v, w):
            if key == "nh":
                return (f"IF(id='vm.tin_dung', SUM({v}) OVER g, PERCENTILE_CONT({v}, 0.5) OVER g)")
            if key == "bh":
                return f"IF(id='ng.bh_boi_thuong', SAFE_DIVIDE(SUM({w}) OVER g, SUM({v}) OVER g), SUM({v}) OVER g)"
            return f"SUM({v}) OVER g"
        out["dl_" + key] = f"""WITH raw AS ({sql}),
          x AS (SELECT DISTINCT * FROM raw QUALIFY COUNT(*) OVER (PARTITION BY t, id, ky) = 1),
          pairs AS (SELECT a.id, a.ky, a.v, a.w, b.v cu, b.w wcu FROM x a JOIN x b
            ON a.id=b.id AND a.t=b.t AND DATE_SUB(a.ky, INTERVAL 1 YEAR)=b.ky)
          SELECT DISTINCT id, ky, {tinh("v","w")} gia_tri, {tinh("cu","wcu")} cung_ky, COUNT(*) OVER g so_ma,
            'FIIN' nguon FROM pairs WINDOW g AS (PARTITION BY id, ky) ORDER BY id, ky"""
    return out
