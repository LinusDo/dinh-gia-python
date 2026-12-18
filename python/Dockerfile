FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYSPARK_PYTHON=/usr/local/bin/python TZ=Asia/Ho_Chi_Minh
RUN apt-get update && apt-get install -y --no-install-recommends tini procps libgomp1 libjemalloc2 tzdata \
    && rm -rf /var/lib/apt/lists/* && groupadd -g 1099 spark && useradd -m -u 1099 -g 1099 spark
WORKDIR /opt/dinh_gia
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY acbs_dinh_gia acbs_dinh_gia
COPY he_thong acbs_dinh_gia/he_thong
ENV PYTHONPATH=/opt/dinh_gia
USER spark
CMD ["python","-m","acbs_dinh_gia","chay"]
