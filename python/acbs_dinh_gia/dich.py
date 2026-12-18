"""Đồng bộ các mã thành công trong một ngày, kể cả khi bảng dọc không có dòng."""

import csv
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import uuid
from .cau_hinh import P, MENU, VERSION, doc
from .trich import dataset
from . import hai_lop

LOP = " " + " ".join(hai_lop.SO) + " ly_do_thuong_phat:s co_hai_lop:s"

COMMON = "ma:s ngay_du_lieu:d "
AUDIT = " phien_ban_luat:s chay_luc:t"
FIELDS = {
    "du_phong_l1": "ho_nganh:s ky_bctc:s nam_goc:i eps_12t bvps_12t eps_4q bvps_cong_bo tang_eps_12t do_lech_chuan_ln roe_12t tang_ln_nam so_cp trang_thai:s co:a viec_chua_xac_nhan:a phien_ban_mo_hinh:s",
    "du_phong_l1_chi_tieu": "ky:s loai_ky:s chi_tieu:s gia_tri la_du_phong:b",
    "ky_thuat": "gia ma50 ma50_5p_truoc chieu:s ho_tro_duoi ho_tro_tren khang_cu_duoi khang_cu_tren muc_tieu_kt can_cu:s cat_lo la_du_phong:b",
    "dinh_gia": "tinh_huong:s phuong_phap:s boi_so_trung_vi boi_so_ap_dung co_so gia_tri_co_ban fa_du_phong:b ly_do:s" + LOP,
    "gia_muc_tieu": "gia gia_tri_co_ban muc_tieu_kt trong_so_ta gia_muc_tieu upside co:a viec_chua_xac_nhan:a gia_muc_tieu_chinh_xac",
}
TYPES = {
    "s": "STRING",
    "d": "DATE",
    "i": "INT64",
    "a": "STRING",
    "t": "TIMESTAMP",
    "b": "BOOL",
    "": "FLOAT64",
}
SCHEMAS = {k: COMMON + v + AUDIT for k, v in FIELDS.items()}
SCHEMAS["lich_su_dashboard"] = (
    COMMON + "nguon:s gia phuong_phap:s boi_so co_so fa ta gia_muc_tieu fa_du_phong:b" + LOP + " cho_du_so_nam:i ty_le_noi_muot gia_muc_tieu_chinh_xac"
)
SCHEMAS["anh_gia"] = COMMON + "d:d o h l c truoc" + AUDIT
SCHEMAS.update(
    tham_so="ten:s gia_tri mo_ta:s", thuc_don_nganh="nganh:s thu_tu:i phuong_phap:s"
)


SCHEMAS["xac_nhan_thu_cong"] = (
    "ma:s hieu_luc_tu:d hieu_luc_den:d xac_nhan_luc:t nguoi_xac_nhan:s noi_dung:s"
)


def cot(name):
    return {k: t for k, _, t in (item.partition(":") for item in SCHEMAS[name].split())}


def cau_hinh():
    from .luong import ff

    meanings = doc("dien_giai")
    published = dict(
        P,
        nguong_std=ff.NGUONG_STD_T3,
        he_so_nang=ff.BETA_TREN_P50,
        gia_min=ff.KHOANG[0],
        gia_max=ff.KHOANG[1],
    )
    return dict(
        tham_so=[
            dict(ten=k, gia_tri=v, mo_ta=meanings[k])
            for k, v in published.items()
            if v is not None
        ],
        thuc_don_nganh=[
            dict(nganh=k, thu_tu=i, phuong_phap=m)
            for k, menu in MENU.items()
            for i, m in enumerate(menu, 1)
        ],
    )


def hop_nhat(results, day, *, csv_local=False):
    now = None if csv_local else datetime.now(timezone.utc).isoformat()
    out = {k: [] for k in FIELDS}
    for ma, batch in results.items():
        for table, rows in batch.items():
            seen = set()
            for r in rows:
                if r["ma"] != ma or r["ngay_du_lieu"] != day:
                    raise ValueError("Sai khóa khi ghi bảng " + table)
                key = tuple(r.get(k) for k in ("ky", "loai_ky", "chi_tieu"))
                if key in seen:
                    raise ValueError("Trùng khóa trong " + table)
                seen.add(key)
                out[table].append(dict(r, chay_luc=now, phien_ban_luat=VERSION))
    return out


def ghi_csv(folder, day, results):
    root = Path(folder)
    root.mkdir(exist_ok=True, parents=True)
    for table, rows in {**cau_hinh(), **hop_nhat(results, day, csv_local=True)}.items():
        dest = root / (table + ".csv")
        tmp = dest.with_suffix("." + uuid.uuid4().hex + ".tmp")
        try:
            with tmp.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, cot(table))
                w.writeheader()
                if dest.exists() and table in FIELDS:
                    with dest.open(encoding="utf-8-sig", newline="") as old:
                        w.writerows(
                            r
                            for r in csv.DictReader(old)
                            if r["ngay_du_lieu"] != day or r["ma"] not in results
                        )
                for r in rows:
                    w.writerow(
                        {
                            k: (
                                json.dumps(v, ensure_ascii=False)
                                if isinstance(v, list)
                                else v
                            )
                            for k, v in r.items()
                        }
                    )
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)


MO_TA = doc("mo_ta_cot")


def schema(name):
    from google.cloud import bigquery as bq

    return [
        bq.SchemaField(
            k,
            TYPES[t],
            description=MO_TA[name][k],
            mode="REPEATED" if t == "a" else "NULLABLE",
        )
        for k, t in cot(name).items()
    ]


def khoi_tao(client, dest):
    from google.cloud import bigquery as bq

    dataset(dest)
    for name in SCHEMAS:
        table = bq.Table(dest + "." + name, schema=schema(name))
        if name in FIELDS or name in ("anh_gia", "lich_su_dashboard"):
            table.time_partitioning = bq.TimePartitioning(field="ngay_du_lieu")
            table.clustering_fields = ["ma"]
        client.create_table(table, exists_ok=True)
    for sql in (*nang_cap(dest), *nap_mac_dinh(dest)):
        client.query(sql).result()


def nap_mac_dinh(dest):
    """Chỉ thêm khóa còn thiếu, giữ mọi tùy chỉnh tại đích."""
    dataset(dest)
    for name, rows in cau_hinh().items():
        on = (
            "a.ten=b.ten"
            if name == "tham_so"
            else "a.nganh=b.nganh AND a.thu_tu=b.thu_tu"
        )
        fields = ", ".join(
            f"CAST(JSON_VALUE(r,'$.{k}') AS {TYPES[t]}) AS {k}"
            for k, t in cot(name).items()
        )
        literal = json.dumps(json.dumps(rows, ensure_ascii=False), ensure_ascii=False)
        columns = ", ".join(cot(name))
        values = ", ".join("b." + k for k in cot(name))
        yield f"""MERGE `{dest}.{name}` a
USING (SELECT {fields} FROM UNNEST(JSON_QUERY_ARRAY({literal})) r) b
ON {on}
WHEN NOT MATCHED THEN INSERT ({columns}) VALUES ({values});"""


def nang_cap(dest):
    dataset(dest)
    layers = (*hai_lop.COT, "co_hai_lop")
    for name, keys in {
        "dinh_gia": layers,
        "lich_su_dashboard": ("fa_du_phong", *layers, "cho_du_so_nam", "ty_le_noi_muot", "gia_muc_tieu_chinh_xac"),
        "du_phong_l1": ("viec_chua_xac_nhan",),
        "gia_muc_tieu": ("viec_chua_xac_nhan", "gia_muc_tieu_chinh_xac"),
    }.items():
        additions = ",\n".join(
            f"ADD COLUMN IF NOT EXISTS {key} {'ARRAY<STRING>' if cot(name)[key] == 'a' else TYPES[cot(name)[key]]}"
            for key in keys
        )
        yield f"ALTER TABLE `{dest}.{name}`\n{additions};"


def tao_bang(dest):
    """Sinh cùng một tập lệnh để xem trước và thực thi trên dataset đã có."""
    dataset(dest)
    statements = []
    for name in SCHEMAS:
        fields = []
        for k, t in cot(name).items():
            kind = "ARRAY<STRING>" if t == "a" else TYPES[t]
            description = json.dumps(MO_TA[name][k], ensure_ascii=False)
            fields.append(f"  {k} {kind} OPTIONS(description={description})")
        ddl = (
            f"CREATE TABLE IF NOT EXISTS `{dest}.{name}` (\n"
            + ",\n".join(fields)
            + "\n)"
        )
        if name in FIELDS or name in ("anh_gia", "lich_su_dashboard"):
            ddl += "\nPARTITION BY ngay_du_lieu CLUSTER BY ma"
        statements.append(ddl + ";")
    statements.extend(nang_cap(dest))
    statements.extend(nap_mac_dinh(dest))
    statements.append(
        f"""-- Một ngày duy nhất cho cả danh mục để không lẫn tín hiệu cũ vào phiên mới.
CREATE OR REPLACE VIEW `{dest}.gia_muc_tieu_moi_nhat` AS
SELECT g.*,f.tinh_huong,f.phuong_phap,f.boi_so_ap_dung,f.co_so,f.fa_du_phong,f.ly_do,
  {', '.join('f.' + k for k in (*hai_lop.COT, 'co_hai_lop'))},
  k.chieu,k.can_cu,k.ho_tro_duoi,k.ho_tro_tren,k.khang_cu_duoi,k.khang_cu_tren,k.cat_lo
FROM `{dest}.gia_muc_tieu` g
LEFT JOIN `{dest}.dinh_gia` f USING(ngay_du_lieu,ma)
LEFT JOIN `{dest}.ky_thuat` k USING(ngay_du_lieu,ma)
WHERE g.ngay_du_lieu=(SELECT MAX(ngay_du_lieu) FROM `{dest}.gia_muc_tieu`);"""
    )
    return "\n\n".join(statements)


def giao_dich(dest, stages):
    dataset(dest)
    sql = ["BEGIN TRANSACTION;"]
    for name in FIELDS:
        sql.append(
            f"DELETE FROM `{dest}.{name}` WHERE ngay_du_lieu=@ngay AND ma IN UNNEST(@ma);"
        )
        if name in stages:
            cols = ", ".join(cot(name))
            sql.append(
                f"INSERT INTO `{dest}.{name}` ({cols}) SELECT {cols} FROM `{stages[name]}` WHERE ngay_du_lieu=@ngay AND ma IN UNNEST(@ma);"
            )
    return "\n".join(sql + ["COMMIT TRANSACTION;"])


def ghi_bigquery(client, dest, day, results):
    from google.cloud import bigquery as bq

    dataset(dest)
    if not results:
        return
    stages = {}
    try:
        for name, rows in hop_nhat(results, day).items():
            if not rows:
                continue
            table = bq.Table(dest + "._nap_" + uuid.uuid4().hex, schema=schema(name))
            table.expires = datetime.now(timezone.utc) + timedelta(hours=12)
            client.create_table(table)
            stages[name] = f"{dest}.{table.table_id}"
            config = bq.LoadJobConfig(
                schema=schema(name), write_disposition="WRITE_EMPTY"
            )
            client.load_table_from_json(rows, stages[name], job_config=config).result()
        params = [
            bq.ScalarQueryParameter("ngay", "DATE", day),
            bq.ArrayQueryParameter("ma", "STRING", sorted(results)),
        ]
        client.query(
            giao_dich(dest, stages),
            job_config=bq.QueryJobConfig(query_parameters=params),
        ).result()
    finally:
        for table in stages.values():
            client.delete_table(table, not_found_ok=True)


def luu_anh_gia(client, source, dest, day, names):
    """Chỉ chụp trong chính ngày chốt. Dữ liệu quá khứ phải có sẵn."""
    from google.cloud import bigquery as bq

    dataset(source)
    dataset(dest)
    sql = f"""
    MERGE `{dest}.anh_gia` a USING (
      SELECT SEC_CD ma, @ngay ngay_du_lieu, TRADE_DATE d,
        CAST(OPEN_PRICE AS FLOAT64) o, CAST(HIGHEST_PRICE AS FLOAT64) h,
        CAST(LOWEST_PRICE AS FLOAT64) l, CAST(CLOSE_PRICE AS FLOAT64) c,
        CAST(PREV_CLOSE_PRICE AS FLOAT64) truoc, @ban phien_ban_luat, CURRENT_TIMESTAMP() chay_luc
      FROM `{source}.SEC_PRICE_ADJ`
      WHERE @ngay=CURRENT_DATE('Asia/Ho_Chi_Minh') AND SEC_CD IN UNNEST(@ma)
        AND TRADE_DATE BETWEEN DATE_SUB(@ngay, INTERVAL @nam YEAR) AND @ngay
      QUALIFY ROW_NUMBER() OVER(PARTITION BY SEC_CD,TRADE_DATE ORDER BY MARKET)=1
    ) b ON a.ngay_du_lieu=@ngay AND a.ma=b.ma AND a.d=b.d
    WHEN MATCHED THEN UPDATE SET o=b.o,h=b.h,l=b.l,c=b.c,truoc=b.truoc,
      phien_ban_luat=b.phien_ban_luat,chay_luc=b.chay_luc
    WHEN NOT MATCHED THEN INSERT (ma,ngay_du_lieu,d,o,h,l,c,truoc,phien_ban_luat,chay_luc)
      VALUES (b.ma,b.ngay_du_lieu,b.d,b.o,b.h,b.l,b.c,b.truoc,b.phien_ban_luat,b.chay_luc)
    """
    params = [
        bq.ScalarQueryParameter("ngay", "DATE", day),
        bq.ScalarQueryParameter("nam", "INT64", P["nam"]),
        bq.ScalarQueryParameter("ban", "STRING", VERSION),
        bq.ArrayQueryParameter("ma", "STRING", names),
    ]
    client.query(sql, job_config=bq.QueryJobConfig(query_parameters=params)).result()


def nap_lich_su(args, path):
    """Đọc và kiểm tệp trước khi tải lên. Chỉ thay khóa có trong lần nạp."""
    import gzip
    from google.cloud import bigquery as bq

    name = "lich_su_dashboard"
    dest = dataset(args.bang_dich)
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != list(cot(name)):
            raise ValueError("Sai cấu trúc tệp lịch sử")
        rows = list(reader)
    if not all(hai_lop.kiem(r) for r in rows):
        raise ValueError("Sai phân tích hai lớp trong lịch sử")
    keys = {(r["ma"], r["ngay_du_lieu"]) for r in rows}
    if (
        len(rows) != len(keys)
        or len(keys) != 117 * 259
        or len({m for m, d in keys}) != 117
        or len({d for m, d in keys}) != 259
        or any(r["nguon"] != "dashboard" for r in rows)
    ):
        raise ValueError("Sai số mã, ngày hoặc nguồn lịch sử")
    print(f"Đã kiểm {len(keys)} dòng lịch sử")
    if args.chi_in:
        return 0
    client = bq.Client(project=args.du_an_chay or dest.split(".")[0])
    client.query("\n".join(nang_cap(dest))).result()
    table = bq.Table(dest + "._nap_" + uuid.uuid4().hex, schema=schema(name))
    table.expires = datetime.now(timezone.utc) + timedelta(hours=12)
    stage = dest + "." + table.table_id
    cols = list(cot(name))
    updates = ", ".join(f"{k}=b.{k}" for k in cols[3:])
    sql = f"""MERGE `{dest}.{name}` a USING `{stage}` b
      ON a.ma=b.ma AND a.ngay_du_lieu=b.ngay_du_lieu AND a.nguon=b.nguon
      WHEN MATCHED THEN UPDATE SET {updates}
      WHEN NOT MATCHED THEN INSERT ({', '.join(cols)}) VALUES ({', '.join('b.'+k for k in cols)})"""
    client.create_table(table)
    try:
        config = bq.LoadJobConfig(
            schema=schema(name),
            source_format="CSV",
            skip_leading_rows=1,
            write_disposition="WRITE_EMPTY",
        )
        with gzip.open(path, "rb") as f:
            client.load_table_from_file(f, stage, job_config=config).result()
        client.query(sql).result()
    finally:
        client.delete_table(stage, not_found_ok=True)
    return 0
