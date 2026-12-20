"""Từ số liệu giả lập quanh ngày phát hành, kiểm tra giá trị sổ sách sau khi điều chỉnh."""

from acbs_dinh_gia.loi.bv_fiin import sua


def bao_cao(ngay, quy, von, cp):
    return dict(y=2024, q=quy, cre=ngay, pub=ngay, eq=von, mi=0, von=cp * 10000)


def test_bo_quen_tien_phat_hanh():
    bs = [bao_cao("2024-04-19", 1, 1_000_000, 100)]
    ts = {"2024-07-12": [120, None, None, 1, 10000], "2024-07-15": [120, None, None, 1, 8000]}
    assert sua(ts, bs)["2024-07-15"] == (10000, 8000, "bo_quen")


def test_cong_thua_va_bao_cao_cung_phien():
    bs = [bao_cao("2024-04-19", 1, 1_000_000, 100)]
    ts = {"2024-04-22": [100, None, None, 1, 12000]}
    assert sua(ts, bs)["2024-04-22"] == (10000, 12000, "cong_thua")
    bs.append(bao_cao("2024-04-22", 1, 1_200_000, 100))
    assert sua(ts, bs)["2024-04-22"] == (12000, 12000, "")
