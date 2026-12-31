"""Nhận báo cáo và giả định của một mã, trả bảng dự phóng đã kiểm tra hoặc tính lại khi đầu vào thay đổi."""

import json
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd
from . import cong_ty_me, forecast


@lru_cache
def version():
    root = Path(__file__).parent
    files = sorted([*root.glob("*.py"), *root.glob("cau_hinh/*.json")])
    return [np.__version__, pd.__version__, {p.name: sha256(p.read_bytes()).hexdigest() for p in files}]


def checksum(key, model):
    raw = json.dumps(model, ensure_ascii=False, separators=(",", ":")).encode()
    return sha256(key + raw).hexdigest()


def tinh(folder, ma, family, years, policy, cache, so_acbs=None):
    if cache is None:
        return forecast(folder, ma, family, years, policy, so_acbs)
    # Mã công ty mẹ đang bật: băm cả BCTC công ty con, vì số dự phóng phụ thuộc vào chúng.
    ma_doc = [ma, *cong_ty_me.cong_ty_con(ma)]
    data = {p.name: sha256(p.read_bytes()).hexdigest() for m in ma_doc for p in folder.glob(f"{m.lower()}_*.csv")}
    key = json.dumps([version(), ma, family, years, policy, so_acbs, data], sort_keys=True).encode()
    path = cache / (sha256(key).hexdigest() + ".json")
    if path.is_file():
        try:
            record = json.loads(path.read_bytes())
            model = record["model"]
            if record["sha256"] == checksum(key, model):
                return model
        except (KeyError, TypeError, ValueError):
            pass  # Tệp dở dang hoặc sai định dạng. Tính lại từ dữ liệu đã chốt.
    result = forecast(folder, ma, family, years, policy, so_acbs)
    record = {"sha256": checksum(key, result), "model": result}
    cache.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=cache, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode())
            f.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
    return result
