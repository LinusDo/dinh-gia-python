"""Đọc cấu hình của gói và kiểm tra tên dataset truyền vào từ dòng lệnh."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def doc(name):
    return json.loads((ROOT / (name + ".json")).read_bytes())


CFG = doc("loi/tham_so")
P = CFG["P"]
NHOM = CFG["fa_du_phong"]["nhom"]
KHOANG = (P["gia_min"], P["gia_max"])
NGOAI_LE = doc("loi/ngoai_le")

NGUON = "data-prod-cura.FIIN"


def dataset(name):
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]*\.[a-zA-Z_][a-zA-Z0-9_]*", name):
        raise ValueError("Cần tên dự án và dataset hợp lệ, cách nhau bằng dấu chấm.")
    return name
