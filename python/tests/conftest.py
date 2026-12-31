"""Đồ dùng chung cho các bài kiểm thử."""
from pathlib import Path
from zipfile import ZipFile

import pytest

from acbs_dinh_gia.__main__ import MAU

MAU_5 = Path(__file__).parent / "mau"


@pytest.fixture(scope="session")
def mau5(tmp_path_factory):
    """Thư mục đã giải nén mẫu 5 mã ngày 08/12/2026, mỗi mã một thư mục con. Không sửa trực tiếp."""
    root = tmp_path_factory.mktemp("mau5")
    with ZipFile(MAU_5 / "dau_vao.zip") as z:
        z.extractall(root)
    return root


@pytest.fixture(scope="session")
def mau117(tmp_path_factory):
    """Thư mục đã giải nén mẫu 117 mã ngày 08/12/2026, mỗi mã một thư mục con. Không sửa trực tiếp."""
    root = tmp_path_factory.mktemp("mau117")
    with ZipFile(MAU / "dau_vao.zip") as z:
        z.extractall(root)
    return root
