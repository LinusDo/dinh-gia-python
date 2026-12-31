"""Phần cộng riêng của từng mã, khai ở `cong_rieng` trong tham_so.json. Đơn vị đồng/cổ phiếu.

Dùng khi một khoản lợi ích chắc chắn của cổ đông chưa nằm trong vốn chủ nên định giá theo P/B bỏ sót. Cộng thẳng vào FA, không nhân bội số.
Hiện chỉ có STB: phần lợi nhuận có thể thu về từ khoản nợ được bảo đảm bằng 32,1% cổ phần STB, đã trích lập đủ.
"""
import logging

from ..cau_hinh import CFG
from .so_lieu import num

LOG = logging.getLogger(__name__)
DUNG_SAI = 0.001  # số cổ phiếu lệch không quá 0,1% thì coi như chưa đổi


def dong(ma, ngay, so_cp, bang=None):
    """Số đồng cộng cho một cổ phiếu ở ngày tính; 0 khi mã không khai hoặc ngoài thời hạn."""
    r = (CFG["cong_rieng"] if bang is None else bang).get(ma)
    if not r or not r["bat"] or ngay < r["tu_ngay"] or (r["den_ngay"] and ngay > r["den_ngay"]):
        return 0
    n = num(so_cp)
    if not n or n <= 0:
        return 0
    goc = r["so_cp_goc"]
    # Tổng giá trị khoản thu hồi không đổi, nên số đồng mỗi cổ phiếu giảm khi công ty chia thêm cổ phiếu.
    return r["dong_mot_cp"] if abs(n / goc - 1) <= DUNG_SAI else r["dong_mot_cp"] * goc / n


def cong(fa, ma, ngay, so_cp):
    them = dong(ma, ngay, so_cp) if fa is not None else 0
    if them:
        LOG.info("%s cộng riêng %.0f đồng vào FA", ma, them)
    return fa + them if them else fa
