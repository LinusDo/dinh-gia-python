-- Đã đối chiếu cú pháp với tài liệu GoogleSQL. Chưa tạo hoặc gọi trên BigQuery.
CREATE OR REPLACE PROCEDURE `{DICH}.chay_python`(ngay DATE, ma STRING)
WITH CONNECTION `{DU_AN}.{VUNG_BQ}.{KET_NOI}`
OPTIONS (
  engine="SPARK",
  runtime_version="2.2",
  container_image="{IMAGE}",
  main_file_uri="gs://{BUCKET}/acbs/{BAN}/spark_main.py"
)
LANGUAGE PYTHON;

-- CALL `{DICH}.chay_python`(DATE '2026-12-08','HPG,VCB');
