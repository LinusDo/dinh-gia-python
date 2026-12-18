"""Dựng Dự phóng và Định giá từ trạng thái Z2. Định giá nhận lựa chọn của mô hình hoặc dùng P/B lịch sử theo ngành."""
import csv
from datetime import date, timedelta
import json
import math
import os
import re
import sys

from lib import chu_noi_bo, co_thi_truong, config, dong_luc, job, nhan_diem, phien_ban, phu_thi_truong, qm, so_sanh_nhom, sync, z2, z2doc, ztools
from lib import khong_du_phong as kdp, fa_du_phong
from lib.dinh_gia_v2 import CFG
from lib.envelope import envelope, fail, raw_ok, refuse
from lib.gate import BANNED
from lib.qm import DO_THEM_G
from lib.runtime import main

REQUIRED = ["snapshot_id", "op"]
CHOOSE_HINT = ("Đọc forecast, menu, market, beta_2y, thuc_don_nganh: chọn ĐÚNG 1 phương pháp available nằm trong thuc_don_nganh.cho_phep "
               "(thực đơn của ngành; không trộn nhiều phương pháp), weight 1 "
               "(bỏ trống thì coi là 1), bội số (pe, pb) hoặc beta và g (pb_roe, residual_income), lý do ≥ 30 ký tự; phương pháp khác "
               "chỉ để tham khảo, phản biện: phan_bien (tuỳ chọn, ≥ 30 ký tự) nói phương pháp khác cho giá bao nhiêu và vì sao không "
               "chọn; nhan_dinh (tuỳ chọn, ≥ 30 ký tự) là nhận định của bài Định giá. Phương pháp đầu của thu_tu_xet; bội số, beta, g đúng "
               "do_them.ma_tran (lệch thì bị từ chối); cao hơn ma trận chỉ khi lý do dẫn mã do_them.chat_xuc_tac. "
               "Gọi valuation_flow op choose với choice = {decided_by, methods: {id: {weight, multiple | beta, g, reason}}, phan_bien, "
               "nhan_dinh}.")
STEP_HINT = ("Với mỗi request: đọc prompt_static, prompt_variable (và retry_block), trả MỘT JSON cho vai đó; "
             "gọi forecast_flow op step với answers = {vai: JSON} cho đúng các vai trong need_model.roles.")


def keep_markdown(snap, flow_dir, done):
    """Z2's own documents into drafts/ (z2_flow paths are relative to flow_dir)."""
    for kind, file in (done.get("markdown") or {}).items():
        file = file and os.path.join(flow_dir, file)
        if file and os.path.exists(file):
            with open(file) as f:
                text = f.read()
            with open(job.path("drafts", snap["snapshot_id"], f"z2.{kind}.md"), "w") as f:
                f.write(text)
            sync.audit(snap["snapshot_id"], f"drafts/z2.{kind}.md", text)


# B7: tỷ lệ dạng phân số mà kết quả trả; mỗi khoá có thêm `<khoá>_pct` (cùng số × 100) để câu trả lời ghi "%" vẫn có nguồn.
FRACTION_KEYS = ("npat_yoy", "roe", "eps_forward_growth", "past_npat_yoy_std", "associates_share_of_pbt", "typical_npat_error",
                 "today_percentile", "eps_growth_min", "rf", "erp", "ke", "g", "fa", "ta")


def with_pct(value):
    """Bản sao của kết quả, mỗi khoá trong FRACTION_KEYS có thêm `<khoá>_pct`; không đổi số nào đã có."""
    def pct(v):
        try:
            return round(float(v) * 100, 4)
        except (TypeError, ValueError):
            return None
    if isinstance(value, list):
        return [with_pct(v) for v in value]
    if not isinstance(value, dict):
        return value
    out = {}
    for k, v in value.items():
        out[k] = with_pct(v)
        if k in FRACTION_KEYS and f"{k}_pct" not in value:
            if isinstance(v, dict):
                conv = {kk: pct(vv) for kk, vv in v.items()}
                if all(x is not None for x in conv.values()):
                    out[f"{k}_pct"] = conv
            elif pct(v) is not None and not isinstance(v, bool):
                out[f"{k}_pct"] = pct(v)
    return out


Z2_FIELDS = ("engine", "family", "route", "status", "run_id", "choices", "rebased_from", "needs_review", "market", "price_12m",
             "flow_dir", "run", "pin_id", "fa3", "value", "refusal", "khong_du_phong", "lech_thu_tu", "du_phong", "du_phong_co",
             "du_phong_tom_tat", "boi_so_5_nam", "so_sanh_nhom", "thuc_don", "so_nguon", "so_chua_nguon", "ma_tran", "lech_ma_tran",
             "chat_xuc_tac", "khoa_fa3", "boi_so_noi_tai", "co_khoan_mot_lan")
# Định giá ghi lại DG_FIELDS mỗi lần khởi động và dùng chung trạng thái Z2 với Dự phóng.
DG_FIELDS = ("status", "choices", "price_12m", "fa3", "value", "refusal", "khong_du_phong", "lech_thu_tu", "boi_so_5_nam", "so_sanh_nhom",
             "thuc_don", "so_nguon", "so_chua_nguon", "ma_tran", "lech_ma_tran", "chat_xuc_tac", "khoa_fa3", "boi_so_noi_tai",
             "co_khoan_mot_lan")
DU_PHONG_XONG = "du_phong_xong"


def used_choices(z2_state, run_id):
    """Choices spent on one L1 run, kept across starts (z2.choice_counts is outside Z2_FIELDS): a run has max_choices in all."""
    return (z2_state.get("choice_counts") or {}).get(run_id, 0)


def count_choice(sid, z2_state, run_id, used):
    job.update_state(sid, "z2", choices=used, choice_counts={**(z2_state.get("choice_counts") or {}), run_id: used})


DOC_RESET = dict(passed=False, failed=False, skipped=None, doc_id=None, rendered=None, defects=None, summary=None)


def reset_z2(snap, **fields):
    """A new du-phong start replaces all an earlier Z2 of the job left (state files merge fields); cả hai bài (Dự phóng, Định giá) của
    lượt trước không còn là kết quả của lượt mới."""
    sid = snap["snapshot_id"]
    job.update_state(sid, "z2", **{**dict.fromkeys(Z2_FIELDS), **fields})
    for role in (z2doc.ROLE, z2doc.ROLE_DG):
        job.update_state(sid, role, **DOC_RESET)
    if job.run_state(sid).get("fa_lock"):
        job.update_state(sid, "fa_lock", **dict.fromkeys(("lock_status", "price_12m", "steps")))


def reset_dinh_gia(snap, **fields):
    """valuation_flow op start: bỏ phần định giá của lượt trước (DG_FIELDS, bài Định giá), giữ lượt dự phóng và bài Dự phóng."""
    sid = snap["snapshot_id"]
    job.update_state(sid, "z2", **{**dict.fromkeys(DG_FIELDS), **fields})
    job.update_state(sid, z2doc.ROLE_DG, **DOC_RESET)


def l1_refused(sid, code, why, data, fix, phan="dinh_gia"):
    """Lượt L1 bị từ chối: ở bước dự phóng (phan du_phong: không có bài Dự phóng, không định giá) hoặc ở bước định giá."""
    job.update_state(sid, "z2", status="refused", refusal=f"{code}: {why}",
                     **({"du_phong": {"status": "tu_choi", "ly_do": f"{code}: {why}"}} if phan == "du_phong" else {}))
    snap = job.snapshot(sid)
    z2doc.skip(snap, f"Z2 bị từ chối ({code})", "dinh_gia")
    if phan == "du_phong":
        z2doc.skip(snap, f"Dự phóng bị từ chối ({code})", "du_phong")
    return envelope("refused", {"engine": "quick_model", **data}, error={"code": code, "message": why}, fix=fix)


# Bội số theo P50 và hệ số beta lấy từ flow.json. Công cụ trả số để mô hình kiểm lựa chọn.
BETA_TREN_P50 = qm.QM.get("beta_tren_p50", 0.5)
PHAN_SO_TREN_P50 = {0.25: "1/4", 0.5: "1/2", 0.75: "3/4", 1: "1"}.get(BETA_TREN_P50, str(BETA_TREN_P50))


def boi_so_tren_p50(res):
    """{pe|pb: P50 + β × (hôm nay − P50)} cho phương pháp có mốc 5 năm mà bội số hôm nay cao hơn P50; rỗng khi tắt (β null)."""
    out = {}
    if BETA_TREN_P50 is None:
        return out
    for m in res.get("methods") or []:
        if m.get("id") in ("pe", "pb") and m.get("available") and m.get("anchors"):
            try:
                a = {k[0]: float(k[1]) for k in m["anchors"]}
                t = float(m.get("today") or a.get("today") or 0)
            except (TypeError, ValueError, IndexError):
                continue
            if t and a.get("p50") and t > a["p50"]:
                out[m["id"]] = round(a["p50"] + float(BETA_TREN_P50) * (t - a["p50"]), 4)
    return out


def _nam_da_cong_bo(rows, day):
    """Kiểm ngày dùng của chính bản BCTC năm đã cấp cho lượt dự phóng. Số ngày chờ theo tham-so-v2.json (G200: 30 ngày)."""
    cutoff = date.fromisoformat(day)
    delay = timedelta(days=CFG["fa_du_phong"]["tre_nam"])
    known = {}
    for r in rows:
        if r.get("STATUS") != "1" or r.get("LENGTH_REPORT") != "5":
            continue
        try:
            end, public, updated = (date.fromisoformat((x or "")[:10]) for x in
                                    (r.get("END_DATE"), r.get("PUBLIC_DATE"), r.get("UPDATE_DATE") or r.get("CREATE_DATE")))
        except ValueError:
            continue
        if end <= public < cutoff and max(end + delay, updated) <= cutoff:
            known[str(end.year)] = public.isoformat()
    return known


def _lich_su_luot(snap, vin):
    key = qm.model_doc(snap, vin["run_id"])["key"]
    digest = key.get("dataset", "").removeprefix("data:")
    if not re.fullmatch("[a-f0-9]{64}", digest):
        return {}
    path = os.path.join(vin["store"], "data", digest, snap["ticker"].lower() + "_is.csv")
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            return _nam_da_cong_bo(csv.DictReader(f), snap["data_as_of"])
    except OSError:
        return {}


def _c1f2(fc):
    """Chỉ xét năm A của bảng đo, không mở rộng lịch sử ngoài mẫu G160."""
    cfg = CFG["c1f2"]
    if cfg["cach"] != "CAGR" or cfg["nam"] < 2 or not 0 <= cfg["alpha"] <= 100:
        raise ValueError("Cấu hình C1F2-tối ưu không hợp lệ")
    known = fc.get("nam_da_cong_bo", {})
    pts = sorted((int(k[:4]), x) for k, v in (fc.get("npat_parent") or {}).items()
                 if re.fullmatch(r"[0-9]{4}A", k) and k[:4] in known
                 and (x := _so(v)) is not None and math.isfinite(x) and x > 0)[-cfg["nam"]:]
    fallback = cfg["thieu"] / 100
    g = fallback
    if len(pts) >= 2:
        (a, x), (b, y) = pts[0], pts[-1]
        g = max(cfg["san"] / 100, min(cfg["tran"] / 100, (y / x) ** (1 / (b - a)) - 1))
    alpha = cfg["alpha"] / 100
    if alpha != 1:
        fwd = _so(fc.get("eps_forward_growth"))
        fwd = fallback if fwd is None else max(0., min(cfg["tran"] / 100, fwd))
        g = alpha * g + (1 - alpha) * fwd
    return {"nam": [y for y, _ in pts], "thieu": len(pts) < 2, "g": g, "g_pct": round(g * 100, 4)}


def _p50_forward(pp, p50, fc):
    """C1F2-tối ưu chỉ thay mốc đầu vào ma trận. P/B giữ trung vị theo phiên."""
    if pp != "pe":
        return float(p50)
    return round(float(p50) / (1 + _c1f2(fc or {})["g"]), 4)


# Tăng dần bội số theo ROE hoặc EPS. Định giá và cổng vượt trần dùng cùng cấu hình.
def boi_so_lien_mach(res, duoi_ke, ke=None):
    """{cach, he_so_nang, …, boi_so: {pe|pb: x}} cho họ có cách nâng dần (roe_ramp hoặc eps_growth_ramp); None khi họ dùng bậc thang hay thiếu
    số. roe_ramp: thêm roe_12t_toi, roe_trung_vi, ty_le_roe, dai_roe, trong_so_noi_tai, ke, boi_so_nang, boi_so_noi_tai."""
    rer = res.get("rerating") or {}
    rr = rer.get("roe_ramp")
    fc = res.get("forecast") or {}
    std = _so(fc.get("past_npat_yoy_std"))
    if rr:
        w = 0.0 if duoi_ke else float(_so(rr.get("he_so_nang")) or 0.0)
        roe, iw = _so(rr.get("roe_12t_toi")), float(_so(rr.get("trong_so_noi_tai")) or 0.0)
        head = {"cach": "roe", "he_so_nang": round(w, 4), "roe_12t_toi": roe, "roe_trung_vi": _so(rr.get("roe_trung_vi")),
                "ty_le_roe": _so(rr.get("ty_le")), "dai_roe": [float(x) for x in rr.get("dai") or []], "trong_so_noi_tai": iw,
                "ke": None if ke is None else round(float(ke), 4)}
    else:
        r = rer.get("eps_growth_ramp") or []
        try:
            g0, g1 = float(r[0]), float(r[1])
        except (TypeError, ValueError, IndexError):
            return None
        if g1 <= g0:
            return None
        g = _so(fc.get("eps_forward_growth"))
        w = 0.0 if g is None or duoi_ke else min(1.0, max(0.0, (g - g0) / (g1 - g0)))
        roe, iw = None, 0.0
        head = {"cach": "eps", "he_so_nang": round(w, 4), "tang_eps_tu": g0, "tang_eps_den": g1}
    beta = float(BETA_TREN_P50) if BETA_TREN_P50 is not None else 0.0
    out, nang, noi_tai, tho, kep = {}, {}, {}, {}, {}
    for m in res.get("methods") or []:
        if m.get("id") not in ("pe", "pb") or not m.get("available") or not m.get("anchors"):
            continue
        try:
            a = {k[0]: float(k[1]) for k in m["anchors"]}
            t = _p50_forward(m["id"], a["p50"], fc)
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if t < a["p10"]:
            x = a["p10"]
        elif t > a["p50"]:
            lo = round(a["p50"] + beta * (t - a["p50"]), 4)
            x = lo + w * (min(t, a["p75"]) - lo)
        else:
            x = t + w * max(0.0, a["p25" if (std or 0) > 0.50 else "p50"] - t)
        if duoi_ke:
            x = min(x, t)
        nang[m["id"]] = round(x, 4)
        if iw and ke and float(ke) > 0:
            v = 1 / float(ke) if m["id"] == "pe" else (None if roe is None else roe / float(ke))
            if v is not None:
                clipped = min(max(v, a["p10"]), a["p90"])
                tho[m["id"]] = round(v, 4)
                kep[m["id"]] = "thap" if v < clipped else "cao" if v > clipped else None
                noi_tai[m["id"]] = round(clipped, 4)
                x = (1 - iw) * x + iw * clipped
        out[m["id"]] = round(min(x, t) if duoi_ke else x, 4)
    if not out:
        return None
    return {**head, "boi_so": out, **({"boi_so_nang": nang, "boi_so_noi_tai": noi_tai,
                                      "boi_so_noi_tai_chua_kep": tho, "boi_so_noi_tai_bi_kep": kep} if rr else {})}


def cau_noi_tai(lm, pp):
    raw = (lm.get("boi_so_noi_tai_chua_kep") or {}).get(pp)
    if raw is None:
        return None
    basis = "ROE tới chia chi phí vốn" if pp == "pb" else "Một chia chi phí vốn"
    text = f"{basis} là {_vn(raw)} lần"
    bound = lm["boi_so_noi_tai_bi_kep"][pp]
    if bound:
        number = _vn(lm["boi_so_noi_tai"][pp], 4).rstrip("0").rstrip(",")
        text += f", {'nâng lên mức thấp' if bound == 'thap' else 'hạ xuống mức cao'} 5 năm {number} lần"
    return text + "."


def so_do_them(snap, res, vin):
    """(do_them, bảng đo có thêm cờ ROE_BELOW_KE). Gọi công cụ định giá với một lựa chọn đối chiếu: không ghi state, không tính lượt chọn."""
    try:
        b = float(qm.beta(snap))
    except (TypeError, ValueError):
        b = None
    beta_d = b if b is not None and 0.3 <= b <= 2.5 else 1.0
    nam = int(str(vin["valuation_date"])[:4])
    roe = ((res.get("forecast") or {}).get("roe") or {}).get(f"{nam}F")
    ke = round(float(vin["market"]["rf"]) + beta_d * float(vin["market"]["erp"]), 4)
    ref, why = None, None
    try:
        # beta đúng như agent sẽ dùng (do_them.beta_dung), để pbroe_ref cũng là phép thử P/B theo ROE của luật thực đơn ngành
        out = qm.valuation(vin, {"decided_by": "do", "methods": {"pb_roe": {"weight": 1, "beta": beta_d, "g": DO_THEM_G,
                                                                         "reason": "giá trị đối chiếu P/B theo ROE ở beta dùng được, g 3%"}}})
        r = out.get("result") or {}
        if out.get("status") == "ok" and r.get("status") in (None, "ok") and float(r.get("value_per_share") or 0) > 0:
            ref = r["value_per_share"]
        else:
            why = qm.reason_text(out) if out.get("status") != "ok" else f"giá trị {r.get('value_per_share')}"
    except Exception as error:  # noqa: BLE001 - số đối chiếu không có thì ghi lý do, không chặn start
        why = f"{type(error).__name__}: {error}"
    # Câu phản biện dùng tham số và lỗi của cùng một lần thử.
    note = (f"P/B theo ROE ở hệ số beta dùng được {_vn(beta_d)}, tăng trưởng dài hạn 3%" if ref else
            f"P/B theo ROE ở hệ số beta dùng được {_vn(beta_d)}, tăng trưởng dài hạn 3% bị công cụ từ chối ({chu_noi_bo.doi(str(why))[:200]}); "
            "các dòng của lưới thử (beta, g khác) không bị từ chối vì lý do này, so trần riêng từng dòng")
    do_them = {"ke_beta_2y": ke, "ke_beta_2y_pct": round(ke * 100, 2), "beta_dung": beta_d, "nam_du_lieu": nam, "roe_nam_du_lieu": roe,
               "pbroe_ref": ref, "pbroe_ref_note": note,
               "boi_so_tren_p50": boi_so_tren_p50(res),
               "boi_so_tren_p50_note": f"Đối chiếu khi bội số hôm nay trên P50: P50 + {PHAN_SO_TREN_P50} × (hôm nay − P50). Ma trận dùng trung vị 5 năm quy sang kỳ vọng."}
    duoi_ke = roe is not None and float(roe) < ke
    if duoi_ke:
        res = {**res, "flags": [*(res.get("flags") or []), {"code": "ROE_BELOW_KE",
               "text": f"ROE {nam}F {float(roe) * 100:.2f}% thấp hơn chi phí vốn {ke * 100:.2f}% (rf + beta × erp)"}]}
    lm = boi_so_lien_mach(res, duoi_ke, ke)
    # Làm tròn và xét trần P/E như trước khi cộng vốn, kể cả khi ROE đổi phía so với chi phí vốn.
    rerating = res.get("rerating") or {}
    if "roe_pe" in rerating:
        old = _so(rerating["roe_pe"].get(str(nam)))
        below = old is not None and old < ke
        do_them["pe_duoi_ke"] = below
        if lm and "pe" in lm["boi_so"]:
            before = dict(res, rerating=dict(rerating, roe_ramp=rerating["roe_ramp_pe"]))
            lm["boi_so"]["pe"] = boi_so_lien_mach(before, below, ke)["boi_so"]["pe"]
    if lm and lm["cach"] == "roe":
        do_them["boi_so_lien_mach"] = lm
        d0, d1 = (lm["dai_roe"] + [0.0, 0.2])[:2]
        do_them["boi_so_lien_mach_note"] = (f"ngân hàng: bội số nâng dần theo ROE 12 tháng tới so với trung vị ROE 5 năm thực tế (cao hơn từ {_vn(d0 * 100, 0)}% "
                                            f"tới {_vn(d1 * 100, 0)}%). Bội số nội tại có tỷ trọng {_vn(lm['trong_so_noi_tai'] * 100, 0)}%. "
                                            "Công cụ xét ROE dưới chi phí vốn.")
        lm["cau_noi_tai"] = {pp: cau_noi_tai(lm, pp) for pp in lm["boi_so_noi_tai"]}
    elif lm:
        do_them["boi_so_lien_mach"] = lm
        do_them["boi_so_lien_mach_note"] = (f"bội số nâng dần theo tăng EPS tới từ {_vn(lm['tang_eps_tu'] * 100, 0)}% tới {_vn(lm['tang_eps_den'] * 100, 0)}%"
                                            " (hệ số nâng 0 → 1), thay ngưỡng 20% của luật 3 (03/12/2026, PROVISIONAL); đã xét ROE dưới chi phí vốn")
    return do_them, res


# Mô hình chọn bội số theo ma trận. Chọn trên ma trận cần dẫn mã chất xúc tác.
MA_TRAN_DUNG_SAI = 0.0001


def tach_theo_luat(res, mt):
    from lib import dinh_gia_v2

    out = {}
    for row in res.get("methods") or []:
        pp = row.get("id")
        multiple = (mt.get("boi_so") or {}).get(pp)
        if pp not in ("pe", "pb") or multiple is None:
            continue
        base = _so((row.get("base") or {}).get("eps_forward" if pp == "pe" else "bvps_forward"))
        median = next((_so(a[1]) for a in row.get("anchors") or [] if a[0] == "p50"), None)
        layers = dinh_gia_v2.tach_dinh_gia(pp, multiple, base, median, (mt.get("c1f2") or {}).get("g"),
                                           _so((res.get("forecast") or {}).get("eps_forward_growth")))
        first = layers["gia_tri_lop1"]
        if first is None:
            layers["ly_do"] = "Thiếu dữ liệu để tách giá trị cơ bản."
        elif pp == "pb":
            layers["ly_do"] = (f"P/B mục tiêu {_vn(multiple)} lần nhân BVPS 12 tháng tới {_vn(base, 0)} đồng "
                               f"cho {_vn(first, 0)} đồng.")
        else:
            reason = (f"P/E mục tiêu {_vn(layers['pe_muc_tieu'])} lần nhân EPS bốn quý "
                      f"{_vn(layers['eps_4_quy'], 0)} đồng cho {_vn(first, 0)} đồng.")
            if adjustment := dinh_gia_v2.cau_he_so(layers):
                fair = first * (1 + layers["he_so_thuong_phat"])
                direction = "lên" if fair > first else "xuống"
                reason += f" {adjustment.rstrip('.')} đưa giá trị cơ bản {direction} {_vn(fair, 0)} đồng."
            layers["ly_do"] = reason
        out[pp] = layers
    return out


def boi_so_ma_tran(res, do_them):
    """{cach, boi_so: {pe|pb: x}, moc: {pe|pb: mốc}, beta, g} theo ma trận cho các phương pháp có mốc 5 năm; None khi không có phương pháp nào.
    `res`: bảng đo đã có cờ ROE_BELOW_KE (so_do_them); `do_them`: boi_so_tren_p50, boi_so_lien_mach, beta_dung."""
    lm = do_them.get("boi_so_lien_mach") or {}
    fc = res.get("forecast") or {}
    g, std = _so(fc.get("eps_forward_growth")), _so(fc.get("past_npat_yoy_std"))
    duoi_ke = any(f.get("code") == "ROE_BELOW_KE" for f in res.get("flags") or [])
    nguong = _so((res.get("rerating") or {}).get("eps_growth_min"))
    nguong = 0.20 if nguong is None else nguong
    tren = do_them.get("boi_so_tren_p50") or {}
    out, moc, c1f = {}, {}, {}
    for m in res.get("methods") or []:
        pp = m.get("id")
        if pp not in ("pe", "pb") or not m.get("available") or not m.get("anchors"):
            continue
        try:
            a = {k[0]: float(k[1]) for k in m["anchors"]}
            t = _p50_forward(m["id"], a["p50"], fc)
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        c1f[pp] = t
        if pp in (lm.get("boi_so") or {}):  # ngân hàng (roe_ramp) hay họ có eps_growth_ramp: đúng số liền mạch đã in
            out[pp], moc[pp] = round(float(lm["boi_so"][pp]), 4), "lien_mach"
            continue
        tr50 = tren.get(pp, a["p50"]) if t > a["p50"] else None
        below = do_them.get("pe_duoi_ke", duoi_ke) if pp == "pe" else duoi_ke
        tang = g is not None and g >= nguong and not below
        if below:
            x, mc = min(t if t <= a["p50"] else tr50, t), "duoi_ke"
        elif t < a["p10"]:
            x, mc = a["p10"], "p10"
        elif t > a["p50"]:
            x, mc = ((t, "hom_nay") if t <= a["p75"] else (a["p75"], "p75")) if tang else (tr50, "p50_cong")
        else:
            x, mc = t, "p50_forward" if pp == "pe" else "p50"
            if tang:
                tr = "p25" if (std or 0) > 0.50 else "p50"
                if a[tr] > x:
                    x, mc = a[tr], tr
        out[pp], moc[pp] = round(float(x), 4), mc
    if not out and do_them.get("beta_dung") is None:
        return None
    return {"cach": "lien_mach" if lm.get("boi_so") else "bac_thang", "boi_so": out, "moc": moc, "moc_c1f": c1f,
            "beta": do_them.get("beta_dung"), "g": DO_THEM_G,
            "note": "bội số P/E, P/B theo ma trận của luật (code tính, agent gửi đúng số này); pb_roe, residual_income: beta dùng được, "
                    "g 3%. Lệch ma trận thì op choose từ chối; cao hơn chỉ khi lý do dẫn mã chất xúc tác (do_them.chat_xuc_tac)"}


def kiem_ma_tran(pp, m, mt, cxt):
    """(vấn đề hoặc None, cờ hoặc None) của phương pháp `pp` (tham số `m`) so với ma trận `mt` (boi_so_ma_tran); `cxt`: danh mục chất xúc
    tác [{code, text}]. Bội số cao hơn ma trận mà lý do dẫn mã chất xúc tác thì nhận kèm cờ (công cụ còn kiểm trần lịch sử)."""
    if not mt:
        return None, None
    if pp in ("pe", "pb"):
        want = (mt.get("boi_so") or {}).get(pp)
        got = _so(m.get("multiple"))
        if want is None or got is None or abs(got - want) <= MA_TRAN_DUNG_SAI:
            return None, None
        dan = [c["code"] for c in cxt or [] if re.search(rf"(?<![0-9A-Za-z]){re.escape(c['code'])}(?![0-9])", str(m.get("reason") or ""))]
        if got > want and dan:
            return None, {"code": "VUOT_MA_TRAN_CHAT_XUC_TAC", "text": f"bội số {pp} {got:g} cao hơn ma trận {want:g} nhờ chất xúc tác "
                                                                        f"{', '.join(dan)}: chuyên viên cần xem"}
        return (f"methods.{pp}.multiple: {got:g} khác bội số theo ma trận {want:g} (do_them.ma_tran.boi_so.{pp}); gửi đúng {want:g}"
                + (f"; cao hơn chỉ khi lý do dẫn mã chất xúc tác ({', '.join(c['code'] for c in cxt)})" if cxt else "")), None
    if pp in ("pb_roe", "residual_income"):
        b, gg = _so(m.get("beta")), _so(m.get("g"))
        bw, gw = _so(mt.get("beta")), _so(mt.get("g"))
        if bw is None or gw is None or (b is not None and gg is not None and abs(b - bw) <= MA_TRAN_DUNG_SAI and abs(gg - gw) <= MA_TRAN_DUNG_SAI):
            return None, None
        return (f"methods.{pp}: beta {m.get('beta')}, g {m.get('g')} khác tham số của luật: beta {bw:g} (do_them.beta_dung), g {gw:g}; "
                "gửi đúng hai số này"), None
    return None, None


# Định giá và mục Chất xúc tác của F2 dùng cùng sự kiện từ su_kien.chat_xuc_tac.
def chat_xuc_tac(snap):
    """[{code, text}] chất xúc tác của mã ở ngày dữ liệu; [] khi không có bundle su_kien.csv hay không có sự kiện."""
    from lib import su_kien
    try:
        with open(os.path.join(config.REFERENCES, "f2-config.json"), encoding="utf-8") as f:
            rule = json.load(f).get("chat_xuc_tac") or {}
        if not rule.get("bat"):
            return []
        rows = list(su_kien.read(os.path.dirname(qm._bundle(snap, "su_kien.csv")), rule.get("tep") or "su_kien.csv") or [])
        them = job.path("drafts", snap["snapshot_id"], "boi_canh", "su_kien.csv")
        if os.path.exists(them):
            rows += su_kien.read(os.path.dirname(them), "su_kien.csv") or []
        ev = su_kien.chat_xuc_tac(rows, snap["data_as_of"], rule)
    except Exception:  # noqa: BLE001 - thiếu tệp hay lỗi đọc: không có chất xúc tác, không chặn định giá
        return []
    out = []
    for i, e in enumerate(ev, 1):
        when = f"sắp tới {su_kien._vn_day(e['sap_toi'])}" if e.get("sap_toi") else e.get("timing") or ""
        out.append({"code": f"CX{i}", "text": f"{e['title']} ({when}; nguồn {e.get('sources') or 'FiinGroup'})"})
    return out


# Lọc phương pháp theo ngành và dữ liệu hiện có. Giữ lần xuất hiện đầu tiên của từng công cụ.
THUC_DON_BAT = bool(qm.QM.get("thuc_don_nganh", True))
THUC_DON_FILE = os.path.join(config.REFERENCES, "thuc-don-nganh.json")
VI_TRI = {1: "chính", 2: "phụ", 3: "thứ ba"}
# Trường của một phương pháp mà công cụ đọc và in cho agent; trường khác của thực đơn (trang_thai, du_lieu_can, cong_suc, backtest,
# thi_truong…) là ghi chú của bản đề xuất, công cụ bỏ qua.
PP_KHOA = ("thu_tu", "ten", "cong_cu", "tinh", "mo_neo")
_THUC_DON = {}


def _mot_lan(ids):
    """Danh sách id giữ thứ tự, mỗi id một lần."""
    return list(dict.fromkeys(ids))


def thuc_don():
    if not _THUC_DON:
        with open(THUC_DON_FILE, encoding="utf-8") as f:
            _THUC_DON.update(json.load(f))
    return _THUC_DON


def thu_co_dinh(snap, vin, td_pp, do_them):
    """Thử trước phương pháp có tham số do luật cố định (pb_roe, residual_income: beta = do_them.beta_dung, g 3%): công cụ từ chối ở đúng
    tham số đó (vd. P/B suy ra vượt trần lịch sử, RERATING_UNSUPPORTED: HPG 27/11/2026) thì agent không có cách chọn khác, nên phương pháp
    không được phép; như luật viết bằng code (luat_thuc_don.py: công cụ từ chối thì sang phương pháp kế tiếp). {id: (được, ghi chú)}."""
    out = {"pb_roe": (do_them.get("pbroe_ref") is not None, do_them.get("pbroe_ref_note"))}
    if any(e.get("cong_cu") == "residual_income" for e in td_pp):
        try:
            r = qm.valuation(vin, {"decided_by": "do", "methods": {"residual_income": {"weight": 1, "beta": do_them["beta_dung"], "g": DO_THEM_G,
                                                                                   "reason": "thử lợi nhuận thặng dư ở beta dùng được, g 3%"}}})
            v = r.get("result") or {}
            ok = r.get("status") == "ok" and v.get("status") in (None, "ok") and float(v.get("value_per_share") or 0) > 0
            out["residual_income"] = (ok, None if ok else (qm.reason_text(r) if r.get("status") != "ok" else f"giá trị {v.get('value_per_share')}"))
        except Exception as error:  # noqa: BLE001 - thử không được thì coi là không dùng được, ghi lý do
            out["residual_income"] = (False, f"{type(error).__name__}: {error}")
    return out


def thuc_don_nganh(snap, res, thu=None):
    """Đo thực đơn ngành của mã trên menu của công cụ: phương pháp nào tính được ở mã này (thu: kết quả thu_co_dinh). Không chọn thay agent."""
    td = thuc_don()
    key = snap.get("sector_key") or ""
    base = td["nganh"].get(key) or td["chung"]
    rows = {m["id"]: m for m in res.get("methods") or [] if m.get("available")}

    def do(e):
        t = e.get("cong_cu")
        if t is None:
            st = e.get("trang_thai")
            return False, "công cụ chưa tính phương pháp này (cần build" + (f"; thực đơn ghi: {st}" if st and st != "cần build" else "") + ")"
        if t in kdp.PHUONG_PHAP:
            return False, "chỉ tính ở nhánh định giá không dự phóng (mã mô hình L1 không hỗ trợ), không chọn ở lượt L1"
        if t not in rows:
            return False, "công cụ không mở phương pháp này ở mã này"
        if t in ("pe", "pb") and "anchors" not in rows[t]:
            return False, "chưa đủ 5 năm lịch sử bội số (không có anchors)"
        if thu and t in thu and not thu[t][0]:
            return False, f"công cụ từ chối ở tham số của luật (beta dùng được, g 3%): {str(thu[t][1] or '')[:160]}"
        return True, ("tính được; mỏ neo tạm là lịch sử 5 năm của chính mã vì thực đơn dùng mỏ neo khác"
                      if e.get("tinh") == "có*" else "tính được")

    def gon(e):
        return {k: e[k] for k in PP_KHOA if k in e}
    pp = [{**gon(e), "vi_tri": VI_TRI.get(e["thu_tu"], f"thứ {e['thu_tu']}"), "dung_duoc": do(e)[0], "ghi_chu": do(e)[1]} for e in base["pp"]]
    cho = _mot_lan(e["cong_cu"] for e in pp if e["dung_duoc"])
    out = {"khoa": key or None, "nganh": base["nganh"], "pp": pp, "cho_phep": cho, "ngoai_thuc_don_tam": not cho}
    tam, seen = [], set()
    for e in [*td["chung"]["pp"], {"thu_tu": 3, "ten": "P/B theo ROE", "cong_cu": "pb_roe", "tinh": "có"}]:
        if e.get("cong_cu") not in seen:  # thực đơn chung bản DX đã có P/B theo ROE và P/E hai lần: mỗi công cụ một lần
            seen.add(e.get("cong_cu"))
            tam.append({**gon(e), "dung_duoc": do(e)[0], "ghi_chu": do(e)[1]})
    out["chung_dung_duoc"] = [e["cong_cu"] for e in tam if e["dung_duoc"] and e["cong_cu"] not in [x["cong_cu"] for x in base["pp"]]]
    if not cho:
        out.update(thuc_don_tam=tam, cho_phep=[e["cong_cu"] for e in tam if e["dung_duoc"]],
                   ghi_chu="Thực đơn ngành chưa có phương pháp nào công cụ tính được ở mã này: tạm thực đơn chung (P/E, P/B) hoặc P/B theo "
                           "ROE, ghi 'tạm ngoài thực đơn' trong lý do; kết quả mang cờ NGOAI_THUC_DON_TAM.")
    return out


# Xét phương pháp trong thực đơn theo tình huống, rồi xét phương pháp dự phòng.
# PROVISIONAL · G177, chủ dự án duyệt ngày 16/12/2026. Đúng ngưỡng chưa kích hoạt T3.
NGUONG_STD_T3 = 0.50
THU_TU_TINH_HUONG = {"T1": ["pb_roe", "residual_income"], "T2": ["pb", "pb_roe", "pe", "residual_income"],
                     "T3": ["pb", "pb_roe", "residual_income"], "T4": ["pe", "pb", "pb_roe", "residual_income"]}
LECH_LY_DO_MIN = 30


def _so(v):
    try:
        return None if v in (None, "") or isinstance(v, bool) else float(v)
    except (TypeError, ValueError):
        return None


def tinh_huong(res, family, nam):
    """Tình huống của lượt L1 theo bước 2 của prompt du-phong, xét lần lượt T1 → T4: {ma, dieu_kien (điều kiện khớp), so_lieu, eps_am}.
    T1: P/E và P/B đều không có mốc 5 năm. T2: họ ngân hàng. T3: EPS tới ≤ 0 (hoặc thiếu) hay cờ NEGATIVE_EARNINGS; tăng EPS tới < −30% hay
    > 50%; LNST năm dữ liệu (`<nam>F`) đổi quá 100% hay đổi dấu so với năm trước; độ lệch chuẩn tăng LNST lịch sử > 50%. T4: còn lại."""
    rows = {m["id"]: m for m in res.get("methods") or [] if m.get("available")}
    fc = res.get("forecast") or {}
    flags = {f.get("code") for f in res.get("flags") or []}
    eps_f, g, std = _so(fc.get("eps_forward")), _so(fc.get("eps_forward_growth")), _so(fc.get("past_npat_yoy_std"))
    yoy = _so((fc.get("npat_yoy") or {}).get(f"{nam}F"))
    npat = fc.get("npat_parent") or {}
    cur, prev = _so(npat.get(f"{nam}F")), _so(npat.get(f"{nam - 1}A", npat.get(f"{nam - 1}F")))
    am = eps_f is None or eps_f <= 0 or "NEGATIVE_EARNINGS" in flags
    so_lieu = {"co_moc_5_nam": {k: "anchors" in rows.get(k, {}) for k in ("pe", "pb")}, "family": family, "eps_forward": eps_f,
               "eps_forward_growth": g, f"npat_yoy_{nam}F": yoy, f"npat_parent_{nam}F": cur, f"npat_parent_{nam - 1}": prev,
               "past_npat_yoy_std": std, "co": sorted(c for c in flags if c)}
    if not so_lieu["co_moc_5_nam"]["pe"] and not so_lieu["co_moc_5_nam"]["pb"]:
        return {"ma": "T1", "dieu_kien": ["P/E và P/B đều không có mốc 5 năm (anchors)"], "so_lieu": so_lieu, "eps_am": am,
                "loi_thuong": "P/E và P/B đều chưa đủ lịch sử 5 năm."}
    if family == "bank":
        return {"ma": "T2", "dieu_kien": ["họ ngân hàng (forecast.family = bank)"], "so_lieu": so_lieu, "eps_am": am,
                "loi_thuong": "Doanh nghiệp là ngân hàng."}
    dk, lt = [], []  # lt: cùng điều kiện bằng lời thường cho chữ agent viết (lô 40: mã T1–T4, khoá, cờ chỉ ở dữ liệu máy)
    if am:
        bits = (["EPS tới không có"] if eps_f is None else [f"EPS tới {eps_f:g} ≤ 0"] if eps_f <= 0 else []) \
            + (["cờ NEGATIVE_EARNINGS"] if "NEGATIVE_EARNINGS" in flags else [])
        dk.append(" và ".join(bits))
        lt.append(" và ".join((["chưa có EPS 12 tháng tới"] if eps_f is None else
                               [f"EPS 12 tháng tới không dương ({_vn(eps_f, 0)} đồng)"] if eps_f <= 0 else [])
                              + (["lợi nhuận âm"] if "NEGATIVE_EARNINGS" in flags else [])))
    if g is not None and g < -0.30:
        dk.append(f"tăng EPS tới {g * 100:.2f}% < −30%")
        lt.append(f"EPS 12 tháng tới giảm {_vn(-g * 100)}%, giảm quá 30% so với 4 quý gần nhất đã công bố")
    if g is not None and g > 0.50:
        dk.append(f"tăng EPS tới {g * 100:.2f}% > 50%")
        lt.append(f"EPS 12 tháng tới tăng {_vn(g * 100)}%, tăng quá 50% so với 4 quý gần nhất đã công bố")
    if yoy is not None and abs(yoy) > 1.0:
        dk.append(f"LNST {nam}F đổi {yoy * 100:.2f}%, quá 100%")
        lt.append(f"lợi nhuận {nam} dự phóng {'tăng' if yoy > 0 else 'giảm'} {_vn(abs(yoy) * 100)}%, đổi quá 100%")
    if cur is not None and prev is not None and (prev <= 0 < cur or cur <= 0 < prev):
        dk.append(f"LNST {nam}F đổi dấu so với năm {nam - 1}")
        lt.append(f"lợi nhuận {nam} dự phóng {'chuyển từ lỗ sang lãi' if cur > 0 else 'chuyển từ lãi sang lỗ'} so với năm {nam - 1}")
    if std is not None and std > NGUONG_STD_T3:
        dk.append(f"độ lệch chuẩn tăng LNST lịch sử {std * 100:.2f}% > {NGUONG_STD_T3:.0%}")
        lt.append(f"lợi nhuận các năm trước dao động mạnh (độ lệch chuẩn của tăng trưởng {_vn(std * 100)}%, trên {NGUONG_STD_T3:.0%})")
    if dk:
        return {"ma": "T3", "dieu_kien": dk, "so_lieu": so_lieu, "eps_am": am, "loi_thuong": cau_ngan(lt)}
    return {"ma": "T4", "dieu_kien": ["không khớp T1, T2, T3"], "so_lieu": so_lieu, "eps_am": am,
            "loi_thuong": loi_thuong_t4(eps_f, g, yoy, std, nam)}


def cau_ngan(bits):
    """Lô 41 (văn phong F2, quy tắc 1): các điều kiện bằng lời thường, mỗi điều kiện một câu (không nối bằng dấu chấm phẩy)."""
    return " ".join(b[:1].upper() + b[1:] + ("" if b.endswith(".") else ".") for b in bits if b)


def _vn(x, places=2):
    """Số kiểu Việt Nam cho chữ lời thường (1.234,56)."""
    return f"{abs(x):,.{places}f}".replace(",", "_").replace(".", ",").replace("_", ".") if x >= 0 else "−" + _vn(-x, places)


def loi_thuong_t4(eps_f, g, yoy, std, nam):
    """Tình huống còn lại (T4) bằng lời thường: EPS 12 tháng tới dương, tăng bao nhiêu; lợi nhuận năm dữ liệu dự phóng đổi bao nhiêu; lợi
    nhuận các năm trước dao động vừa (độ lệch chuẩn của tăng trưởng tối đa 50%). Thiếu số thì bỏ vế đó."""
    bits = []
    if eps_f is not None:
        bits.append("EPS 12 tháng tới dương" + (f", {'tăng' if g >= 0 else 'giảm'} {_vn(abs(g) * 100)}% so với 4 quý gần nhất đã công bố"
                                             if g is not None else ""))
    if yoy is not None:
        bits.append(f"lợi nhuận {nam} dự phóng {'tăng' if yoy >= 0 else 'giảm'} {_vn(abs(yoy) * 100)}%")
    if std is not None:
        bits.append(f"lợi nhuận các năm trước dao động vừa (độ lệch chuẩn của tăng trưởng {_vn(std * 100)}%)")
    return cau_ngan(bits) or "Không thuộc các trường hợp đặc biệt (ngân hàng, thiếu lịch sử, lợi nhuận âm hay biến động mạnh)."


def thu_tu_xet(td, th):
    """{thu_tu_xet: [id], thu_tu_xet_chi_tiet: [{id, nguon}]}: thứ tự của tình huống giao cho_phep, rồi phần còn lại của thực đơn (P/E chỉ
    khi EPS tới dương), rồi tạm ngoài thực đơn (chung_dung_duoc) theo thứ tự tình huống."""
    uu = THU_TU_TINH_HUONG[th["ma"]]
    cho = td.get("cho_phep") or []
    tam = bool(td.get("ngoai_thuc_don_tam"))
    out = [(t, "tam_ngoai_thuc_don" if tam else "tinh_huong") for t in uu if t in cho]
    if not tam:
        out += [(t, "con_lai_thuc_don") for t in cho if t not in uu and not (t == "pe" and th.get("eps_am"))]
        out += [(t, "tam_ngoai_thuc_don") for t in uu if t in (td.get("chung_dung_duoc") or [])]
    ids = _mot_lan(t for t, _ in out)
    return {"thu_tu_xet": ids, "thu_tu_xet_chi_tiet": [{"id": t, "nguon": next(n for x, n in out if x == t)} for t in ids]}


def phuong_phap_dung(td):
    """Phương pháp đầu của thu_tu_xet còn trong cho_phep hiện tại và chưa bị luật kiểm giá trị trả về; None khi không có thứ tự."""
    bo = {x["phuong_phap"] for x in td.get("da_loai") or []}
    return next((t for t in td.get("thu_tu_xet") or [] if t in (td.get("cho_phep") or []) and t not in bo), None)


def dinh_gia_ma_tran(inp, choice, mt):
    """Chỉ chuyển mốc C1F2-tối ưu do máy tính cho lựa chọn khớp ma trận của lượt này."""
    methods = choice.get("methods") or {}
    if mt and len(methods) == 1:
        pp, row = next(iter(methods.items()))
        anchor = (mt.get("moc_c1f") or {}).get(pp)
        if anchor and _so(row.get("multiple")) == mt["boi_so"].get(pp):
            inp = {**inp, "moc_c1f": {pp: anchor}}
    return qm.valuation(inp, choice)


def gia_tri_theo_luat(snap, state):
    """Tính phương pháp đầu có tham số tất định khi lượt chưa chốt lựa chọn."""
    z = state.get("z2") or {}
    td, mt = z.get("thuc_don") or {}, z.get("ma_tran") or {}
    pp = phuong_phap_dung(td)
    if not pp or not z.get("run_id") or not mt:
        return None
    if pp in ("pe", "pb"):
        params = {"multiple": _so((mt.get("boi_so") or {}).get(pp))}
    elif pp in ("pb_roe", "residual_income"):
        params = {k: _so(mt.get(k)) for k in ("beta", "g")}
    else:
        return None
    if None in params.values():
        return None
    basis, _ = qm.share_basis(state, snap["data_as_of"])
    if basis is None:
        return None
    inp = qm.valuation_input(snap, basis, z["run_id"])
    choice = {"decided_by": "code", "methods": {
        pp: {"weight": 1.0, **params, "reason": "Dùng phương pháp theo thứ tự xét và tham số theo quy tắc định giá."}}}
    out = dinh_gia_ma_tran(inp, choice, mt)
    if out.get("status") != "ok":
        return None
    value = fa_du_phong.kiem_co_so(snap, z.get("du_phong_tom_tat") or {}, out["result"])
    if inp.get("price") and KHOANG:
        ratio = float(value["value_per_share"]) / inp["price"]
        if not KHOANG[0] <= ratio <= KHOANG[1]:
            return None
    return {**value, "luat_thuc_don": luat_thuc_don(td, choice)}


# Khi hết cách trong dải, giữ lần thử gần giá nhất theo khoảng cách log và yêu cầu rà soát.
KHOANG = qm.QM.get("khoang_gia_tri", [0.2, 3.0])


def kiem_gia_tri(snap, td, choice, value):
    """(vấn đề, thực đơn mới, cờ, lựa chọn thay): vấn đề khác rỗng thì trả về cho agent chọn lại trong thực đơn mới; cờ GIA_TRI_BAT_THUONG
    khi phải nhận; lựa chọn thay là lần thử trước có giá trị gần giá hơn (l1_choose tính lại lựa chọn đó)."""
    if not (td and KHOANG):
        return [], td, None, None
    try:
        c = qm.close(snap)[0]
    except Exception:  # noqa: BLE001 - không có giá đóng cửa thì không kiểm
        return [], td, None, None
    r = float(value["value_per_share"]) / c if c else None
    if r is None or KHOANG[0] <= r <= KHOANG[1]:
        return [], td, None, None
    pp = next(iter(choice["methods"]))
    da = [*(td.get("da_loai") or []), {"phuong_phap": pp, "ty_le_gia": round(r, 3), "methods": choice["methods"]}]
    bo = {x["phuong_phap"] for x in da}
    con = [k for k in td.get("cho_phep") or [] if k not in bo]
    td2 = {**td, "da_loai": da}
    if not con and not td.get("ngoai_thuc_don_tam"):  # hết thực đơn ngành: tạm thực đơn chung, như luật viết bằng code
        con = [k for k in td.get("chung_dung_duoc") or [] if k not in bo]
        td2["ngoai_thuc_don_tam"] = bool(con) or td.get("ngoai_thuc_don_tam")
    if con:
        td2["cho_phep"] = con
        return [f"giá trị mỗi cổ phiếu {float(value['value_per_share']):,.0f} bằng {r:.2f} lần giá ngày chạy {c:,.0f}, ngoài "
                f"{KHOANG[0]}–{KHOANG[1]:g} lần: {pp} không dùng được ở mã này; lấy phương pháp kế tiếp trong thứ tự, trong "
                f"{', '.join(con)}" + (" (tạm ngoài thực đơn ngành, ghi trong lý do)" if td2.get("ngoai_thuc_don_tam") and not td.get("ngoai_thuc_don_tam") else "")], td2, None, None
    tot = min(da, key=lambda x: abs(math.log(x["ty_le_gia"])) if x["ty_le_gia"] > 0 else 1e9)
    td2["da_loai"] = da[:-1] if tot is da[-1] else [x for x in da if x is not tot]
    return [], td2, {"code": "GIA_TRI_BAT_THUONG", "text": f"Mọi phương pháp dùng được cho giá trị ngoài {KHOANG[0]}–{KHOANG[1]:g} lần giá; giữ giá trị "
                                                       f"gần giá nhất ({tot['phuong_phap']}, {tot['ty_le_gia']:.2f} lần): chuyên viên cần xem"}, \
        (None if tot is da[-1] else {**{k: v for k, v in choice.items() if k != "methods"}, "methods": tot["methods"]})


# Chỉ dùng giá kỹ thuật tham khảo khi thiếu lịch sử cho cách chính và kết quả ngoài thực đơn cũng ngoài dải.
BO_FA3 = bool(qm.QM.get("bo_fa3_chua_du_lich_su", True))


def thieu_lich_su(snap, td):
    """Điều kiện (a) của luật bỏ FA3: {pb: {n, can, nam} | None, khong_moc: [pe|pb], chinh: [công cụ]} khi chưa đủ lịch sử định giá của
    chính mã: P/B dưới phien_toi_thieu phiên trong cửa sổ (kdp.so_phien_pb), hoặc P/E và P/B đều không có mốc 5 năm (T1), hoặc phương pháp
    chính của thực đơn ngành (thứ tự nhỏ nhất có công cụ) là P/E, P/B mà không có mốc 5 năm; None khi đủ."""
    pb = kdp.so_phien_pb(snap)
    thieu_pb = bool(pb) and pb["n"] < pb["can"]
    moc = ((td.get("tinh_huong") or {}).get("so_lieu") or {}).get("co_moc_5_nam") or {}
    khong_moc = [k for k in ("pe", "pb") if moc.get(k) is False]
    pp = [e for e in td.get("pp") or [] if e.get("cong_cu")]
    dau = min((e.get("thu_tu") or 99 for e in pp), default=None)
    chinh = [e["cong_cu"] for e in pp if (e.get("thu_tu") or 99) == dau]
    if thieu_pb or len(khong_moc) == 2 or any(c in khong_moc for c in chinh):
        return {"pb": pb, "khong_moc": khong_moc, "chinh": chinh}
    return None


def bo_fa3_neu_can(snap, td, value):
    """Thông tin bỏ FA3 (lô 4) khi đủ (a), (b), (c); None khi không (giữ cờ GIA_TRI_BAT_THUONG như trước). Gọi khi kiem_gia_tri đã phải
    nhận giá trị gần giá nhất (c). {pb, khong_moc, chinh, phuong_phap, gia_tri, gia, ty_le_gia, khoang, cau, trang_thai}."""
    if not (BO_FA3 and td and td.get("ngoai_thuc_don_tam")):  # (b)
        return None
    a = thieu_lich_su(snap, td)  # (a)
    if not a:
        return None
    try:
        c = float(qm.close(snap)[0])
    except Exception:  # noqa: BLE001 - không có giá đóng cửa thì không xét (kiem_gia_tri cũng không kiểm)
        return None
    v = float(value["value_per_share"])
    r = v / c if c else None
    if r is None or (KHOANG and KHOANG[0] <= r <= KHOANG[1]):  # (c)
        return None
    pp = next((m.get("id") for m in value.get("methods") or [] if m.get("id")), None)
    bo = {**a, "phuong_phap": pp, "gia_tri": round(v, 2), "gia": c, "ty_le_gia": round(r, 4), "khoang": list(KHOANG or []),
          "trang_thai": phu_thi_truong.TRANG_THAI_BO}
    bo["cau"] = phu_thi_truong.cau_bo_fa3(bo)
    return bo


BO_FA3_HINT = ("Định giá xong nhưng KHÔNG dùng FA3 (cờ FA3_BO_CHUA_DU_LICH_SU: chưa đủ lịch sử định giá của chính mã, phương pháp còn lại "
               "cho giá trị quá xa giá): không có giá mục tiêu 12 tháng; price_12m.gia_tham_khao là giá tham khảo = mục tiêu kỹ thuật, độ "
               "tin cậy thấp. Báo value.bo_fa3.cau, giá tham khảo, doc_id của bài Định giá; không tự đặt giá mục tiêu; verdict pass.")


def luat_thuc_don(td, choice):
    """Vị trí của phương pháp đã chọn trong thực đơn ngành và cờ của luật, ghi cạnh kết quả định giá."""
    if not td:
        return None
    pp = next(iter(choice["methods"]))
    e = next((x for x in td["pp"] if x["cong_cu"] == pp), None)
    co = (["NGOAI_THUC_DON_TAM"] if td.get("ngoai_thuc_don_tam") else []) + (["MO_NEO_TAM"] if e and e.get("tinh") == "có*" else [])
    if td.get("da_loai"):
        co.append("DA_LOAI_GIA_TRI_VO_LY")
    return {"khoa": td.get("khoa"), "nganh": td.get("nganh"), "phuong_phap": pp,
            "vi_tri": "tạm ngoài thực đơn" if td.get("ngoai_thuc_don_tam") else (e or {}).get("vi_tri"),
            "ten_trong_thuc_don": (e or {}).get("ten"), "co": co, **({"da_loai": td["da_loai"]} if td.get("da_loai") else {})}


# Mỗi lần khởi động cập nhật cờ và độ rẻ tương đối. F2 dùng để hiển thị và xếp nhãn.
def do_them_chung(snap):
    """(phần in vào do_them của op start): cờ thị trường và độ rẻ tương đối so với rổ; ghi trạng thái Z2. Không bao giờ chặn start."""
    co = co_thi_truong.tu_bundle(snap)
    nd = nhan_diem.do_luong(snap)
    job.update_state(snap["snapshot_id"], "z2", co_thi_truong=co, nhan_theo_diem=nd)
    out = {}
    if co:
        out["co_thi_truong"] = {k: co.get(k) for k in ("co", "ly_do", "so_do", "ngay_du_lieu", "ngay_chay", "so_phien", "chi_hien_thi")}
    if nd:
        out["nhan_theo_diem"] = {"mo_ta": nhan_diem.mo_ta(), **{k: nd.get(k) for k in ("beta", "kc", "pb_hom_nay", "pb_hop_ly", "roe_ttm",
                                                                                      "ty_le_re_hon", "ghi_chu", "ms_truy_van")}}
    return out


def _co(flags):
    """Cờ của lượt dự phóng dạng {code, text}. Lô 41: tóm tắt của mô hình L1 ghi cờ dạng chuỗi "FUNDING_GAP: thiếu vốn …" (HPG 27/11:
    bài Dự phóng ghi "không gắn cờ nào" vì chỉ đọc dạng dict); đọc cả hai dạng."""
    out = []
    for f in flags or []:
        if isinstance(f, dict) and f.get("code"):
            out.append({"code": f.get("code"), "text": f.get("text") or f.get("detail") or ""})
        elif isinstance(f, str) and f.strip():
            m = re.match(r"^\s*([A-Z][A-Z0-9_]+)\s*:\s*(.*)$", f, re.S)
            out.append({"code": m.group(1), "text": m.group(2).strip()} if m else {"code": "LUU_Y", "text": f.strip()})
    return out


def l1_du_phong(snap, fam):
    """Node du-phong (lô 39): lượt dự phóng L1 và bài Dự phóng; không định giá. Lượt bị cổng của mô hình chặn thì từ chối kèm lý do."""
    sid = snap["snapshot_id"]
    rates, terms = qm.market()
    reset_z2(snap, engine="quick_model", family=fam, status="running", market={**rates, **terms})
    try:
        out = qm.forecast(snap, fam)
        brief = out.get("result") or {}
        run_id = brief.get("run_id")
        job.update_state(sid, "z2", run_id=run_id)
        stops = qm.blocking(snap, run_id) if out.get("status") == "ok" and run_id else [qm.reason_text(out)]
    except Exception as error:  # noqa: BLE001 - sau chạy thử 03/12 (A32): lỗi của lượt L1 thành từ chối có lý do, không để Z2 kẹt "running"
        why = f"mô hình dự phóng L1 lỗi khi chạy ({type(error).__name__}: {error})"[:300]
        return l1_refused(sid, "MODEL_ERROR", why, {"forecast": {}},
                          "Dừng node du-phong: báo nguyên lý do lỗi của mô hình L1, không tự đặt giả định.", phan="du_phong")
    if stops:
        if gia_du_phong(snap):
            reset_z2(snap, engine=kdp.ENGINE, route="FA_DU_PHONG", status=DU_PHONG_XONG,
                     du_phong={"status":"ngoai_pham_vi", "ly_do":" ".join(stops)})
            document = build_doc(snap, "du_phong")
            return raw_ok(dict(engine=kdp.ENGINE, status="ngoai_pham_vi", why=stops,
                               document=compact(document)), next_hint="Thiếu dự phóng. Dùng số đã công bố.")
        return l1_refused(sid, "MODEL_NOT_OK", "; ".join(stops), {"forecast": brief or out},
                          "Dừng node du-phong: báo nguyên lý do của mô hình L1, không tự đặt giả định.", phan="du_phong")
    rebased = out.get("rebased_from")
    job.update_state(sid, "z2", status=DU_PHONG_XONG, rebased_from=rebased, needs_review="REBASED" if rebased else None,
                     du_phong={"status": "xong"}, du_phong_co=_co(brief.get("flags")), du_phong_tom_tat=brief)
    document = build_doc(snap, "du_phong")
    return raw_ok({"engine": "quick_model", "status": DU_PHONG_XONG, "forecast": brief, "document": compact(document),
                   **({"left_out": out["left_out"]} if out.get("left_out") else {}),
                   **({"rebased_from": rebased, "needs_review": "REBASED"} if rebased else {})},
                  next_hint=DU_PHONG_HINT)


# Khóa FA3 theo quý BCTC, phiên bản và số cổ phiếu. Lần sau tính TA và giá theo ngày mới.
KHOA_FA3 = bool(qm.QM.get("khoa_fa3", True))
KHOA_FA3_NGAY = 200
KHOA_FA3_HINT = ("Định giá xong bằng FA3 đã khoá (quý BCTC mới nhất chưa đổi từ lần định giá trước, cờ FA3_KHOA): không gọi op choose. "
                 "Báo value_per_share, ngày khoá (khoa_fa3), price_12m (giá mục tiêu của mọi bản, TA tính lại), document; verdict pass.")


def quy_bctc(snap):
    """Quý BCTC mới nhất của bundle (cột period cuối của fundamentals_quarterly.csv, ví dụ 2026Q3); None khi không đọc được."""
    try:
        with open(qm._bundle(snap, "fundamentals_quarterly.csv"), newline="", encoding="utf-8") as f:
            ps = [(r.get("period") or "").strip() for r in csv.DictReader(f)]
    except OSError:
        return None
    ps = [p for p in ps if re.fullmatch(r"\d{4}Q[1-4]", p)]
    return max(ps) if ps else None


def khoa_fa3_doc(snap, basis, *, l1=None):
    """Bản khoá dùng được cho lượt này, hoặc None (kèm lý do không dùng, để ghi ở do_them)."""
    if not KHOA_FA3:
        return None, "tắt (flow.json z2.quick_model.khoa_fa3)"
    rec = job.load("stores", "fa3_khoa", f"{snap['ticker']}.json")
    if not rec:
        return None, "chưa có lượt định giá trước của mã"
    q, goc = quy_bctc(snap), phien_ban.doc().get("commit")
    lech = [x for x, ok in (("quý BCTC mới nhất đổi", q and rec.get("quy_bctc") == q), ("commit gốc của skill đổi", goc and rec.get("commit") == goc),
                            ("quy tắc đo biến động lợi nhuận đổi", (rec.get("q2") or {}) ==
                             (config.LO9F_Q["q2"] if config.LO9F_Q["q2"]["bat"] else {})),
                            ("cấu hình dự phóng L1 đổi", (rec.get("l1") or {}) == (l1 or {})),
                            ("ngày dữ liệu không sau lượt khoá", (rec.get("data_as_of") or "9") < snap["data_as_of"]),
                            ("số cổ phiếu đổi", str(rec.get("so_cp")) == str(basis.get("million")))) if not ok]
    if not lech:
        import datetime as dt
        n = (dt.date.fromisoformat(snap["data_as_of"]) - dt.date.fromisoformat(rec["data_as_of"])).days
        if n > KHOA_FA3_NGAY:
            lech.append(f"cách lượt khoá {n} ngày (> {KHOA_FA3_NGAY})")
    return (None, "; ".join(lech)) if lech else (rec, None)


def khoa_fa3_ghi(snap, basis, run_id, value):
    """Ghi bản khoá sau khi lượt L1 định giá xong (op choose). Lỗi ghi không chặn kết quả."""
    if not KHOA_FA3:
        return
    q, goc = quy_bctc(snap), phien_ban.doc().get("commit")
    if not q or not goc:
        return
    try:
        l1 = qm.model_doc(snap, run_id)["key"].get("l1") if (run_id or "").startswith("qmt:") else None
        job.save({"ticker": snap["ticker"], "quy_bctc": q, "commit": goc, "snapshot_id": snap["snapshot_id"], "data_as_of": snap["data_as_of"],
                  "ngay_khoa": snap["data_as_of"], "so_cp": basis.get("million"), "run_id": run_id, "value": value,
                  **({"l1": l1} if l1 else {}),
                  **({"q2": config.LO9F_Q["q2"]} if config.LO9F_Q["q2"]["bat"] else {})},
                 "stores", "fa3_khoa", f"{snap['ticker']}.json")
    except (OSError, qm.tools()["common"].Refuse) as error:
        print(f"khoa_fa3: không ghi được bản khoá: {error}", file=sys.stderr, flush=True)


def khoa_fa3_dung(snap, rec, run_id, data):
    """Lượt L1 dùng lại FA3 đã khoá: trạng thái Z2 done, giá 12 tháng với TA mới, bài Định giá; trả envelope như op choose xong."""
    sid = snap["snapshot_id"]
    k = {"ngay_khoa": rec.get("ngay_khoa"), "quy_bctc": rec.get("quy_bctc"), "snapshot_khoa": rec.get("snapshot_id"), "commit": rec.get("commit")}
    co = {"code": "FA3_KHOA", "text": f"giá trị cơ bản giữ như lần định giá ngày {rec.get('ngay_khoa')} (BCTC mới nhất vẫn là quý "
                                      f"{rec.get('quy_bctc')}); mục tiêu kỹ thuật và giá mục tiêu tính lại theo ngày dữ liệu"}
    old = rec["value"]
    value = {"fa_du_phong": 0, "ly_do_fa": "", **old, "flags": [*[f for f in old.get("flags") or [] if f.get("code") != "FA3_KHOA"], co], "khoa_fa3": k}
    job.save(value, "drafts", sid, "z2.quick_model.json")
    sync.audit(sid, "drafts/z2.quick_model.json", json.dumps(value, ensure_ascii=False))
    job.update_state(sid, "z2", status="done", fa3=value["value_per_share"], khoa_fa3=k,
                     value={x: value.get(x) for x in ("value_per_share", "range", "methods", "flags", "decided_by", "needs_review",
                                                      "phan_bien", "tham_khao", "luat_thuc_don", "nhan_dinh", "dps_trong_von_chu")})
    try:
        price = qm.price_12m(snap, job.run_state(sid), value, run_id)
    except Exception as error:  # noqa: BLE001
        price = {"refused": f"{type(error).__name__}: {error}"}
    job.update_state(sid, "z2", price_12m=price)
    document = build_doc(snap)
    return raw_ok({"engine": "quick_model", "status": "done", "run_id": run_id, "khoa_fa3": k, "value": with_pct(value), "price_12m": with_pct(price),
                   "document": compact(document), "tinh_huong": data.get("tinh_huong"), "thu_tu_xet": data.get("thu_tu_xet")},
                  next_hint=KHOA_FA3_HINT)


def boi_so_cung_pham_vi(snap, state, mt):
    """Dùng đúng ngoại lệ so sánh của F2 khi báo cáo tài chính đổi phạm vi hợp nhất."""
    from pathlib import Path
    from statistics import median
    from lib import dinh_gia_v2 as dg, f2_data, label
    if not mt or label.PHAT_LAI_G87 or not (state.get("kqkd") or {}).get("passed"):
        return
    _, _, docs, _, z2 = f2_data.load_run(snap["snapshot_id"])
    if not f2_data.Resolver(snap, docs, None, z2).pham_vi_hop_nhat:
        return
    folder = Path(snap["bundle_dir"])
    sector = str(dg.read_json(folder / "profile.json").get("icb_code", ""))
    market = dg.read_json(folder / "market_snapshot.json")
    for key in ("pe", "pb"):
        if key not in mt["boi_so"]:
            continue
        sample = dg.scope_peers(folder, snap["ticker"], snap["data_as_of"], sector, key.upper())
        current = dg.num(market.get(key))
        if sample and (not current or abs(median(sample.values()) / current - 1) > dg.LIMIT["circular"] + 1e-12):
            mt["boi_so"][key] = median(sample.values())
            mt["moc"][key] = "nhom_cung_pham_vi"
            mt["moc_c1f"].pop(key, None)
            mt.setdefault("nhom_so_sanh", {})[key] = sample
            mt["note"] = "Phạm vi hợp nhất thay đổi. Dùng bội số nhóm so sánh tại ngày dữ liệu cho phương pháp có nhóm."


def l1_dinh_gia(snap, chung=None, so_sanh=None):
    """Node dinh-gia (lô 39), lượt L1 đã dự phóng xong: bảng đo của công cụ định giá (menu), số đo thêm, thực đơn ngành, tình huống, thứ
    tự xét; chờ op choose. `chung`: do_them_chung (cờ thị trường, độ rẻ so với rổ)."""
    sid, state = snap["snapshot_id"], job.run_state(snap["snapshot_id"])
    z2 = state.get("z2") or {}
    basis, why = qm.share_basis(state, snap["data_as_of"])
    if basis is None:
        if "chưa có share_basis" in why and state.get("ho-so", {}).get("status") == "done":
            if backup := gia_du_phong(snap, 3):
                return luu_du_phong(snap, backup)
        z2doc.skip(snap, f"chưa định giá: thiếu share basis ({why})", "dinh_gia")
        return fail("ORDER", f"định giá cần share basis: {why}", fix="Chờ vai ho-so; share basis chờ xác nhận thì chuyên viên xác nhận.")
    run_id, brief = z2["run_id"], z2.get("du_phong_tom_tat") or {}
    reset_dinh_gia(snap, status="running", so_sanh_nhom=so_sanh)
    vin = qm.valuation_input(snap, basis, run_id)
    cxt = chat_xuc_tac(snap)
    if cxt:
        vin["catalysts"] = cxt
    menu = qm.valuation(vin)
    if menu.get("status") != "ok":
        if menu.get("code") in ("INPUT_MISSING", "NO_METHOD", "HISTORY_SHORT") and (backup := gia_du_phong(snap, 3)):
            return luu_du_phong(snap, backup)
        return l1_refused(sid, menu.get("code") or "VALUATION_REFUSED", qm.reason_text(menu), {"forecast": brief, "valuation": menu},
                          "Dừng node dinh-gia: báo nguyên lý do.")
    used = used_choices(z2, run_id)
    left = qm.QM["max_choices"] - used
    job.update_state(sid, "z2", choices=used)
    if left <= 0:
        return l1_refused(sid, "CHOICES_EXHAUSTED", f"lượt dự phóng {run_id} đã hết {qm.QM['max_choices']} lượt chọn",
                          {"forecast": brief}, "Dừng: verdict fail kèm các lý do bị từ chối trước đó.")
    job.update_state(sid, "z2", status="need_choice", choices=used)
    res = menu["result"]
    fc = dict(res.get("forecast") or {}, nam_da_cong_bo=_lich_su_luot(snap, vin))
    do_them, res = so_do_them(snap, dict(res, forecast=fc), vin)
    do_them["c1f2"] = _c1f2(fc)
    do_them.update(chung or {})
    if "so_sanh_nhom" in do_them:
        do_them["so_sanh_nhom"] = nhom_theo_phien(do_them["so_sanh_nhom"], res)
    mt = boi_so_ma_tran(res, do_them)
    boi_so_cung_pham_vi(snap, state, mt)
    if mt:
        mt["c1f2"] = do_them["c1f2"]
        do_them["ma_tran"] = mt
        do_them["tach_dinh_gia"] = tach_theo_luat(res, mt)
    do_them["chat_xuc_tac"] = cxt or []
    do_them["chat_xuc_tac_note"] = ("mã chất xúc tác dẫn trong lý do (vd CX1) cho phép bội số trên ma trận và trần lịch sử; chuyên viên xem"
                                    if cxt else "không có chất xúc tác trong 90 ngày tới hay vừa công bố: không vượt ma trận, trần lịch sử")
    td = None
    th = tinh_huong(res, brief.get("family") or z2.get("family"), do_them["nam_du_lieu"])
    if THUC_DON_BAT:
        base = thuc_don()["nganh"].get(snap.get("sector_key") or "") or thuc_don()["chung"]
        td = thuc_don_nganh(snap, res, thu_co_dinh(snap, vin, base["pp"], do_them))
        td.update(tinh_huong=th, **thu_tu_xet(td, th))
        co_moc = any(m.get("available") and m.get("anchors") and m.get("id") in ("pe", "pb")
                     for m in res.get("methods", []))
        if (not co_moc or not td["cho_phep"]) and (backup := gia_du_phong(snap, 2)):
            return luu_du_phong(snap, backup)
    rates, terms = qm.market()
    rebased = z2.get("rebased_from")
    data = {"engine": "quick_model", "status": "need_choice", "forecast": brief, "menu": with_pct(res), "do_them": do_them,
            "tinh_huong": th, **({"thuc_don_nganh": td, "thu_tu_xet": td["thu_tu_xet"]} if td else {}),
            # B7: cùng số ở dạng phần trăm để câu trả lời ghi "3,95%" vẫn có nguồn (hook answer_check so số nguyên văn).
            "market": {**rates, **terms, **{f"{k}_pct": round(v * 100, 6) for k, v in rates.items()},
                       "note": "ke = rf + beta × erp theo cấu hình thị trường này; rf_pct, erp_pct là cùng số ở dạng %"},
            "beta_2y": qm.beta(snap), "basis": basis["basis"], "choices_left": left,
            **({"rebased_from": rebased, "needs_review": "REBASED"} if rebased else {})}
    data = dong_luc.vao_goi(data, dong_luc.do(snap), "dinh_gia")
    # Lô 39: số của kết quả op start, để op choose kiểm số trong chữ agent viết (so_khong_nguon).
    job.update_state(sid, "z2", thuc_don=td, boi_so_5_nam=moc_5_nam(res), so_nguon=sorted(so_nguon(data, trong_chu=True)), so_chua_nguon=None,
                     chu_noi_bo=None, ma_tran=mt, lech_ma_tran=None, chat_xuc_tac=cxt or [], khoa_fa3=None,
                     boi_so_noi_tai=((do_them.get("boi_so_lien_mach") or {}).get("cau_noi_tai") or None))
    rec, khong = khoa_fa3_doc(snap, basis, l1=qm.model_doc(snap, run_id)["key"].get("l1"))
    if rec:  # việc 6: quý BCTC mới nhất chưa đổi từ lượt khoá
        return khoa_fa3_dung(snap, rec, run_id, data)
    data["do_them"]["khoa_fa3"] = {"dung": False, "ly_do": khong}
    return raw_ok(data, next_hint=CHOOSE_HINT)


def nhom_theo_phien(group, res):
    """Chỉ đưa trung vị theo phiên vào lời Định giá. Giữ bảng cuối tháng riêng cho F2."""
    out = dict(group)
    anchors = moc_5_nam(res)
    if "nguon" in out:
        out["nguon"] = out["nguon"].partition(", analysis.cycle_position")[0]
    for key in ("pe", "pb"):
        out.pop(key + "_5_nam", None)
        anchor = anchors.get(key, {})
        if anchor.get("p50") is not None:
            out[key + "_5_nam"] = dict(trung_vi_5_nam=anchor["p50"], tan_suat="theo phiên")
    return out


def moc_5_nam(res):
    """Mốc bội số 5 năm của chính mã từ bảng đo của công cụ định giá: {pe|pb: {today, p10, p25, p50, p75, p90}} (bài Định giá in so với
    lịch sử)."""
    out = {}
    for m in res.get("methods") or []:
        if m.get("id") in ("pe", "pb") and m.get("anchors"):
            a = {str(k[0]): _so(k[1]) for k in m["anchors"] if isinstance(k, (list, tuple)) and len(k) > 1}
            if m.get("today") not in (None, ""):
                a["today"] = _so(m["today"])
            if m.get("basis_note"):
                a["basis_note"] = m["basis_note"]
            out[m["id"]] = a
    return out


# Người dùng 30/11/2026: chỉ chọn 1 phương pháp định giá, không trộn; phương pháp khác chỉ để tham khảo và phản biện.
METHODS_COUNT = int(qm.QM.get("methods_count", 1))
PHAN_BIEN_MIN = 30


# Chuẩn hóa số dạng chuỗi ngay trước khi kiểm lựa chọn.
NUMBER_TEXT = re.compile(r"\s*[-+]?\d+(?:[.,]\d+)?\s*")
NUMBER_KEYS = ("weight", "multiple", "beta", "g")


def as_number(v):
    """Số của một chuỗi số hợp lệ ("7.05", "7,05"), else giữ nguyên giá trị."""
    if isinstance(v, str) and NUMBER_TEXT.fullmatch(v):
        x = float(v.strip().replace(",", "."))
        return int(x) if x.is_integer() and not re.search(r"[.,]", v) else x
    return v


def as_numbers(m):
    """Bản sao của một phương pháp trong choice, các khoá số (weight, multiple, beta, g) viết dạng chuỗi đã đổi sang số."""
    if not isinstance(m, dict):
        return m
    return {k: as_number(v) if k in NUMBER_KEYS else v for k, v in m.items()}


NGAY_ISO = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
NGAY_VN = re.compile(r"\b(\d{1,2})/(\d{1,2})/(20\d\d)\b")
CAU_TAM_NGOAI = re.compile(r"\b[Tt]ạm ngoài thực đơn(?: ngành)?\b")


def chu_loi(field, text, day=None):
    """Lỗi của một ô chữ agent viết (reason, phan_bien, nhan_dinh): chữ cấm của bài nghiên cứu; ngày sau ngày dữ liệu (lô 39)."""
    bad = []
    hit = next((m.group(0) for p in [r"(?i)\b(?:C1F2|ma\s+trận|công\s+cụ)\b", *BANNED] for m in [re.search(p, text)] if m), None)
    if hit:
        bad.append(f"{field}: có chữ cấm của bài nghiên cứu `{hit}`, viết lại")
    if day:
        for m in NGAY_ISO.finditer(text):
            if m.group(0) > day:
                bad.append(f"{field}: ngày {m.group(0)} sau ngày dữ liệu {day}")
        for m in NGAY_VN.finditer(text):
            iso = f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
            if iso > day:
                bad.append(f"{field}: ngày {m.group(0)} sau ngày dữ liệu {day}")
    return bad


def check_choice(choice, day=None):
    """(choice, problems): kiểm dạng lựa chọn trước khi chạy công cụ định giá, để không lựa chọn nào kết thúc bằng ngoại lệ.

    Đúng METHODS_COUNT (1) phương pháp, weight 1 (thiếu thì điền 1), `phan_bien` tuỳ chọn (chuỗi ≥ 30 ký tự, gộp về một dòng)
    đi cùng choice sang công cụ. Lô 39: `reason` cũng gộp về một dòng (xuống dòng làm bài Định giá trượt A2); `reason`, `phan_bien`,
    `nhan_dinh` không có chữ cấm, không có ngày sau `day` (ngày dữ liệu). Trả bản choice đã chuẩn hoá, không sửa đối số."""
    if isinstance(choice, str):
        try:
            choice = json.loads(choice)
        except ValueError as error:
            return None, [f"choice không phải JSON: {error}"]
    form = "choice = {decided_by, methods: {id: {weight: 1, multiple | beta, g, reason}}, phan_bien}"
    if not isinstance(choice, dict) or not isinstance(choice.get("methods"), dict) or not choice["methods"]:
        return None, [form]
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v == v  # noqa: E731
    bad = []
    choice = {**choice, "methods": {k: as_numbers(m) for k, m in choice["methods"].items()}}
    names = list(choice["methods"])
    if len(names) != METHODS_COUNT:
        bad.append(f"methods: chọn đúng {METHODS_COUNT} phương pháp định giá, đang có {len(names)} ({', '.join(names)}); không trộn "
                   "nhiều phương pháp, phương pháp khác chỉ để tham khảo, ghi vào phan_bien")
    methods = {}
    for name, m in choice["methods"].items():
        if not isinstance(m, dict):
            bad.append(f"{name}: phải là object")
            continue
        m = dict(m)
        if m.get("weight") is None:
            m["weight"] = 1
        elif not number(m["weight"]) or m["weight"] != 1:
            bad.append(f"{name}: weight phải là 1 (một phương pháp là toàn bộ giá trị cơ bản) hoặc bỏ trống, đang là {m['weight']!r}")
        if "multiple" in m and (not number(m["multiple"]) or m["multiple"] <= 0):
            bad.append(f"{name}: multiple là số dương")
        bad += [f"{name}: {k} là số" for k in ("beta", "g") if k in m and not number(m[k])]
        if isinstance(m.get("reason"), str):
            m["reason"] = " ".join(m["reason"].split())  # một dòng: bài Định giá in kèm dấu nguồn ở cuối dòng
            # Prompt yêu cầu cụm này ở nhánh dự phòng. Đổi sang lời thường trước khi kiểm chữ nội bộ.
            m["reason"] = CAU_TAM_NGOAI.sub(lambda hit: chu_noi_bo.doi(hit[0]), m["reason"])
            bad += chu_loi(f"methods.{name}.reason", m["reason"], day)
        methods[name] = m
    out = {**{k: v for k, v in choice.items() if k not in ("phan_bien", "nhan_dinh")}, "methods": methods}
    nd = choice.get("nhan_dinh")  # lô 39: ô agent viết của bài Định giá (nhận định), tuỳ chọn, ≥ 30 ký tự, một dòng
    if isinstance(nd, str) and nd.strip():
        nd = " ".join(nd.split())
        if len(nd) < PHAN_BIEN_MIN:
            bad.append(f"nhan_dinh: cần ít nhất {PHAN_BIEN_MIN} ký tự (đang {len(nd)}), hoặc bỏ trống")
        bad += chu_loi("nhan_dinh", nd, day)
        out["nhan_dinh"] = nd
    elif nd not in (None, ""):
        bad.append("nhan_dinh: là chuỗi chữ (nhận định về định giá của mã) hoặc bỏ trống")
    pb = choice.get("phan_bien")
    if isinstance(pb, str) and pb.strip():
        pb = " ".join(pb.split())  # một dòng: bài Z2 in kèm dấu nguồn ở cuối dòng
        if len(pb) < PHAN_BIEN_MIN:
            bad.append(f"phan_bien: cần ít nhất {PHAN_BIEN_MIN} ký tự (đang {len(pb)}), hoặc bỏ trống")
        bad += chu_loi("phan_bien", pb, day)
        out["phan_bien"] = pb
    elif pb not in (None, ""):
        bad.append("phan_bien: là chuỗi chữ (phương pháp khác cho giá bao nhiêu, vì sao không chọn) hoặc bỏ trống")
    return out, bad


SO_TRONG_CHU = re.compile(r"(?<![\w.,/])[-−]?(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+,\d+|\d+\.\d+|\d+)(?![\w])")
# Ngưỡng của luật (0,2–3 lần, 30%, P10…P90, g 3%) và cửa sổ thường gặp (52 tuần, 60/120/250 phiên): không cần nguồn.
SO_HANG = (0.2, 1.0, 3.0, 10.0, 20.0, 25.0, 30.0, 50.0, 52.0, 60.0, 75.0, 90.0, 100.0, 120.0, 250.0, 0.03)


def so_cua_chu(text):
    """[(chữ, giá trị, số chữ số thập phân)] các số trong một ô chữ (kiểu Việt Nam: 1.234,5; cũng nhận 2.16); bỏ ngày, năm, số nhỏ ≤ 12
    không thập phân, số dính chữ (T4, P10, S3, 2026F)."""
    text = NGAY_VN.sub(" ", NGAY_ISO.sub(" ", text))
    out = []
    for m in SO_TRONG_CHU.finditer(text):
        tok = m.group(1)
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", tok):
            v, dec = float(tok.replace(".", "").replace(",", ".")), len(tok.split(",")[1]) if "," in tok else 0
        elif "," in tok:
            v, dec = float(tok.replace(",", ".")), len(tok.split(",")[1])
        elif "." in tok:
            v, dec = float(tok), len(tok.split(".")[1])
        else:
            v, dec = float(tok), 0
        if dec == 0 and (abs(v) <= 12 or 1990 <= v <= 2100):
            continue
        out.append((tok, v, dec))
    return out


def so_nguon(obj, out=None, trong_chu=False):
    """Tập số (float) trong một cấu trúc JSON: số và chuỗi số. `trong_chu` (chỉ cho kết quả op start, chữ do công cụ viết): thêm số nằm
    trong câu chữ, đọc như so_cua_chu (sau chạy thử 03/12: MBB bị trả SO_CHUA_CO_NGUON vì 2,31 ở do_them.pbroe_ref_note). Không dùng cho
    trạng thái Z2: ở đó có chữ agent viết và số đã bị trả về (so_chua_nguon), đọc vào thì số chưa có nguồn tự thành có nguồn."""
    out = set() if out is None else out
    if isinstance(obj, dict):
        for v in obj.values():
            so_nguon(v, out, trong_chu)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            so_nguon(v, out, trong_chu)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        out.add(float(obj))
    elif isinstance(obj, str):
        try:
            out.add(float(obj))
        except ValueError:
            if trong_chu:
                out.update(v for _, v, _ in so_cua_chu(obj))
    return out


def so_khong_nguon(choice, nhan_dinh, z2_state):
    """[chữ số] trong reason, phan_bien, nhan_dinh không khớp số nào của kết quả op start (`so_nguon` lưu ở trạng thái Z2), của trạng
    thái Z2, của chính lựa chọn hay ngưỡng của luật, theo đúng số chữ số thập phân agent in (cả dạng phần trăm của tỷ lệ)."""
    have = set(z2_state.get("so_nguon") or []) | so_nguon({k: v for k, v in z2_state.items() if k not in ("so_nguon",)}) \
        | so_nguon(choice.get("methods")) | set(SO_HANG)
    if not z2_state.get("so_nguon"):
        return []  # job trước lô 39 (không lưu số của op start): không kiểm
    texts = [m.get("reason") or "" for m in (choice.get("methods") or {}).values()] + [choice.get("phan_bien") or "", nhan_dinh or ""]
    sai = []
    for text in texts:
        for tok, v, dec in so_cua_chu(text):
            tol = 0.5 * 10 ** -dec + 1e-9
            if not any(abs(abs(a) - v) <= tol or abs(abs(a) * 100 - v) <= tol for a in have):
                if tok not in sai:
                    sai.append(tok)
    return sai


def _chu_agent(choice, nhan_dinh):
    """[(ô, chữ)] các ô chữ agent viết của một lựa chọn: reason từng phương pháp, phan_bien, nhan_dinh."""
    out = [(f"methods.{k}.reason", (m or {}).get("reason")) for k, m in (choice.get("methods") or {}).items() if isinstance(m, dict)]
    return [(f, t) for f, t in out + [("phan_bien", choice.get("phan_bien")), ("nhan_dinh", nhan_dinh)] if isinstance(t, str) and t]


def chu_noi_bo_cua(choice, nhan_dinh):
    """[(ô, [chữ nội bộ])] của các ô chữ agent viết (lib/chu_noi_bo.tim); rỗng khi sạch."""
    return [(f, hits) for f, t in _chu_agent(choice, nhan_dinh) for hits in [chu_noi_bo.tim(t)] if hits]


def chu_noi_bo_why(chu):
    """Câu trả về agent khi chữ có chữ nội bộ: nêu từng ô và chữ, cách viết lời thường. Lô 41: thêm văn phong chủ dự án chốt và phép so
    sánh ngược chiều."""
    ds = "; ".join(f"{f}: {', '.join(xs)}" for f, xs in chu)
    sai = [x for _, xs in chu for x in xs if chu_noi_bo.so_sanh_sai(x)]
    return (f"chữ agent viết có chữ nội bộ hoặc trái văn phong bắt buộc: {ds}. Viết lại bằng lời thường cho người đọc: không mã tình huống "
            "(dùng tinh_huong.loi_thuong), không tên khoá hay cờ (nói nghĩa: ROE thấp hơn chi phí vốn), không id phương pháp (P/E, P/B, P/B "
            "theo ROE, thu nhập thặng dư), mốc 5 năm bằng lời (mức thấp, mức giữa, mức cao của 5 năm qua), 'hệ số beta 1,0, tăng trưởng "
            "dài hạn 3%', số kiểu Việt Nam (68.317,32), quý Q3/2026, ngày DD/MM/YYYY, 'hiện tại' (không 'hôm nay') cho bội số, 'tiềm năng "
            "tăng giá' (không 'upside'); không kể quy trình (thực đơn, thứ tự xét, lấy mức thấp và dừng, chuyên viên cần xem: viết 'Lưu ý "
            "giới hạn mô hình: …'), không 'đề xuất của AI', 'luận điểm sai nếu'"
            + (f"; so sánh ngược chiều ({'; '.join(sai)}): số đứng trước không lớn hơn (nhỏ hơn) số đứng sau, kiểm lại đúng bộ tham số "
               "(beta, g) của từng số" if sai else "")
            + "; lần gọi sau không trả về nữa: code đổi sang lời thường hoặc bỏ vế đó, kết quả mang cờ CHU_NOI_BO")


def lam_sach_lua_chon(choice, nhan_dinh):
    """(choice, nhan_dinh) với reason, phan_bien, nhan_dinh đã đổi sang lời thường (lib/chu_noi_bo.sach); ô thành rỗng thì reason dùng
    câu chung, phan_bien và nhan_dinh bỏ."""
    methods = {}
    for k, m in (choice.get("methods") or {}).items():
        if isinstance(m, dict) and isinstance(m.get("reason"), str) and m["reason"]:
            sach = chu_noi_bo.sach(m["reason"])[0]
            m = {**m, "reason": sach or "Phương pháp được ưu tiên trong bộ phương pháp định giá của ngành."}
        methods[k] = m
    out = {**choice, "methods": methods}
    if isinstance(choice.get("phan_bien"), str) and choice["phan_bien"]:
        pb = chu_noi_bo.sach(choice["phan_bien"])[0]
        if pb and len(pb) >= PHAN_BIEN_MIN:
            out["phan_bien"] = pb
        else:
            out.pop("phan_bien", None)
    if isinstance(nhan_dinh, str) and nhan_dinh:
        nhan_dinh = chu_noi_bo.sach(nhan_dinh)[0] or None
        if nhan_dinh and len(nhan_dinh) < PHAN_BIEN_MIN:
            nhan_dinh = None
    return out, nhan_dinh


def l1_choose(snap, z2_state, choice):
    """The model's valuation choice, checked and computed by the tool; every refused choice counts (z2.quick_model.max_choices)."""
    sid = snap["snapshot_id"]
    if z2_state.get("engine") != "quick_model" or z2_state.get("status") != "need_choice":
        return fail("ORDER", f"op choose chỉ nhận khi Z2 L1 đang chờ chọn (hiện: {z2_state.get('status') or 'chưa chạy'})",
                    fix="Gọi op start; Z2 đã xong hoặc đã dừng thì báo kết quả đó.")
    run_id = z2_state["run_id"]
    tries = used_choices(z2_state, run_id) + 1
    basis, why = qm.share_basis(job.run_state(sid), snap["data_as_of"])
    if basis is None:  # the job's inputs, not the choice: not counted
        return fail("ORDER", f"Z2 cần share basis: {why}", fix="Báo người vận hành.")
    inp = qm.valuation_input(snap, basis, run_id)  # a failure here is the system's, raised as TOOL_ERROR, not counted
    if z2_state.get("chat_xuc_tac"):  # việc 3: cùng danh mục chất xúc tác op start đã in
        inp["catalysts"] = z2_state["chat_xuc_tac"]
    choice, problems = check_choice(choice, snap["data_as_of"])
    nhan_dinh = (choice or {}).pop("nhan_dinh", None) if isinstance(choice, dict) else None
    so_sai, chu = None, None
    if not problems:  # lô 39: số trong chữ agent viết phải có nguồn ở kết quả op start, trạng thái Z2 hay chính lựa chọn
        so_sai = so_khong_nguon(choice, nhan_dinh, z2_state)
        chu = chu_noi_bo_cua(choice, nhan_dinh)  # lô 40: chữ nội bộ (khoá, cờ, T1–T4, P10, id phương pháp, số kiểu Anh)
        tra_so = so_sai and (z2_state.get("so_chua_nguon") or {}).get("run_id") != run_id  # một lần mỗi lượt dự phóng
        tra_chu = chu and (z2_state.get("chu_noi_bo") or {}).get("run_id") != run_id
        if tra_so or tra_chu:  # trả về MỘT lần (không tính lượt); lần sau nhận: số kèm cờ, chữ nội bộ code đổi sang lời thường
            whys, moi = [], {}
            if tra_so:
                moi["so_chua_nguon"] = {"run_id": run_id, "so": so_sai}
                whys.append("số không thấy trong kết quả op start (menu, do_them gồm do_them.so_sanh_nhom, forecast, tinh_huong, market) "
                            f"hay trạng thái Z2: {', '.join(so_sai)}. Sửa đúng số của công cụ (giữ cách làm tròn) rồi gọi lại; lần gọi sau "
                            "không trả về nữa: số còn thiếu nguồn thì kết quả mang cờ SO_CHUA_CO_NGUON (chuyên viên cần xem)")
            if tra_chu:
                moi["chu_noi_bo"] = {"run_id": run_id, "chu": chu}
                whys.append(chu_noi_bo_why(chu))
            job.update_state(sid, "z2", **moi)
            data = {"engine": "quick_model", "status": "need_choice", "problems": whys,
                    "choices_left": max(qm.QM["max_choices"] - used_choices(z2_state, run_id), 0)}
            if tra_so:
                data["so_chua_nguon"] = so_sai
            if tra_chu:
                data["chu_noi_bo"] = chu
            return envelope("refused", data, error={"code": "SO_CHUA_CO_NGUON" if tra_so else "CHU_NOI_BO", "message": "; ".join(whys)},
                            fix="Sửa số theo kết quả của công cụ, viết lại bằng lời thường rồi gọi op choose lại.")
        if chu:  # lần gọi sau khi đã báo: code đổi sang lời thường hoặc bỏ câu, không chặn
            choice, nhan_dinh = lam_sach_lua_chon(choice, nhan_dinh)
    td = z2_state.get("thuc_don")
    if not problems and td:  # luật thực đơn ngành: phương pháp phải nằm trong cho_phep của start
        ngoai = [k for k in choice["methods"] if k not in (td.get("cho_phep") or [])]
        if ngoai:
            problems = [f"methods: {', '.join(ngoai)} không có trong thực đơn ngành {td.get('nganh')} dùng được ở mã này; chọn một trong "
                        f"{', '.join(td.get('cho_phep') or []) or '(không có)'} (xem thuc_don_nganh của op start)"]
    lech = None  # việc 2 (09/12/2026): cổng thứ tự là kiểm cứng, không còn nhận lần gửi lại kèm lý do (cờ LECH_THU_TU không còn ở kết quả)
    if not problems and td and td.get("thu_tu_xet"):  # lô 38: thứ tự xét của công cụ (tình huống trước vị trí trong thực đơn)
        pp, dung = next(iter(choice["methods"])), phuong_phap_dung(td)
        if dung and pp != dung:
            truoc = z2_state.get("lech_thu_tu") or {}
            th = (td.get("tinh_huong") or {}).get("ma")
            why = (f"methods: {pp} khác phương pháp đầu theo thứ tự xét của công cụ ({th}: {', '.join(td['thu_tu_xet'])}): theo thứ tự là "
                   f"{dung}. vi_tri 'chính' của thực đơn không vượt thứ tự tình huống. Chọn {dung} (thứ tự là luật, code kiểm; lý do không "
                   "thay được thứ tự)")
            if truoc.get("run_id") != run_id:  # lần đầu mỗi lượt dự phóng: trả về, không tính lượt chọn
                job.update_state(sid, "z2", lech_thu_tu={"run_id": run_id, "phuong_phap": pp, "dung": dung, "tinh_huong": th})
                return envelope("refused", {"engine": "quick_model", "status": "need_choice", "problems": [why], "dung_thu_tu": dung,
                                            "thu_tu_xet": td["thu_tu_xet"], "tinh_huong": td.get("tinh_huong"),
                                            **({"ma_tran": z2_state["ma_tran"]} if z2_state.get("ma_tran") else {}),
                                            "choices_left": max(qm.QM["max_choices"] - used_choices(z2_state, run_id), 0)},
                                error={"code": "LECH_THU_TU", "message": why}, fix=f"Chọn {dung} theo thu_tu_xet.")
            problems = [why]
    co_mt = None
    if not problems and z2_state.get("ma_tran"):  # việc 2: bội số, tham số theo ma trận của luật
        pp = next(iter(choice["methods"]))
        why, co_mt = kiem_ma_tran(pp, choice["methods"][pp] or {}, z2_state["ma_tran"], z2_state.get("chat_xuc_tac"))
        if why:
            if (z2_state.get("lech_ma_tran") or {}).get("run_id") != run_id:  # lần đầu mỗi lượt dự phóng: trả về, không tính lượt
                job.update_state(sid, "z2", lech_ma_tran={"run_id": run_id, "phuong_phap": pp})
                return envelope("refused", {"engine": "quick_model", "status": "need_choice", "problems": [why],
                                            "ma_tran": z2_state["ma_tran"],
                                            "choices_left": max(qm.QM["max_choices"] - used_choices(z2_state, run_id), 0)},
                                error={"code": "LECH_MA_TRAN", "message": why}, fix="Gửi đúng bội số hay tham số theo do_them.ma_tran.")
            problems = [why]
    value, tu_dong = None, False
    if not problems:
        try:
            out = dinh_gia_ma_tran(inp, choice, z2_state.get("ma_tran"))
        except Exception as error:  # noqa: BLE001 - a choice the tool cannot read is a refused choice
            out = {"status": "refused", "code": "CHOICE_INVALID", "detail": f"{type(error).__name__}: {error}"}
        if out.get("status") != "ok":
            problems = [qm.reason_text(out)]
        elif float(out["result"].get("value_per_share") or 0) <= 0:
            problems = [f"giá trị mỗi cổ phiếu {out['result'].get('value_per_share')} ≤ 0"]
        else:
            brief = z2_state.get("du_phong_tom_tat") or {}
            value = fa_du_phong.kiem_co_so(snap, brief, out["result"])
            problems, td_moi, co_bt, thay = kiem_gia_tri(snap, td, choice, value)
            tu_dong = bool(problems)  # việc 4: chuyển phương pháp tự động của luật kiểm giá trị không tính lượt chọn
            if thay:  # lần thử trước gần giá hơn: tính lại lựa chọn đó
                out2 = dinh_gia_ma_tran(inp, thay, z2_state.get("ma_tran"))
                if out2.get("status") == "ok" and float(out2["result"].get("value_per_share") or 0) > 0:
                    choice, value = thay, fa_du_phong.kiem_co_so(snap, brief, out2["result"])
            if td_moi is not td:
                job.update_state(sid, "z2", thuc_don=td_moi)
                td = td_moi
            if problems:
                value = None
            elif co_bt:
                if backup := gia_du_phong(snap, 5, "pb"):
                    price = qm.close(snap)[0]
                    if (not backup.get("needs_review") or
                            fa_du_phong.khoang_cach(backup["value_per_share"], price) <
                            fa_du_phong.khoang_cach(value["value_per_share"], price)):
                        return luu_du_phong(snap, backup)
                bo = bo_fa3_neu_can(snap, td, value)  # lô 4: chưa đủ lịch sử + ngoài thực đơn + ngoài khoảng: không dùng FA3
                if bo:
                    value = {**value, "flags": [*(value.get("flags") or []), {"code": phu_thi_truong.CO_BO_FA3, "text": bo["cau"]}],
                             "needs_review": value.get("needs_review") or phu_thi_truong.CO_BO_FA3, "bo_fa3": bo}
                else:
                    value = {**value, "flags": [*(value.get("flags") or []), co_bt], "needs_review": value.get("needs_review") or "GIA_TRI_BAT_THUONG"}
    if problems and tu_dong:  # việc 4 (09/12/2026, điểm mở 9.2 mục 3): không tính lượt, phương pháp đã bị loại khỏi cho_phep nên không lặp
        left = qm.QM["max_choices"] - used_choices(z2_state, run_id)
        return envelope("refused", {"engine": "quick_model", "problems": problems, "choices_left": max(left, 0),
                                    "cho_phep": (td or {}).get("cho_phep"), "khong_tinh_luot": True},
                        error={"code": "GIA_TRI_NGOAI_KHOANG", "message": "; ".join(problems)},
                        fix="Lấy phương pháp kế tiếp trong thứ tự xét (cho_phep mới) rồi gọi op choose lại; lần này không tính lượt chọn.")
    if problems:
        left = qm.QM["max_choices"] - tries
        count_choice(sid, z2_state, run_id, tries)
        if left <= 0:
            job.update_state(sid, "z2", status="refused", refusal=f"CHOICE_REFUSED: {problems[0]}")
            z2doc.skip(snap, "định giá bị từ chối: hết lượt chọn (CHOICE_REFUSED)", "dinh_gia")
        return envelope("refused", {"engine": "quick_model", "problems": problems, "choices_left": max(left, 0)},
                        error={"code": "CHOICE_REFUSED", "message": "; ".join(problems)},
                        fix="Sửa đúng các mục nêu rồi gọi op choose lại." if left > 0 else "Hết lượt chọn: dừng, verdict fail kèm lý do.")
    # phan_bien, tham_khao: công cụ bản 90d30c0 trả cả hai; bản cũ (3f26cd8) không trả thì giữ phan_bien của choice, tham_khao vắng.
    if value.get("phan_bien") in (None, "") and choice.get("phan_bien"):
        value = {**value, "phan_bien": choice["phan_bien"]}
    if nhan_dinh:
        value = {**value, "nhan_dinh": nhan_dinh}
    value = {**value, **({"needs_review": z2_state["needs_review"], "rebased_from": z2_state.get("rebased_from")}
                         if z2_state.get("needs_review") else {})}
    if lech:
        value = {**value, "flags": [*(value.get("flags") or []), lech], "needs_review": value.get("needs_review") or "LECH_THU_TU"}
    if co_mt:  # việc 2, 3: bội số trên ma trận nhờ chất xúc tác
        value = {**value, "flags": [*(value.get("flags") or []), co_mt], "needs_review": value.get("needs_review") or co_mt["code"]}
    elif any(str(c.get("code") or "").startswith("CX") and c["code"] in " ".join(value.get("over_cap") or []) for c in z2_state.get("chat_xuc_tac") or []):
        value = {**value, "needs_review": value.get("needs_review") or "VUOT_TRAN_CHAT_XUC_TAC"}
    if chu:  # lô 40: chữ nội bộ đã đổi bằng code sau một lần trả về
        value = {**value, "flags": [*(value.get("flags") or []), {"code": "CHU_NOI_BO", "chu": [x for _, xs in chu for x in xs],
                 "text": "chữ agent viết còn chữ nội bộ sau một lần trả về: code đã đổi sang lời thường hoặc bỏ câu đó"}]}
    if so_sai:  # lần gọi sau khi đã báo một lần: nhận, chuyên viên xem
        value = {**value, "flags": [*(value.get("flags") or []), {"code": "SO_CHUA_CO_NGUON", "text": "chữ agent viết có số không thấy trong "
                 f"kết quả của công cụ: {', '.join(so_sai)}: chuyên viên cần xem"}], "needs_review": value.get("needs_review") or "SO_CHUA_CO_NGUON"}
    if td:
        value = {**value, "luat_thuc_don": luat_thuc_don(td, choice)}
        if lech:
            value["luat_thuc_don"]["co"] = [*value["luat_thuc_don"]["co"], "LECH_THU_TU"]
    for method in value.get("methods") or []:
        pp = method["id"]
        thought = (z2_state.get("boi_so_noi_tai") or {}).get(pp)
        expected = ((z2_state.get("ma_tran") or {}).get("boi_so") or {}).get(pp)
        reason = z2doc.ly_do_co_ky_eps((method.get("reason") or "").strip())
        if pp in (z2_state.get("ma_tran") or {}).get("nhom_so_sanh", {}):
            thought = None
        if thought and expected is not None and abs(float(method["multiple"]) - expected) <= MA_TRAN_DUNG_SAI:
            if thought not in reason:
                reason = cau_ngan([reason, thought])
        if qm.anchored_to_current(method) and qm.CURRENT_MULTIPLE_NOTE not in reason:
            reason = cau_ngan([reason, qm.CURRENT_MULTIPLE_NOTE])
        if reason:
            method["reason"] = reason
    value.update(fa_du_phong=0, ly_do_fa="")
    job.save(value, "drafts", sid, "z2.quick_model.json")
    sync.audit(sid, "drafts/z2.quick_model.json", json.dumps(value, ensure_ascii=False))
    count_choice(sid, z2_state, run_id, tries)
    bo = phu_thi_truong.bo_fa3(value)  # lô 4: FA3 tính ra nhưng không dùng (trạng thái fa3 trống, giá trị giữ để đối chiếu)
    job.update_state(sid, "z2", status="done", fa3=None if bo else value["value_per_share"],
                     value={k: value.get(k) for k in ("value_per_share", "range", "methods", "flags", "decided_by", "needs_review",
                                                      "fa_du_phong", "ly_do_fa", "phan_bien", "tham_khao", "luat_thuc_don", "nhan_dinh", "dps_trong_von_chu",
                                                      *(("bo_fa3",) if bo else ()))})
    try:  # FA3 into the target-price table, case 3 with the TA (ZT-27); its failure is reported beside the value
        price = qm.price_12m(snap, job.run_state(sid), value, run_id)  # lô 4: bỏ FA3 thì phu_thi_truong.ap_bo_fa3 trả giá tham khảo = TA
    except Exception as error:  # noqa: BLE001
        price = {"refused": f"{type(error).__name__}: {error}"}
    job.update_state(sid, "z2", price_12m=price)
    if not bo:  # lô 4: FA3 không dùng thì không khoá (lượt sau tính lại khi đủ lịch sử)
        khoa_fa3_ghi(snap, basis, run_id, value)  # việc 6
    document = build_doc(snap)
    return raw_ok({"engine": "quick_model", "status": "done", "run_id": run_id, "value": with_pct(value), "price_12m": with_pct(price),
                   "document": compact(document)},
                  next_hint=BO_FA3_HINT if bo else
                  "Z2 xong: báo value_per_share (FA3), range, phương pháp đã chọn, cờ, price_12m (giá mục tiêu của mọi bản)"
                  + (", needs_review" if z2_state.get("needs_review") else "") + ", doc_id của bài Z2; verdict pass.")


# Nhánh P/B lịch sử dùng cho chứng khoán, bảo hiểm và bất động sản đủ dữ liệu theo lib/khong_du_phong.py.
KDP_DONE_HINT = ("Định giá xong ở nhánh không dự phóng (P/B trung vị 5 năm × BVPS theo P/B của FIIN, code tính; mô hình L1 không hỗ "
                 "trợ họ này): không gọi thêm op nào. Báo value_per_share, price_12m (giá mục tiêu của mọi bản), "
                 "cờ KHONG_DU_PHONG, document (doc_id, summary của bài Định giá); verdict pass.")
DU_PHONG_HINT = ("Dự phóng xong: báo forecast (model, LNST mẹ dự phóng, cờ), document (doc_id của bài Dự phóng); định giá là việc của node "
                 "dinh-gia (valuation_flow). verdict pass.")
NGOAI_HINT = ("Mã ngoài phạm vi mô hình dự phóng L1: bài Dự phóng chỉ có số đã công bố; định giá không dự phóng ở node dinh-gia. "
              "Báo why, document; verdict pass.")
KDP_REFUSED_HINT = ("Nhánh định giá không dự phóng không định giá được: không có giá mục tiêu (B10), lý do đã ghi ở trạng thái Z2. Báo "
                    "nguyên code và why; verdict pass.")


def luat_khong_du_phong(snap):
    """Vị trí của phương pháp nhánh định giá không dự phóng trong thực đơn ngành của mã, ghi cạnh giá trị như luat_thuc_don của L1."""
    if not THUC_DON_BAT:
        return None
    td = thuc_don()
    key = snap.get("sector_key") or ""
    base = td["nganh"].get(key) or td["chung"]
    e = next((x for x in base["pp"] if x.get("cong_cu") == kdp.PP), None)
    return {"khoa": key or None, "nganh": base["nganh"], "phuong_phap": kdp.PP,
            "vi_tri": VI_TRI.get(e["thu_tu"], f"thứ {e['thu_tu']}") if e else "tạm ngoài thực đơn",
            "ten_trong_thuc_don": (e or {}).get("ten"), "co": [kdp.CO] + ([] if e else ["NGOAI_THUC_DON_TAM"])}


def khong_du_phong_run(snap, route, ztools_why, refused=None, chung=None, so_sanh=None, du_phong_l1=False):
    """Nhánh định giá không dự phóng của job (node dinh-gia, lô 39): giá trị, giá 12 tháng (ZT-27 trường hợp 3), bài Định giá. `refused`
    = {flow_dir, message} chỉ ở job cũ chạy sau khi ZT-95 từ chối; lô 39 không chạy ZT-95. `du_phong_l1` (l1-v273, bất động sản có lượt
    L1, khoá z2.khong_du_phong.bds_co_du_phong): giữ run_id, family của lượt L1 (bài Dự phóng, Bảng 5 đọc lượt đó), kỳ BVPS do cấu hình bất động sản quyết định."""
    sid = snap["snapshot_id"]
    run_id = (job.run_state(sid).get("z2") or {}).get("run_id") if du_phong_l1 else None
    if refused is None:
        reset_dinh_gia(snap, status="running", so_sanh_nhom=so_sanh)
        job.update_state(sid, "z2", engine=kdp.ENGINE, route=route)
    info = {"phuong_phap": kdp.PP, "ztools": ztools_why,
            **({"du_phong_l1": {"run_id": run_id, "khoa": "z2.khong_du_phong.bds_co_du_phong"}} if du_phong_l1 else {}),
            **({"ztools_refusal": refused["message"], "ztools_flow_dir": refused["flow_dir"]} if refused else {})}
    # Tình huống của nhánh (lô 38, cho agent): không dự phóng, một phương pháp do code tính, không có lựa chọn.
    th = {"ma": "KDP", "ten": "Không dự phóng",
          "dieu_kien": ([f"bất động sản có dự phóng L1 ({run_id}) nhưng giá trị cơ bản theo nhánh không dự phóng (khoá "
                         "z2.khong_du_phong.bds_co_du_phong)", ztools_why] if du_phong_l1 else
                        [f"mô hình L1 không hỗ trợ họ {kdp.ho_cua(route)} (FAMILY_UNSUPPORTED)", ztools_why]),
          "thu_tu_xet": [kdp.PP]}
    try:
        value = kdp.gia_tri(snap, job.run_state(sid), route, ztools_why, luat=luat_khong_du_phong(snap), du_phong_l1=du_phong_l1)
    except kdp.KhongDinhGia as no:
        step = {"NGOAI_KHOANG": 5, "THIEU_LICH_SU": 2, "THIEU_BCTC": 3, "THIEU_SO_CO_PHIEU": 3}.get(no.code)
        if step and (backup := gia_du_phong(snap, step, "pb")):
            return luu_du_phong(snap, backup)
        job.update_state(sid, "z2", engine=kdp.ENGINE, status="refused", route=route, flow_dir=None, refusal=f"{no.code}: {no.why}",
                         khong_du_phong={**info, "code": no.code, "ly_do": no.why})
        z2doc.skip(snap, f"định giá không dự phóng không định giá được ({no.code})", "dinh_gia")
        if refused:
            return envelope("refused", {"flow_dir": refused["flow_dir"], "engine": kdp.ENGINE, "code": no.code, "why": no.why},
                            error={"code": "TOOL_REFUSED", "message": f"{refused['message']}; nhánh định giá không dự phóng: {no.code}: {no.why}"},
                            fix="Dừng node Z2; báo nguyên lý do của ztools và của nhánh định giá không dự phóng (không có giá mục tiêu), "
                                "không tự định giá.")
        return raw_ok({"engine": kdp.ENGINE, "status": "refused", "code": no.code, "why": no.why, "route": route, "tinh_huong": th,
                       **({"do_them": chung} if chung else {})}, next_hint=KDP_REFUSED_HINT)
    if du_phong_l1 and run_id:  # l1-v273: EPS, BVPS năm dự phóng của lượt L1 (cùng phép công cụ định giá) cho bài Định giá, F2; giá trị không đổi
        value.update(qm.eps_bvps(snap, {"million": value["shares_million"], "source": value["shares_source"]}, run_id))
    bds = (value.get("bvps_dung") or {}).get("bvps_bds")
    note = kdp.GHI_CHU_GIA
    if bds:
        note = value["methods"][0]["reason"]
        th.update(ten="P/B trung vị 5 năm", dieu_kien=[note])
        info["ztools"] = note
    why = bds["ly_do"] if bds else ""
    value.update(fa_du_phong=int(bool(why)), ly_do_fa=why)
    job.save(value, "drafts", sid, kdp.DRAFT)
    sync.audit(sid, f"drafts/{kdp.DRAFT}", json.dumps(value, ensure_ascii=False))
    job.update_state(sid, "z2", engine=kdp.ENGINE, status="done", route=route, flow_dir=None, refusal=None, run_id=run_id,
                     fa3=value["value_per_share"], value={k: value.get(k) for k in kdp.VALUE_KEYS}, khong_du_phong=info)
    try:  # giá trị vào ZT-27 trường hợp 3 với TA của job, như FA3 của L1; lỗi ghi cạnh giá trị
        price = qm.price_12m(snap, job.run_state(sid), value, None, layer=kdp.lop_chuan(snap, value), note=note)
    except Exception as error:  # noqa: BLE001
        price = {"refused": f"{type(error).__name__}: {error}"}
    job.update_state(sid, "z2", price_12m=price)
    document = build_doc(snap, "dinh_gia")
    return raw_ok({"engine": kdp.ENGINE, "status": "done", "value": with_pct(value), "price_12m": with_pct(price),
                   "document": compact(document), "tinh_huong": th, "thu_tu_xet": [kdp.PP], **({"do_them": chung} if chung else {})},
                  next_hint=KDP_DONE_HINT)


def khong_du_phong_ket_qua(z2_state):
    """Kết quả đã có của nhánh định giá không dự phóng (op step sau khi nhánh chạy xong): đọc trạng thái, không tính lại."""
    done = z2_state.get("status") == "done"
    return raw_ok({"engine": kdp.ENGINE, "status": z2_state.get("status"), "value": with_pct(z2_state.get("value")),
                   "price_12m": with_pct(z2_state.get("price_12m")), **({} if done else {"why": z2_state.get("refusal")})},
                  next_hint=KDP_DONE_HINT if done else KDP_REFUSED_HINT)


def compact(document):
    """Phần của bài Z2 in cho agent (đầu ra skill_run nhỏ): doc_id, nơi lưu, lỗi, các số chính; bài đầy đủ ở kho và portal/."""
    pub = document.get("published") or {}
    return {"doc_id": document.get("doc_id"), "portal": pub.get("portal"), "store": (pub.get("store") or {}).get("state"),
            "defects": document.get("defects"), "summary": document.get("summary"),
            **({"skipped": document["skipped"]} if document.get("skipped") else {})}


def build_doc(snap, phan="dinh_gia"):
    """Bài Dự phóng (phan du_phong) hoặc bài Định giá (phan dinh_gia, SPEC-07 lô 39); lỗi dựng bài báo cạnh kết quả, không làm hỏng Z2."""
    try:
        return z2doc.publish_doc(snap, phan)
    except Exception as error:  # noqa: BLE001
        why = f"{type(error).__name__}: {error}"
        job.update_state(snap["snapshot_id"], z2doc.role_of(phan), passed=False, failed=True, built_by_code=True, defects=[why[:300]])
        return {"doc_id": None, "published": None, "defects": [why[:300]]}


def gia_du_phong(snap, step=1, preferred=None):
    from lib import fa_du_phong
    if not snap.get("bundle_dir"):
        return None
    td = thuc_don()
    group = td["nganh"].get(snap.get("sector_key"), td["chung"])
    first = next((k for k in group["thu_tu_code"] if k in ("pe", "pb", kdp.PP)), "pb")
    a = fa_du_phong.tinh(snap["bundle_dir"], snap["ticker"], snap["data_as_of"],
                        preferred or ("pe" if first == "pe" else "pb"), step)
    return fa_du_phong.thanh_gia(a) if a else None


def luu_du_phong(snap, value):
    sid = snap["snapshot_id"]
    job.save(value, "drafts", sid, kdp.DRAFT)
    sync.audit(sid, f"drafts/{kdp.DRAFT}", json.dumps(value, ensure_ascii=False))
    job.update_state(sid, "z2", engine=kdp.ENGINE, status="done", route="FA_DU_PHONG", refusal=None,
                     fa3=value["value_per_share"], value=value, khong_du_phong={"phuong_phap": value["methods"][0]["id"]})
    price = qm.price_12m(snap, job.run_state(sid), value, None)
    job.update_state(sid, "z2", price_12m=price)
    document = build_doc(snap, "dinh_gia")
    return raw_ok(dict(engine=kdp.ENGINE, status="done", value=value, price_12m=price,
                       document=compact(document)), next_hint="Nêu rõ FA dự phòng và lý do. Không tự đổi mức đã tính.")


def du_phong_start(snap):
    """op start của node du-phong (lô 39): lượt dự phóng L1 và bài Dự phóng; mã chứng khoán, bảo hiểm, bất động sản (L1 không hỗ trợ):
    bài Dự phóng chỉ có số đã công bố, ghi "ngoài phạm vi mô hình dự phóng"; mã khác L1 không hỗ trợ: không áp dụng (lô 39 không chạy
    ZT-95, không khoá FA, không FA2)."""
    sid = snap["snapshot_id"]
    fam, route = qm.family(snap)  # the L1 tool routes by ORGANIZATION
    loi_bds = None
    if fam and kdp.bds_giu(snap):
        # Bất động sản giữ cơ chế định giá cũ kể cả khi có dự phóng L1.
        try:
            out = l1_du_phong(snap, fam)
        except Exception as error:  # noqa: BLE001 - lỗi lượt L1 của bất động sản: về đường cũ, ghi lý do
            out = {"status": "error", "error": {"code": type(error).__name__, "message": str(error)}}
        if out.get("status") == "ok":
            return out
        e = out.get("error") or {}
        loi_bds = f"{e.get('code')}: {e.get('message')}"[:300]
        route = f"{kdp.L1_LOI}: {snap['ticker']}: bất động sản — {loi_bds}"  # kdp.ho_cua đọc tên họ như câu FAMILY_UNSUPPORTED
    elif fam:
        return l1_du_phong(snap, fam)
    if loi_bds or kdp.ap_dung(route, snap):
        why = (f"dự phóng L1 của bất động sản không dùng được ({loi_bds}): bài Dự phóng chỉ có số đã công bố" if loi_bds else
               f"ngoài phạm vi mô hình dự phóng L1 ({kdp.nhom(snap)}): {route}")
        reset_z2(snap, engine=kdp.ENGINE, route=route, status=DU_PHONG_XONG, du_phong={"status": "ngoai_pham_vi", "ly_do": why})
        document = build_doc(snap, "du_phong")
        return raw_ok({"engine": kdp.ENGINE, "status": "ngoai_pham_vi", "why": why, "document": compact(document)}, next_hint=NGOAI_HINT)
    why = (f"{snap['company_type']}: Z2 chỉ chạy cho họ COMPANY (H-26)" if snap["company_type"] not in z2.FAMILIES
           else f"mô hình L1 không hỗ trợ ({route}) và mã không thuộc chứng khoán, bảo hiểm, bất động sản: không dự phóng, không định giá")
    reset_z2(snap, status="not_applicable", route=route, refusal=why)
    z2doc.skip(snap, why, "du_phong")
    z2doc.skip(snap, why, "dinh_gia")
    return raw_ok({"status": "not_applicable", "why": why}, next_hint="Z2 không áp dụng cho mã này: verdict pass.")


def dinh_gia_start(snap):
    """op start của node dinh-gia (valuation_flow, lô 39): số so sánh nhóm (gói ZT-71, không bắt buộc), cờ thị trường, độ rẻ so với rổ;
    rồi nhánh L1 (bảng đo, chờ op choose) hoặc nhánh không dự phóng (tính ngay, dựng bài Định giá). Dự phóng chưa xong thì không định
    giá (B10: không có giá mục tiêu)."""
    sid = snap["snapshot_id"]
    z2_state = job.run_state(sid).get("z2") or {}
    dp = z2_state.get("du_phong") or {}
    if z2_state.get("status") == "done" and z2_state.get("engine") in ("quick_model", kdp.ENGINE):  # gọi lại: trả kết quả đã có
        dg = job.run_state(sid).get(z2doc.ROLE_DG) or {}
        return raw_ok({"engine": z2_state["engine"], "status": "done", "da_co": True, "value": with_pct(z2_state.get("value")),
                       "run_id": z2_state.get("run_id"),
                       "price_12m": with_pct(z2_state.get("price_12m")),
                       "document": {"doc_id": dg.get("doc_id"), "passed": dg.get("passed"), "summary": dg.get("summary")}},
                      next_hint="Định giá của lần chạy đã xong ở lần gọi trước: không chọn lại, không gọi op start nữa; báo kết quả đã có.")
    if z2_state.get("status") == "not_applicable":
        z2doc.skip(snap, z2_state.get("refusal") or "Z2 không áp dụng", "dinh_gia")
        return raw_ok({"status": "not_applicable", "why": z2_state.get("refusal")}, next_hint="Định giá không áp dụng cho mã này: verdict pass.")
    if dp.get("status") not in ("xong", "ngoai_pham_vi") or not z2_state.get("engine"):
        why = dp.get("ly_do") or f"chưa có dự phóng của lần chạy (trạng thái Z2: {z2_state.get('status') or 'chưa chạy'})"
        job.update_state(sid, "z2", **dict.fromkeys(("price_12m", "fa3", "value")))
        z2doc.skip(snap, f"chưa định giá: {why}", "dinh_gia")
        return fail("DU_PHONG_CHUA_XONG", f"định giá cần dự phóng của node du-phong: {why}",
                    fix="Dừng node dinh-gia: không có giá mục tiêu (B10); báo nguyên lý do của node du-phong, verdict fail.")
    so_sanh = so_sanh_nhom.lay(snap)
    chung = do_them_chung(snap)  # cờ thị trường, độ rẻ so với rổ
    # Nhánh không có dự phóng cũng không cung cấp thêm trung vị cuối tháng cho lời vai.
    chung["so_sanh_nhom"] = nhom_theo_phien(so_sanh_nhom.tom_tat(so_sanh), {})
    if z2_state.get("route") == "FA_DU_PHONG":
        value = gia_du_phong(snap)
        if value:
            return luu_du_phong(snap, value)
        return fail("THIEU_DU_LIEU", "Không còn cơ sở tính FA dự phòng tại ngày chốt.")
    if z2_state["engine"] == kdp.ENGINE:
        route = z2_state.get("route")
        why = kdp.LY_DO_BDS if kdp.nhom(snap) == "bất động sản" else f"{kdp.H26} nên không cho giá trị"
        return khong_du_phong_run(snap, route, why, chung=chung, so_sanh=so_sanh, du_phong_l1=bool(z2_state.get("run_id")))
    if z2_state["engine"] == "quick_model" and kdp.bds_giu(snap):  # l1-v273: bất động sản có dự phóng L1, dùng nhánh P/B trung vị
        return khong_du_phong_run(snap, z2_state.get("route"), kdp.CAU_BDS, chung=chung, so_sanh=so_sanh, du_phong_l1=True)
    return l1_dinh_gia(snap, chung, so_sanh)


def kiem_dau_vao(snap):
    saved = snap.get("dau_vao_dinh_gia")
    if saved is None:  # Lượt cũ chưa lưu dấu vết từ Prepare.
        return
    try:
        if qm.dau_vao_dinh_gia(snap) == saved:
            return
    except (ValueError, OSError):
        pass
    return fail("SAI_DAU_VAO_DINH_GIA", "Dữ liệu định giá đã thay đổi sau bước chuẩn bị.",
                fix="Chuẩn bị lại dữ liệu và chạy lại dự phóng trước khi định giá.")


def forecast_flow(args):
    """Node du-phong (lô 39): op start (dự phóng, bài Dự phóng), op doc (dựng lại bài Dự phóng). Định giá ở valuation_flow."""
    snap = job.snapshot(args["snapshot_id"])
    if error := kiem_dau_vao(snap):
        return error
    op = args.get("op")
    if op == "start":
        result = du_phong_start(snap)
        if result.get("status") == "ok":
            return raw_ok(dong_luc.vao_goi(result["data"], dong_luc.do(snap), "du_phong"), next_hint=result.get("next"))
        return result
    if op == "doc":
        z2_state = job.run_state(snap["snapshot_id"]).get("z2") or {}
        old = z2_state.get("engine") in ("quick_model", kdp.ENGINE) and z2_state.get("status") == "done"  # job trước lô 39
        if (z2_state.get("du_phong") or {}).get("status") not in ("xong", "ngoai_pham_vi") and not old:
            return fail("ORDER", f"op doc dựng bài Dự phóng khi dự phóng đã xong (hiện: {z2_state.get('status') or 'chưa chạy'})",
                        fix="Gọi op start.")
        document = build_doc(snap, "du_phong")
        return raw_ok({"engine": z2_state.get("engine"), "status": z2_state.get("status"), "document": compact(document)},
                      next_hint="Đã dựng lại bài Dự phóng từ state, không gọi mô hình.")
    if op in ("choose", "step"):
        return refuse("op", "lô 39: node du-phong chỉ dự phóng (op start, doc); chọn phương pháp, giá mục tiêu ở node dinh-gia "
                            "(scripts/valuation_flow.py op start, choose); không còn nhánh ztools (op step)")
    return refuse("op", "phải là start hoặc doc")


def valuation_flow(args):
    """Node dinh-gia (lô 39): op start (đo, nhánh không dự phóng tính ngay), op choose (FA3, giá mục tiêu, nhãn, bài Định giá), op doc
    (dựng lại bài Định giá từ state)."""
    snap = job.snapshot(args["snapshot_id"])
    if error := kiem_dau_vao(snap):
        return error
    op = args.get("op")
    z2_state = job.run_state(snap["snapshot_id"]).get("z2") or {}
    if op == "start":
        result = dinh_gia_start(snap)
        if result.get("status") == "ok" and result["data"].get("status") == "done":
            return raw_ok(dong_luc.vao_goi(result["data"], dong_luc.do(snap), "dinh_gia"), next_hint=result.get("next"))
        return result
    if op == "choose":
        return l1_choose(snap, z2_state, args.get("choice"))
    if op == "doc":
        if z2_state.get("status") != "done" or z2_state.get("engine") not in (kdp.ENGINE, "quick_model"):
            return fail("ORDER", f"op doc dựng bài Định giá khi định giá đã xong (hiện: {z2_state.get('status') or 'chưa chạy'})",
                        fix="Gọi op start rồi choose (L1); nhánh không dự phóng xong ngay ở op start.")
        document = build_doc(snap, "dinh_gia")
        return raw_ok({"engine": z2_state.get("engine"), "status": "done", "document": compact(document)},
                      next_hint="Đã dựng lại bài Định giá từ state, không gọi mô hình." if document.get("published")
                      else "Bài Định giá trượt tầng A: báo defects.")
    return refuse("op", "phải là start, choose hoặc doc")


if __name__ == "__main__":
    sys.exit(main("forecast_flow", forecast_flow, REQUIRED))
