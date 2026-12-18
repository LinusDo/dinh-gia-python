"""GoogleSQL chỉ đọc. Tên dataset được kiểm riêng, giá trị nằm trong tham số."""

import re

NGUON = "data-prod-cura.FIIN"
DICH = "YOUR_PROJECT.acbs_dinh_gia"


def dataset(name):
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]*\.[a-zA-Z_][a-zA-Z0-9_]*", name):
        raise ValueError("Cần tên dự án và dataset hợp lệ, cách nhau bằng dấu chấm.")
    return name
