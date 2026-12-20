# syntax=docker/dockerfile:1
# Đóng gói mã nguồn và thư viện thành image chạy lệnh định giá theo ngày.
FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Asia/Ho_Chi_Minh
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 tzdata \
    && rm -rf /var/lib/apt/lists/* && useradd -m -u 1099 acbs
WORKDIR /opt/dinh_gia
RUN --mount=type=bind,source=requirements.txt,target=/tmp/requirements.txt \
    python -m pip install --no-cache-dir -r /tmp/requirements.txt
COPY acbs_dinh_gia acbs_dinh_gia
USER acbs
CMD ["python","-m","acbs_dinh_gia","chay"]
