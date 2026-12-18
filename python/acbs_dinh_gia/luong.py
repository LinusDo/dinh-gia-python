"""Nối hai thao tác gốc với đầu vào đã xác nhận và đầu ra công bố."""

import os
import sys
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from .cau_hinh import CORE

os.environ.update(RT_S3_BUCKET="", RT_ZTOOLS_PATH=str(CORE / "vendor"), RT_FIIN_OFF="1")
for k in ("RT_F2_REPLAY", "RT_REPLAY", "RT_G87"):
    os.environ.pop(k, None)
sys.path[:0] = [str(CORE / "scripts"), str(CORE / "vendor")]
import lib
import forecast_flow as ff
from valuation_flow import valuation_flow
from lib import (
    config as config,
    bundle as bundle,
    fiin,
    job,
    qm,
    so_co_phieu,
    ztools,
    hai_chieu,
    z2doc,
)
from lib import dinh_gia_v2 as dg, khong_du_phong as kdp, fa_du_phong as fa_du_phong
from ztools.core import ToolContext
from ztools.tools.zt04_share_basis import tool as zt04


def cong_cu(name, inp, work):
    if name != "share_basis":
        raise RuntimeError("Ngoài phạm vi tính toán")
    folder = Path(work)
    folder.mkdir(parents=True, exist_ok=True)
    result = zt04.run(inp, ToolContext(workdir=folder)).to_json()
    return result, {p.name: str(p) for p in folder.glob("*.json")}


def co_phieu(snap, confirmation):
    sid = snap["snapshot_id"]
    folder = job.next_dir("runs", sid, "shares")
    inp = dict(bundle_dir=snap["bundle_dir"], as_of=snap["data_as_of"])
    if confirmation:
        inp["confirmation"] = confirmation
    result, files = cong_cu("share_basis", inp, folder)
    if not files:
        code = (result.get("refusal") or {}).get("code")
        job.save(
            dict(tool_calls=[dict(tool="share_basis", code=code)]),
            folder,
            "sa_pack.json",
        )
        path, why = so_co_phieu.ap_dung(folder, inp["bundle_dir"], inp["as_of"])
        if not path:
            raise ValueError(f"Không chốt được cổ phiếu {code}, {why}")
    job.update_state(sid, so_co_phieu.NGUON["from"], pack_dir=folder, status="done")


def chon(snap, manual):
    sid = snap["snapshot_id"]
    out = valuation_flow(dict(snapshot_id=sid, op="start"))
    start = out.get("data") or {}
    seen = set()
    while (job.run_state(sid).get("z2") or {}).get("status") == "need_choice":
        state = job.run_state(sid)
        z = state["z2"]
        pp = ff.phuong_phap_dung(z["thuc_don"])
        if not pp:
            start["tu_choi"] = dict(
                code="HET_PHUONG_PHAP",
                message="Không còn phương pháp trong thứ tự xét.",
            )
            return start
        if pp in seen:
            raise ValueError(str(out.get("error") or "Hết phương pháp hợp lệ"))
        seen.add(pp)
        proposed = ff.gia_tri_theo_luat(snap, state)
        mt = z["ma_tran"]
        params = (
            {"multiple": mt["boi_so"][pp]}
            if pp in mt["boi_so"]
            else {k: mt[k] for k in ("beta", "g")}
        )
        reason = "Áp dụng thứ tự và tham số do hệ thống xác định."
        catalyst = manual.get("catalyst")
        if catalyst:
            if not any(
                r["code"] == catalyst["code"] and r["text"] == catalyst["text"]
                for r in z.get("chat_xuc_tac") or []
            ):
                raise ValueError("Chất xúc tác không trùng sự kiện có trong lượt chạy")
            reason += " Có xác nhận " + catalyst["code"] + "."
        choice = dict(
            decided_by="code", methods={pp: dict(weight=1, reason=reason, **params)}
        )
        out = valuation_flow(dict(snapshot_id=sid, op="choose", choice=choice))
        if (out.get("error") or {}).get("code") == "GIA_TRI_NGOAI_KHOANG":
            continue
        if (out.get("error") or {}).get("code") == "CHOICE_REFUSED":
            # Chỉ GIA_TRI_NGOAI_KHOANG đổi thực đơn. Các từ chối khác phải giữ nguyên.
            start["tu_choi"] = out["error"]
            return start
        if (
            out["status"] == "ok"
            and proposed
            and dg.num(proposed["value_per_share"])
            != dg.num(job.run_state(sid)["z2"]["fa3"])
        ):
            raise ValueError("Giá trị khi chọn khác giá trị theo luật")
        break
    if out["status"] != "ok":
        raise ValueError(out.get("error"))
    return start


def cong_bo(snap, state, manual):
    z = state["z2"]
    v = z.get("value") or {}
    methods = [
        {**r, "weight": float(r["weight"]) * 100} for r in v.get("methods") or []
    ]
    fields = {"f2.rec.fa3": z.get("fa3"), "f2.val.methods": methods}
    if z.get("run_id") and (z["engine"] == "quick_model" or kdp.co_du_phong_l1(z)):
        x = z2doc.Inputs(snap, state, gia=False)
        years = {
            p: int(p[:4]) for p in x.cols if p[:4].isdigit() and p.endswith(("F", "A"))
        }
        for name, key in (
            ("is.npat_parent", "npat_parent"),
            ("bs.equity_parent", "equity_parent"),
        ):
            fields["f2.fin." + name] = {p: x.line(key, y) for p, y in years.items()}
        fields["f2.fin.dps"] = {p: x.dps(y)[0] for p, y in years.items()}
        if x.family != "bank" and x.shares:
            basis, _ = qm.share_basis(state, snap["data_as_of"])
            inp = qm.valuation_input(snap, basis, z["run_id"])
            case = qm.tools()["valuation"].Case(qm.model_doc(snap, z["run_id"]), inp)
            if case.fc and case.off:
                y = case.fc[0]
                fields["f2.fin.ratio.eps_core"] = {y + "F": round(float(case.eps[y]))}
    data = dict(
        ticker=snap["ticker"],
        data_as_of=snap["data_as_of"],
        fields=[dict(code=k, value=a) for k, a in fields.items()],
        z2=z,
        can_cu_fa=v.get("can_cu_fa"),
        co_so_cong_bo=next((r for r in methods if r.get("co_so_cong_bo")), None),
    )
    for key in (
        "scope_change",
        "legal_red_flag",
        "requires_sotp",
        "dividend_schedule",
        "ra_soat",
        "notes",
        "qa",
        "source_check",
        "qualitative",
    ):
        if key in manual:
            data[key] = manual[key]
    return dg.build_payload(
        data, snap["bundle_dir"], verified_actions=manual.get("verified_actions")
    )


def tinh(snap, manual, query, mode="bao-cao"):
    from . import dashboard, lich, dem
    from lib import nam_tam
    from contextlib import ExitStack

    original = qm.dataset

    def dataset(current, fam):
        folder, left = original(current, fam)
        snap["co"].extend(
            lich.cat(folder, snap["data_as_of"], snap.get("lich_g194", ()))
        )
        cho = nam_tam.chuan_bi(folder)[1].get(snap["ticker"].lower(), {}).get("cho")
        if cho:
            snap["co"].append("CHO_DU_SO_CA_NAM")
        return folder, left

    snap["co"] = []
    sid = snap["snapshot_id"]
    if "dau_vao_dinh_gia" not in snap:
        snap["dau_vao_dinh_gia"] = qm.dau_vao_dinh_gia(snap)
    snap["ta_hai_chieu"] = hai_chieu.tu_snap(snap)
    job.save(snap, "snap", sid + ".json")
    # Hai trường mà luồng gốc đọc từ hồ sơ do chuyên viên lập.
    scope = (manual.get("scope_change") or {}).get("since")
    if scope:
        job.update_state(sid, "kqkd", passed=True, doc_id=sid)
    interface = SimpleNamespace(
        load_run=lambda s: (None, None, None, None, job.run_state(s)["z2"]),
        Resolver=lambda *a: SimpleNamespace(pham_vi_hop_nhat=scope),
    )
    opts = {
        k: manual[k]
        for k in (
            "one_offs",
            "dividend_policy",
            "cash_dividend_per_share",
            "shares_outstanding",
        )
        if k in manual
    }
    with (
        ExitStack() as stack,
        patch.object(lib, "f2_data", interface, create=True),
        patch.object(fiin, "query", query),
        patch.object(ztools, "run", cong_cu),
        patch.object(ff, "build_doc", lambda *a, **kw: {}),
        patch.object(qm, "forecast", partial(qm.forecast, l1=opts or None)),
    ):
        if mode == "dashboard":
            stack.enter_context(
                patch.object(qm, "dividend_policy", dem.co_tuc(qm.dividend_policy))
            )
            stack.enter_context(patch.object(qm, "dataset", dataset))
            stack.enter_context(patch.object(fa_du_phong, "lich_su", dashboard.bo_sung))
            if not dashboard.co_phieu(snap):
                snap["co"].append("THIEU_SO_CO_PHIEU")
                state = {
                    "z2": {
                        "status": "thieu_so_co_phieu",
                        "refusal": "Thiếu số cổ phiếu tại ngày chốt",
                    }
                }
                return dashboard.ket_qua(snap, state), state, {}
        else:
            co_phieu(snap, manual.get("confirmation"))
        fc = ff.forecast_flow(dict(snapshot_id=sid, op="start"))
        if fc["status"] != "ok":
            raise ValueError(fc.get("error"))
        if mode == "dashboard":
            start, state = dashboard.chon(snap)
            return dashboard.ket_qua(snap, state), state, start
        start = chon(snap, manual)
        state = job.run_state(sid)
        z = state["z2"]
        if z.get("status") == "done" and (z.get("price_12m") or {}).get("refused"):
            raise ValueError(z["price_12m"]["refused"])
        p = cong_bo(snap, state, manual)
        return p, state, start
