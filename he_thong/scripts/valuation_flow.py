"""valuation_flow — node dinh-gia (lô 39, 02/12/2026, PROVISIONAL; chủ dự án chốt: dự phóng trước, định giá sau, vai định giá làm trọn
FA + TA). Cùng thư viện và cùng trạng thái Z2 với forecast_flow (state/<sid>/z2.json): node du-phong đã dự phóng (op start của
forecast_flow), node này định giá.

stdin: {"snapshot_id", "op" (start | choose | doc), "choice" (op choose)}.
- op start: số so sánh nhóm (gói ZT-71 sa-dinh-gia, chỉ pc.* và scores.json, không FA2), cờ thị trường, độ rẻ so với rổ; lượt L1 thì bảng
  đo của công cụ định giá, thực đơn ngành, `tinh_huong`, `thu_tu_xet`, chờ op choose; chứng khoán, bảo hiểm, bất động sản thì định giá
  không dự phóng ngay (code tính, có giá mục tiêu và bài Định giá). Dự phóng chưa xong: từ chối DU_PHONG_CHUA_XONG (không có giá, B10).
- op choose: agent chọn đúng 1 phương pháp (luật thực đơn, thứ tự xét, LECH_THU_TU), kèm `reason`, `phan_bien`, `nhan_dinh` (tuỳ chọn);
  công cụ tính FA3, giá 12 tháng theo C1F2-tối ưu và tỷ trọng kỹ thuật trong tham-so-v2.json, nhãn theo điểm, dựng bài Định giá (vai dinh-gia).
- op doc: dựng lại bài Định giá từ trạng thái, không gọi mô hình.
"""
import sys

import forecast_flow
from lib.runtime import main

REQUIRED = ["snapshot_id", "op"]


def valuation_flow(args):
    return forecast_flow.valuation_flow(args)


if __name__ == "__main__":
    sys.exit(main("valuation_flow", valuation_flow, REQUIRED))
