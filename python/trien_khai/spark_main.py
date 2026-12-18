"""Điểm vào trên driver Spark. Tệp mô hình và thư viện nằm trong image."""

import json
import os
import sys


def main():
    sys.path.insert(0, "/opt/dinh_gia")
    from acbs_dinh_gia.__main__ import main as run
    from pyspark.sql import SparkSession

    def get(k):
        return json.loads(os.environ["BIGQUERY_PROC_PARAM." + k])

    spark = SparkSession.builder.appName("acbs-dinh-gia").getOrCreate()
    try:
        args = [
            "chay",
            "--ngay",
            get("ngay"),
            "--ma",
            get("ma"),
            "--bang-nguon",
            "{NGUON}",
            "--bang-dich",
            "{DICH}",
            "--du-an-chay",
            "{DU_AN}",
        ]
        if run(args):
            raise RuntimeError("Có lỗi khi tính hoặc ghi dữ liệu. Kiểm tra nhật ký theo mã.")
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
