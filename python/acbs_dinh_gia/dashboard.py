"""G159 lấy thẳng kết quả ma trận. G165 bổ sung cơ sở công bố."""

from pathlib import Path
from .luong import ff, qm, dg, fa_du_phong, job, valuation_flow, kdp
from .cau_hinh import P
from .gia import tron_gia


def bo_sung(root, day, method):
    # Chuỗi theo ngày của G165 được ưu tiên sau lịch sử bội số chính mã.
    start = fa_du_phong.cua_so(day, P["nam"])
    other = (
        "ty_so_bo_sung" if (root / "ty_so_bo_sung.csv").exists() else "valuation_daily"
    )
    return {
        r["date"]: v
        for name in (other, "valuation_history")
        for r in dg.rows(root / (name + ".csv"))
        if start <= r["date"] < day and (v := dg.num(r.get(method))) and v > 0
    }


def chon(snap):
    sid = snap["snapshot_id"]
    # Với bất động sản đủ lịch sử, G159 dùng P/B chính mã cả khi L1
    # không dự phóng được. Chỉ chuyển G165 khi nhánh này thiếu dữ liệu.
    z = job.run_state(sid)["z2"]
    if z.get("route") == "FA_DU_PHONG" and kdp.bds_giu(snap):
        history = kdp.so_phien_pb(snap)
        if history and history["n"] >= history["can"]:
            job.update_state(sid, "z2", route=kdp.LY_DO_BDS)
    out = valuation_flow(dict(snapshot_id=sid, op="start"))
    start = out.get("data") or {}
    state = job.run_state(sid)
    z = state["z2"]
    if z.get("status") != "need_choice":
        if out["status"] != "ok" and not z.get("value"):
            start["ly_do"] = str(out.get("error"))
        return start, state
    pp = ff.phuong_phap_dung(z["thuc_don"])
    mt = z["ma_tran"]
    multiple = mt["boi_so"].get(pp)
    value = None
    if pp in ("pe", "pb") and multiple:
        basis, _ = qm.share_basis(state, snap["data_as_of"])
        inp = qm.valuation_input(snap, basis, z["run_id"])
        case = qm.tools()["valuation"].Case(qm.model_doc(snap, z["run_id"]), inp)
        result = case.run(pp, multiple=multiple)
        if "refused" not in result:
            base = float(next(iter(result["inputs"].values())))
            fa = multiple * base
            if ff.KHOANG[0] <= fa / inp["price"] <= ff.KHOANG[1]:
                choice = dict(
                    decided_by="code",
                    methods={
                        pp: dict(
                            weight=1,
                            multiple=multiple,
                            reason="Áp dụng bội số theo ma trận.",
                        )
                    },
                )
                check = ff.dinh_gia_ma_tran(inp, choice, mt)
                if check.get("code") == "RERATING_UNSUPPORTED":
                    snap["co"].append("VUOT_TRAN_CONG_CU")
                value = dict(
                    methods=[
                        dict(id=pp, base=base, multiple=multiple, weight=1, value=fa)
                    ],
                    value_per_share=fa,
                    flags=case.flags,
                )
            else:
                snap["co"].append("GIA_TRI_NGOAI_KHOANG")
    if not value:
        value = ff.gia_du_phong(snap)
    z.update(value=value, fa3=value and value["value_per_share"], status="done")
    return start, state


def ket_qua(snap, state):
    z = state["z2"]
    fc = dict(weights=dg.weights(snap["data_as_of"]), eps={}, bvps={})
    if (z.get("run_id") or "").startswith("qmt:"):
        basis, _ = qm.share_basis(state, snap["data_as_of"])
        inp = qm.valuation_input(snap, basis, z["run_id"])
        try:
            case = qm.tools()["valuation"].Case(qm.model_doc(snap, z["run_id"]), inp)
            for k in ("eps", "bvps"):
                fc[k] = {y + "F": float(x) for y, x in getattr(case, k).items()}
        except qm.tools()["common"].Refuse:
            snap["co"].append("THIEU_CO_SO_L1")
    p = dict(
        forecast=fc, earnings=dict(eps_core_fwd12m=dg.forward(fc["eps"], fc["weights"]))
    )
    value = state["z2"].get("value") or {}
    row = next(iter(value.get("methods") or []), {})
    if value.get("fa_du_phong") and row.get("id") == "pb":
        row = dict(row, id="pb_cong_bo_p50")
    bds = (value.get("bvps_dung") or {}).get("bvps_bds")
    if bds and not bds["ly_do"]:
        row = dict(row, id="pb")
    # Cổng công bố của bộ hồ sơ đã kiểm tại ngày chốt.
    blocked = {
        "PC1": "K3 Có sự kiện pháp lý, kiểm toán hoặc hạn chế giao dịch trọng yếu.",
        "VIC": "Bội số ngành không phù hợp và thiếu dữ liệu định giá từng phần.",
    }
    fa = dg.num(value.get("value_per_share"))
    ref = snap.get("ta_hai_chieu") or {}
    ta = ref.get("target_3m")
    price = qm.close(snap)[0]
    w = P["trong_so_ta"] if fa is not None else 1
    tp_chinh_xac = dg.target(fa, ta, w) if fa is not None else ta
    tp = tron_gia(tp_chinh_xac)  # giá công bố làm tròn trăm đồng như F2; tiềm năng tính theo số này
    p.update(
        price=price,
        ta_reference=ref,
        technical=dict(target=ta),
        tp=tp,
        tp_chinh_xac=tp_chinh_xac,
        upside_pct=(tp / price - 1) * 100 if tp is not None and price else None,
        kdg_reasons=[],
        warning_codes=snap["co"],
        requires_sotp=False,
        scope_change=dict(flag=False),
        rules=dict(trong_so_ta=w),
        valuation=dict(
            method=row.get("id"),
            target_multiple=row.get("multiple"),
            base_value=row.get("base"),
            fundamental_value=fa,
        ),
        ly_do_chan_bao_cao=blocked.get(snap["ticker"]) if snap["data_as_of"] == "2026-12-08" else None,
        fa_du_phong=bool(bds and bds["ly_do"]) or value.get("fa_du_phong"),
        ly_do_fa=(bds and bds["ly_do"]) or value.get("ly_do_fa"),
    )
    return p


def co_phieu(snap):
    # Cùng cơ sở RTD3 với G83. Đã qua ngày giao dịch mới xét sự kiện quyền.
    b = Path(snap["bundle_dir"])
    s = dg.read_json(b / "market_snapshot.json")
    n = dg.num(s.get("shares_outstanding"))
    stamp = s.get("ratio_date")
    if not n or n <= 0 or not stamp or stamp > snap["data_as_of"]:
        return False
    job.save(
        dict(
            schema="share_basis.output@1",
            basis="post",
            shares_used=n,
            dates=dict(count_date=stamp),
        ),
        str(b),
        "share_basis.json",
    )
    job.update_state(snap["snapshot_id"], "ho-so", pack_dir=str(b), status="done")
    return True
