"""Nhận kết quả từng mã, chuẩn hoá bảy cột và ghi CSV hoặc BigQuery."""
import csv
import io
from .cau_hinh import dataset

COT = dict(ngay="DATE", ma="STRING", fa="FLOAT64", ta="FLOAT64",
           nam_du_phong="INT64", lnst_me_du_phong="FLOAT64", trang_thai="STRING")
LOI_DU_LIEU = "loi_du_lieu"


def dong(ngay, ma, fa, ta, lnst):
    status = ("thieu_fa" if fa is None else "thieu_ta" if ta is None
              else "thieu_du_phong" if lnst is None else "ok")
    return dict(ngay=ngay, ma=ma, fa=fa, ta=ta, nam_du_phong=int(ngay[:4]) + 1,
                lnst_me_du_phong=lnst, trang_thai=status)


def dong_loi(ngay, ma):
    """Dòng của mã không tính được vì thiếu hoặc sai dữ liệu: ba cột số để trống."""
    return dict(dong(ngay, ma, None, None, None), trang_thai=LOI_DU_LIEU)


def csv_bytes(rows):
    f = io.StringIO()
    w = csv.DictWriter(f, COT, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return f.getvalue().encode()


def tao_bang(target):
    fields = ", ".join(f"{k} {v}" for k, v in COT.items())
    return f"CREATE TABLE IF NOT EXISTS `{dataset(target)}.ket_qua` ({fields}) PARTITION BY ngay CLUSTER BY ma"


def ghi_bigquery(client, target, rows):
    from google.cloud import bigquery as bq

    values = [bq.StructQueryParameter(None, *(
        bq.ScalarQueryParameter(k, kind, r[k]) for k, kind in COT.items()
    )) for r in rows]
    param = bq.ArrayQueryParameter("rows", "STRUCT", values)
    updates = ", ".join(f"{k}=s.{k}" for k in COT if k not in ("ngay", "ma"))
    sql = f"""MERGE `{dataset(target)}.ket_qua` t USING UNNEST(@rows) s
    ON t.ngay=s.ngay AND t.ma=s.ma
    WHEN MATCHED THEN UPDATE SET {updates}
    WHEN NOT MATCHED THEN INSERT ({', '.join(COT)}) VALUES ({', '.join('s.' + k for k in COT)})"""
    client.query(sql, job_config=bq.QueryJobConfig(query_parameters=[param])).result()
