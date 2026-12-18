"""Giá công bố làm tròn tới trăm đồng, cùng cách F2 (G215): từ 50 đồng làm tròn lên."""
from decimal import Decimal, ROUND_HALF_UP


def tron_gia(value):
    """Giá mục tiêu công bố. Số chính xác giữ ở cột riêng để đối chiếu."""
    if value is None:
        return None
    return int(Decimal(str(value)).quantize(Decimal("1E2"), rounding=ROUND_HALF_UP))
