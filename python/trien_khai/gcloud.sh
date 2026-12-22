#!/usr/bin/env bash
# Dùng cấu hình Google Cloud từ biến môi trường để dựng image hoặc tạo job và lịch chạy.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${DU_AN:?Cần đặt DU_AN}" "${VUNG:?Cần đặt VUNG của Cloud Run và kho image}"
DATASET=${DATASET:-acbs_dinh_gia}
NGUON=${NGUON:-data-prod-cura.FIIN}
DICH="$DU_AN.$DATASET"
BAN=${BAN:-3.4.2}
KHO=${KHO:-acbs}
JOB=${JOB:-acbs-dinh-gia}
IMAGE="$VUNG-docker.pkg.dev/$DU_AN/$KHO/$JOB:$BAN"
case "${1:-}" in
  build)
    ctx=$(mktemp -d)
    trap 'rm -rf "$ctx"' EXIT
    cp -R Dockerfile requirements.txt .dockerignore acbs_dinh_gia "$ctx/"
    cat > "$ctx/build.yaml" <<EOF
steps:
- name: gcr.io/cloud-builders/docker
  env: ['DOCKER_BUILDKIT=1']
  args: ['build', '-t', '$IMAGE', '.']
images: ['$IMAGE']
EOF
    gcloud builds submit --project="$DU_AN" --config="$ctx/build.yaml" "$ctx"
    ;;
  run)
    : "${TAI_KHOAN:?Cần email tài khoản chạy job}" "${LICH:?Cần email tài khoản gọi lịch}"
    # Máy Cloud Run tạo mới mỗi lần chạy. Không gắn kho thì mất tín hiệu quý và FA đủ dự phóng của ngày trước.
    LUU=() DOI=""
    if [ -n "${KHO_TRANG_THAI:-}" ]; then
      LUU=("--add-volume=mount-path=/so,type=cloud-storage,bucket=$KHO_TRANG_THAI,mount-options=uid=1099;gid=1099")
      DOI=",--trang-thai,/so/$DICH.json"
    else
      echo 'Cảnh báo: chưa đặt KHO_TRANG_THAI, trạng thái theo mã sẽ mất sau mỗi lần chạy.' >&2
    fi
    gcloud run jobs deploy "$JOB" --project="$DU_AN" --region="$VUNG" --image="$IMAGE" \
      --service-account="$TAI_KHOAN" --tasks=1 --max-retries=1 --task-timeout=3600s --cpu=2 --memory=4Gi \
      --command=python --args="-m,acbs_dinh_gia,chay,--song-song,2,--bang-nguon,$NGUON,--bang-dich,$DICH$DOI" ${LUU[@]+"${LUU[@]}"}
    gcloud run jobs add-iam-policy-binding "$JOB" --project="$DU_AN" --region="$VUNG" \
      --member="serviceAccount:$LICH" --role=roles/run.invoker
    action=create
    if gcloud scheduler jobs describe "$JOB" --project="$DU_AN" --location="$VUNG" >/dev/null 2>&1; then action=update; fi
    gcloud scheduler jobs "$action" http "$JOB" --location="$VUNG" --project="$DU_AN" \
      --schedule="${CRON:-30 18 * * 1-5}" --time-zone=Asia/Ho_Chi_Minh \
      --uri="https://run.googleapis.com/v2/projects/$DU_AN/locations/$VUNG/jobs/$JOB:run" \
      --http-method=POST --oauth-service-account-email="$LICH" --message-body='{}'
    ;;
  *) echo 'Chọn build hoặc run.' >&2; exit 2 ;;
esac
