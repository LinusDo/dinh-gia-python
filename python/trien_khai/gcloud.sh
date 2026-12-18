#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${DU_AN:?Cần đặt DU_AN}" "${VUNG:?Cần đặt VUNG của Cloud Run và kho image}"
DATASET=${DATASET:-acbs_dinh_gia}
NGUON=${NGUON:-data-prod-cura.FIIN}
DICH="$DU_AN.$DATASET"
BAN=${BAN:-d4bdc9c}
KHO=${KHO:-acbs}
JOB=${JOB:-acbs-dinh-gia}
IMAGE="$VUNG-docker.pkg.dev/$DU_AN/$KHO/$JOB:$BAN"
case "${1:-}" in
  build)
    ctx=$(mktemp -d)
    trap 'rm -rf "$ctx"' EXIT
    cp -R Dockerfile requirements.txt .dockerignore acbs_dinh_gia ../he_thong "$ctx/"
    gcloud builds submit --project="$DU_AN" --tag="$IMAGE" "$ctx"
    ;;
  run)
    : "${TAI_KHOAN:?Cần email tài khoản chạy job}" "${LICH:?Cần email tài khoản gọi lịch}"
    gcloud run jobs deploy "$JOB" --project="$DU_AN" --region="$VUNG" --image="$IMAGE" \
      --service-account="$TAI_KHOAN" --tasks=1 --max-retries=1 --task-timeout=3600s --cpu=2 --memory=4Gi \
      --command=python --args="-m,acbs_dinh_gia,chay,--ma,tat-ca,--bang-nguon,$NGUON,--bang-dich,$DICH"
    gcloud run jobs add-iam-policy-binding "$JOB" --project="$DU_AN" --region="$VUNG" \
      --member="serviceAccount:$LICH" --role=roles/run.invoker
    action=create
    if gcloud scheduler jobs describe "$JOB" --project="$DU_AN" --location="$VUNG" >/dev/null 2>&1; then action=update; fi
    gcloud scheduler jobs "$action" http "$JOB" --location="$VUNG" --project="$DU_AN" \
      --schedule="${CRON:-30 18 * * 1-5}" --time-zone=Asia/Ho_Chi_Minh \
      --uri="https://run.googleapis.com/v2/projects/$DU_AN/locations/$VUNG/jobs/$JOB:run" \
      --http-method=POST --oauth-service-account-email="$LICH" --message-body='{}'
    ;;
  spark)
    : "${VUNG_BQ:?Cần vị trí BigQuery}" "${KET_NOI:?Cần tên kết nối Spark}" "${BUCKET:?Cần tên bucket}"
    render() {
      sed -e "s|{DU_AN}|$DU_AN|g" -e "s|{VUNG_BQ}|$VUNG_BQ|g" -e "s|{KET_NOI}|$KET_NOI|g" \
          -e "s|{IMAGE}|$IMAGE|g" -e "s|{BUCKET}|$BUCKET|g" -e "s|{BAN}|$BAN|g" \
          -e "s|{NGUON}|$NGUON|g" -e "s|{DICH}|$DICH|g" "$1"
    }
    render trien_khai/spark_main.py | gcloud storage cp - "gs://$BUCKET/acbs/$BAN/spark_main.py" --project="$DU_AN"
    render trien_khai/spark.sql | bq --location="$VUNG_BQ" --project_id="$DU_AN" query --use_legacy_sql=false
    ;;
  *) echo 'Chọn build, run hoặc spark.' >&2; exit 2 ;;
esac
