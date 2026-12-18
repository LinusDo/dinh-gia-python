# Triển khai trên Google Cloud

Cả hai cách dùng chung mã và thư viện trong [Dockerfile](../Dockerfile). Thực hiện lệnh từ thư mục `python/`. Các tệp lệnh đã được kiểm tra tại máy. **Chưa dựng image, tạo tài nguyên, tạo thủ tục hoặc gọi thử trên Google Cloud.** Nên dùng dataset kiểm thử riêng cho lần đầu.

## Chuẩn bị

Cài Google Cloud CLI có `gcloud` và `bq`, đăng nhập bằng tài khoản triển khai. Bật BigQuery, Cloud Build và Artifact Registry. Với cách chạy theo lịch, bật thêm Cloud Run và Cloud Scheduler. Với Spark, bật BigQuery Connection, Dataproc và Cloud Storage. Chuẩn bị dataset đích cùng vị trí với nguồn, kho Docker của Artifact Registry, tài khoản chạy và các tài nguyên riêng của cách triển khai đã chọn.

| Danh tính | Quyền và phạm vi |
|---|---|
| Tài khoản chạy Cloud Run Job hoặc tài khoản gắn với kết nối Spark | `roles/bigquery.dataViewer` trên dataset nguồn, gồm quyền đọc INFORMATION_SCHEMA.COLUMNS, `roles/bigquery.dataEditor` trên dataset đích dành riêng cho ứng dụng và `roles/bigquery.jobUser` trên dự án chạy truy vấn. Cần tạo, nạp và dọn bảng trung gian. |
| Tài khoản gọi lịch | Chỉ cần `roles/run.invoker` trên job. Tệp lệnh cấp quyền này khi triển khai. Giữ quyền mặc định của tác nhân dịch vụ Cloud Scheduler. |
| Tài khoản dựng image | Quyền ghi vào kho chỉ định và quyền đọc nguồn bản dựng, ghi nhật ký của Cloud Build. |
| Người triển khai Cloud Run | Quyền gửi bản dựng, triển khai và đặt IAM cho job, tạo hoặc cập nhật lịch, cùng `iam.serviceAccounts.actAs` trên hai tài khoản liên quan. |
| Người tạo hoặc thay thủ tục | `bigquery.routines.create`, quyền cập nhật khi thay thủ tục, `bigquery.connections.delegate`, `bigquery.jobs.create` và quyền ghi tệp vào thư mục Cloud Storage được chọn. |
| Người gọi thủ tục | `bigquery.routines.get`, `bigquery.connections.use` và `bigquery.jobs.create`. |

Với Spark, cấp cho tài khoản của kết nối quyền đọc tệp chính trên Cloud Storage và quyền đọc image trong kho tương ứng. Nếu dùng kho khác dự án, kiểm tra cả quyền tải image của tác nhân dịch vụ thực thi. Đối chiếu [quyền và cách truyền tham số Spark](https://docs.cloud.google.com/bigquery/docs/spark-procedures) và [cách chuẩn bị container Spark](https://docs.cloud.google.com/managed-spark/docs/guides/custom-containers).

Thay các giá trị mẫu trước khi chạy. `VUNG` phải hỗ trợ các dịch vụ đã chọn. `VUNG_BQ` là vị trí của dataset và kết nối. Khi thay mã, đặt thẻ `BAN` mới và dựng lại image.

```bash
export DU_AN=YOUR_PROJECT DATASET=acbs_dinh_gia NGUON=data-prod-cura.FIIN
export VUNG=asia-southeast1 KHO=acbs JOB=acbs-dinh-gia BAN=d4bdc9c
bash trien_khai/gcloud.sh build
```

## Cloud Run Job và Cloud Scheduler

Tạo trước hai tài khoản dịch vụ trong dự án. Tài khoản chạy lịch dùng OAuth để gọi API chạy job theo [hướng dẫn của Cloud Scheduler](https://docs.cloud.google.com/run/docs/execute/jobs-on-schedule).

```bash
export TAI_KHOAN="dinh-gia@$DU_AN.iam.gserviceaccount.com"
export LICH="goi-lich@$DU_AN.iam.gserviceaccount.com"
export CRON='30 18 * * 1-5'
bash trien_khai/gcloud.sh run
gcloud run jobs execute "$JOB" --project="$DU_AN" --region="$VUNG" --wait
```

Lệnh `run` triển khai hoặc cập nhật job và lịch. Mặc định chạy một tác vụ cho cả danh mục vào 18 giờ 30 từ thứ Hai đến thứ Sáu theo giờ Việt Nam, thử lại tối đa một lần. Đổi lịch cho phù hợp thời điểm nguồn chốt dữ liệu. Lệnh `execute` chạy ngay, có ghi kết quả ngày hiện tại. Kiểm tra nhật ký của lần thực thi ngay cả khi Scheduler đã gọi API thành công.

## Thủ tục Spark lưu trong BigQuery

Dùng kết nối loại Spark có sẵn. `KET_NOI` chỉ là tên kết nối. `BUCKET` chỉ là tên bucket. Tệp lệnh tải [điểm vào Python](spark_main.py) lên Cloud Storage, thay biến trong [câu lệnh tạo thủ tục](spark.sql) rồi gửi qua `bq`. Cú pháp theo [GoogleSQL CREATE PROCEDURE](https://docs.cloud.google.com/bigquery/docs/reference/standard-sql/data-definition-language#create_procedure_statement).

```bash
export VUNG_BQ=asia-southeast1 KET_NOI=spark_dinh_gia BUCKET=YOUR_BUCKET
bash trien_khai/gcloud.sh spark
```

Ví dụ gọi trong BigQuery sau khi thay tên dự án và dataset.

```sql
CALL `YOUR_PROJECT.acbs_dinh_gia.chay_python`(CURRENT_DATE('Asia/Ho_Chi_Minh'), 'HPG,VCB');
```

Thủ tục dùng `main_file_uri` trỏ đến tệp trong bucket. Driver Spark đọc hai tham số JSON, chạy gói từ image rồi báo lỗi nếu lệnh trả mã khác 0. Việc tính từng mã diễn ra trên driver, chưa phân phối qua các executor. Hai cách triển khai mặc định chỉ sử dụng dữ liệu BigQuery và cấu hình đóng trong image. Với khoản một lần hoặc đổi phạm vi cần xác nhận, ghi hồ sơ vào bảng `xac_nhan_thu_cong` ở đích trước khi chạy.

## Kiểm tra sau triển khai

Chạy hai lần với cùng ngày và cùng mã, sau đó chạy lại riêng HPG. Truy vấn sau phải trả đúng một dòng cho mỗi mã đã thành công. Kiểm tra thêm số dòng của VCB và thời điểm ghi VCB sau khi chỉ chạy HPG. Cột `co` cho biết có dùng đủ hai thành phần hay không.

```sql
SELECT ma, ngay_du_lieu, COUNT(*) AS so_dong, MAX(chay_luc) AS lan_cuoi,
       ANY_VALUE(gia_muc_tieu) AS muc_tieu, ANY_VALUE(TO_JSON_STRING(co)) AS canh_bao
FROM `YOUR_PROJECT.acbs_dinh_gia.gia_muc_tieu`
WHERE ngay_du_lieu = CURRENT_DATE('Asia/Ho_Chi_Minh') AND ma IN ('HPG','VCB')
GROUP BY ma, ngay_du_lieu;
```

Với bảng dọc, kiểm tra trùng theo `ma, ngay_du_lieu, ky, loai_ky, chi_tieu`. Khi chạy bù, xác nhận `anh_gia` có bản lưu tại từng ngày. Tránh đặt hai lịch cùng ghi vào một tập mã.
