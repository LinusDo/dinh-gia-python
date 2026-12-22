"""Chọn tệp trạng thái theo lệnh. Chỉ tiến trình chính ghi sau khi đã xuất thành công cả lô."""
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .cau_hinh import CFG


def duong_dan(a):
    cfg = CFG.get("update_thuat_toan") or {}
    if a.lenh != "chay" or not cfg.get("bat"):
        return None
    if not any(cfg[k]["bat"] for k in ("doi_nhieu", "giu_gia_tri")):
        return None
    if a.trang_thai:
        if a.dich == "csv" and a.trang_thai.resolve() == (a.thu_muc_dich / "ket_qua.csv").resolve():
            raise ValueError("Tệp trạng thái trùng tệp kết quả")
        return a.trang_thai
    if a.dich == "bigquery":
        return Path.home() / ".acbs_dinh_gia" / (a.bang_dich + ".json")


def ghi(tep, so):
    tep.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=tep.parent, delete=False) as f:
        tam = Path(f.name)
        try:
            f.write(json.dumps(so, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())
            f.close()
            tam.replace(tep)
        finally:
            tam.unlink(missing_ok=True)
