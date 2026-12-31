"""Năm luật chỉnh giả định quý: mỗi luật một mã thật của mẫu 08/12/2026, khoá tắt, và các ca thiếu dữ liệu giữ số L1."""
import csv
import shutil

import pytest

from acbs_dinh_gia.du_phong import forecast, luat_du_phong as luat
from acbs_dinh_gia.du_phong.bat_thuong import detect
from acbs_dinh_gia.du_phong.du_lieu import History, config, data_contract, period_days, shift_label
from acbs_dinh_gia.du_phong.nam import Template, annual
from acbs_dinh_gia.du_phong.quy import make_plan, quarter_defaults
from acbs_dinh_gia.loi import mo_hinh
from chup_moc import tat_luat_du_phong

NAM_LUAT = ("co_dong_thieu_so", "thu_dich_vu", "du_phong_quy_4", "von_luu_dong", "tra_no_theo_da")


@pytest.fixture
def chi_bat(monkeypatch):
    """Tắt cả năm luật rồi bật lại các luật được nêu."""
    cfg = config("luat_du_phong")

    def dat(*ten):
        for k in NAM_LUAT:
            monkeypatch.setitem(cfg[k], "bat", k in ten)

    return dat


def gia_dinh_quy(folder, ma, nhom):
    """(lịch sử, lịch kỳ, giả định quý) trước bước tính từng kỳ."""
    tpl, h = Template(nhom), History(folder, ma, nhom)
    plan = make_plan(h, h.origin, 5)
    items = detect(h, tpl.one_off)
    out = quarter_defaults(h, plan, tpl, annual(h, tpl, plan, items), items)
    return h, plan, {k: v.values for k, v in out.items()}


def truoc_sau(chi_bat, folder, ma, nhom, ten):
    chi_bat()
    truoc = gia_dinh_quy(folder, ma, nhom)[2]
    chi_bat(ten)
    h, plan, sau = gia_dinh_quy(folder, ma, nhom)
    return h, plan, truoc, sau, {k for k in truoc if truoc[k] != sau[k]}


def du_lieu(mau117, ma):
    return mau117 / ma / "qm/data"


def ban_sao(mau117, tmp_path, ma):
    return shutil.copytree(du_lieu(mau117, ma), tmp_path / ma)


def sua_csv(path, ham):
    """Ghi lại CSV, `ham(dòng)` trả dòng mới hoặc None để bỏ dòng."""
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        rows, cot = [r for r in map(ham, reader) if r is not None], reader.fieldnames
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, cot)
        w.writeheader()
        w.writerows(rows)


def test_mac_dinh_bat_ca_nam():
    cfg = config("luat_du_phong")
    assert {k for k, v in cfg.items() if isinstance(v, dict)} == set(NAM_LUAT)
    assert all(cfg[k]["bat"] is True and cfg[k]["y_nghia"] for k in NAM_LUAT)
    with tat_luat_du_phong():
        assert not any(cfg[k]["bat"] for k in NAM_LUAT) and not config("bao_cao_acbs")["bat"]
    assert all(cfg[k]["bat"] for k in NAM_LUAT)


def test_co_dong_thieu_so_theo_tong_bon_quy(mau117, chi_bat):
    h, plan, truoc, sau, doi = truoc_sau(chi_bat, du_lieu(mau117, "TCB"), "TCB", "bank", "co_dong_thieu_so")
    assert doi == {"minority_share"}
    is_ = h.flows("IS").iloc[-4:]
    assert sau["minority_share"] == pytest.approx([-is_["ISA21"].sum() / is_["ISA20"].sum()] * len(plan.quarters))


def test_thu_dich_vu_di_dan(mau117, chi_bat):
    h, plan, truoc, sau, doi = truoc_sau(chi_bat, du_lieu(mau117, "VIB"), "VIB", "bank", "thu_dich_vu")
    assert doi == {"fee_to_loans"}
    cuoi = Template("bank").metrics(h, plan.q_origin, False).series("fee_to_loans").iloc[-1]
    cu, moi = truoc["fee_to_loans"], sau["fee_to_loans"]
    assert moi == pytest.approx([cu[i] + (cuoi - cu[i]) / 2 ** (i + 1) for i in range(len(cu))])


def test_thu_dich_vu_vua_nhay_vot_thi_giu(mau117, chi_bat):
    # Thu dịch vụ của STB hai quý gần nhất gấp hơn hai lần bốn quý trước đó.
    assert truoc_sau(chi_bat, du_lieu(mau117, "STB"), "STB", "bank", "thu_dich_vu")[4] == set()


def test_du_phong_quy_4(mau117, chi_bat):
    h, plan, truoc, sau, doi = truoc_sau(chi_bat, du_lieu(mau117, "VIB"), "VIB", "bank", "du_phong_quy_4")
    assert plan.quarters[0] == "2026Q4" and doi == {"credit_cost"}
    assert h.no_nhom_2_den_5("2026Q3") > 1.05 * h.no_nhom_2_den_5("2026Q2") > 0
    cuoi = Template("bank").metrics(h, plan.q_origin, False).series("credit_cost").iloc[-1]
    cu, moi = truoc["credit_cost"], sau["credit_cost"]
    assert moi[0] == pytest.approx((cu[0] + cuoi) / 2) and moi[1:] == cu[1:]


def test_quy_toi_khong_phai_quy_4_thi_giu(mau117, tmp_path, chi_bat):
    folder = ban_sao(mau117, tmp_path, "VIB")
    for p in folder.glob("vib_*.csv"):
        nam, ky = ("YearReport", "LengthReport") if "notes" in p.name else ("YEAR_REPORT", "LENGTH_REPORT")
        sua_csv(p, lambda r: None if r[nam] == "2026" and r[ky] in ("3", "9") else r)
    _, plan, _, _, doi = truoc_sau(chi_bat, folder, "VIB", "bank", "du_phong_quy_4")
    assert plan.quarters[0] == "2026Q3" and doi == set()


@pytest.mark.parametrize("cach", ["khong_co_tep", "thieu_mot_quy", "thieu_cot", "so_trong", "sai_ma"])
def test_thieu_thuyet_minh_thi_giu_so_l1(cach, mau117, tmp_path, chi_bat, caplog):
    folder = ban_sao(mau117, tmp_path, "VIB")
    tep = folder / "vib_notes.csv"
    if cach == "khong_co_tep":
        tep.unlink()
    elif cach == "thieu_mot_quy":
        sua_csv(tep, lambda r: None if r["YearReport"] == "2026" and r["LengthReport"] in ("2", "6") else r)
    elif cach == "thieu_cot":
        tep.write_text(tep.read_text(encoding="utf-8-sig").replace("NOB43", "NOB_LA", 1), encoding="utf-8")
    elif cach == "so_trong":
        sua_csv(tep, lambda r: dict(r, NOB41="", NOB42="", NOB43="", NOB44=""))
    else:
        sua_csv(tep, lambda r: dict(r, Ticker="ABC"))
    _, _, truoc, sau, doi = truoc_sau(chi_bat, folder, "VIB", "bank", "du_phong_quy_4")
    assert doi == set()
    assert ("Bỏ thuyết minh vib_notes.csv" in caplog.text) == (cach in ("thieu_cot", "sai_ma"))
    # Cả mô hình vẫn ra bảng như khi tắt luật.
    co = forecast(folder, "VIB", "bank", 5, None)
    chi_bat()
    assert forecast(folder, "VIB", "bank", 5, None) == co


def test_no_nhom_2_den_5_lay_ky_dai_nhat_co_so(mau117, tmp_path):
    folder = ban_sao(mau117, tmp_path, "VCB")
    goc = History(folder, "VCB", "bank").no_nhom_2_den_5("2026Q3")
    # Báo cáo chín tháng để trống một nhóm nợ thì nhóm đó lấy từ báo cáo quý III.
    sua_csv(folder / "vcb_notes.csv", lambda r: dict(r, NOB42="") if (r["YearReport"], r["LengthReport"]) == ("2026", "9") else r)
    h = History(folder, "VCB", "bank")
    assert h.no_nhom_2_den_5("2026Q3") == goc == (4994510 + 2571437 + 1657212 + 8588936) * 1e6
    assert h.no_nhom_2_den_5("2009Q1") is None


def test_von_luu_dong_theo_bon_quy(mau117, chi_bat):
    h, plan, truoc, sau, doi = truoc_sau(chi_bat, du_lieu(mau117, "HPG"), "HPG", "nonfinancial", "von_luu_dong")
    assert doi == {"dso_days", "dio_days", "dpo_days"}
    thu, phai_thu = h.flows("IS")["ISA3"], h.flows("BS")["BSA9"]
    quy = [shift_label("2026Q3", -i) for i in range(7)][::-1]
    moi_ngay = {q: thu[quy[i - 3:i + 1]].sum() / sum(map(period_days, quy[i - 3:i + 1])) for i, q in enumerate(quy) if i > 2}
    so_ngay = [phai_thu[q] / x for q, x in moi_ngay.items()]
    # Quý tới: số ngày đi nửa đường từ quý gần nhất về bình quân bốn quý, nhân mức doanh thu bốn quý.
    q4 = thu["2025Q4"] * (1 + sau["revenue_yoy_growth"][0])
    bon_quy = (thu[["2026Q1", "2026Q2", "2026Q3"]].sum() + q4) / 365
    phai_thu_q4 = (so_ngay[-1] + sum(so_ngay) / 4) / 2 * bon_quy
    assert sau["dso_days"][0] * q4 / 92 == pytest.approx(phai_thu_q4)


def test_von_luu_dong_khong_ap_cho_bat_dong_san(mau117, chi_bat):
    assert truoc_sau(chi_bat, du_lieu(mau117, "VHM"), "VHM", "real_estate", "von_luu_dong")[4] == set()


def test_von_luu_dong_doanh_thu_am_thi_giu(mau117, tmp_path, chi_bat):
    folder = ban_sao(mau117, tmp_path, "HPG")
    sua_csv(folder / "hpg_is.csv", lambda r: dict(r, ISA3="-1") if (r["YEAR_REPORT"], r["LENGTH_REPORT"]) == ("2025", "4") else r)
    assert truoc_sau(chi_bat, folder, "HPG", "nonfinancial", "von_luu_dong")[4] == set()


def test_tra_no_theo_da(mau117, chi_bat):
    folder = du_lieu(mau117, "HHV")

    def bang():
        doc = forecast(folder, "HHV", "nonfinancial", 5, None)
        return {k: {r["line_id"]: dict(zip(doc[k]["columns"], r["values"])) for r in doc[k]["rows"]} for k in ("annual", "quarterly")}

    chi_bat()
    truoc = bang()["annual"]["total_debt"]
    chi_bat("tra_no_theo_da")
    h, moi = History(folder, "HHV", "nonfinancial"), bang()
    da = luat.da_tra_no(h, "2026Q3")
    assert -0.05 <= da < 0
    no = [float(moi["quarterly"]["total_debt"][k]) for k in ("2026Q3 A", "2026Q4 F", "2027Q1 F")]
    assert no[0] > no[1] > no[2]
    assert float(moi["annual"]["total_debt"]["2027 F"]) < float(truoc["2027 F"])
    # Bảng cân đối vẫn khớp và số trả nợ nằm trong dòng tiền tài chính.
    q = moi["quarterly"]
    assert abs(float(q["balance_residual"]["2026Q4 F"])) < 1e-3
    assert float(q["borrowings_repaid"]["2026Q4 F"]) < 0


def test_no_khong_giam_deu_thi_giu(mau117, tmp_path, chi_bat):
    chi_bat("tra_no_theo_da")
    assert luat.da_tra_no(History(du_lieu(mau117, "HPG"), "HPG", "nonfinancial"), "2026Q3") == 0
    folder = ban_sao(mau117, tmp_path, "HHV")
    # Thiếu một trong chín số dư quý.
    sua_csv(folder / "hhv_bs.csv", lambda r: None if (r["YEAR_REPORT"], r["LENGTH_REPORT"]) == ("2025", "2") else r)
    h = History(folder, "HHV", "nonfinancial")
    assert luat.da_tra_no(h, "2026Q3") == 0 and luat.da_tra_no(h, "2025") == 0


def test_so_no_tra_trong_ky():
    # Một quý 365/4 ngày trả đúng 2% của 1.000, nhưng không quá phần tiền trên mức tối thiểu.
    quy = 365 / 4
    assert luat.tra_no(-0.02, 1000, 500, 100, quy) == pytest.approx(20)
    assert luat.tra_no(-0.02, 1000, 110, 100, quy) == pytest.approx(10)
    assert luat.tra_no(-0.02, 1000, 90, 100, quy) == 0
    assert luat.tra_no(-0.02, 0, 500, 100, quy) == luat.tra_no(0.0, 1000, 500, 100, quy) == luat.tra_no(None, 1000, 500, 100, quy) == 0


def test_bigquery_loi_bang_thuyet_minh_van_chay(tmp_path, caplog):
    def query(sql):
        if "STX_FSC_NOTEBANK" in sql:
            raise PermissionError("Không có quyền")
        return [dict(YEAR_REPORT=2025, LENGTH_REPORT=5)]

    contract = data_contract("bank")
    mo_hinh._fetch(query, "VCB", contract, "2026-12-08", tmp_path)
    assert {p.name for p in tmp_path.iterdir()} == {"vcb_is.csv", "vcb_bs.csv"}
    assert "Không lấy được STX_FSC_NOTEBANK của VCB: PermissionError" in caplog.text
    # Bảng bắt buộc lỗi thì vẫn dừng.
    with pytest.raises(PermissionError):
        mo_hinh._fetch(lambda sql: query("STX_FSC_NOTEBANK"), "VCB", contract, "2026-12-08", tmp_path)


def test_bigquery_ghi_tep_thuyet_minh(tmp_path):
    dong = dict(NoteBankId=1, Ticker="VCB", YearReport=2026, LengthReport=3, NOB41=1.0, NOB42=None)
    sau_ngay = dict(dong, LengthReport=4)
    mo_hinh._fetch(lambda sql: [dong, sau_ngay], "VCB", {"STX_FSC_NOTEBANK": data_contract("bank")["STX_FSC_NOTEBANK"]},
                   "2026-12-08", tmp_path)
    with (tmp_path / "vcb_notes.csv").open() as f:
        (r,) = csv.DictReader(f)
    assert (r["YearReport"], r["LengthReport"], r["NOB41"], r["NOB42"]) == ("2026", "3", "1.0", "")
