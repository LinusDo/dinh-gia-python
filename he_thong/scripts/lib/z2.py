"""Z2 through ZT-95 forecast.flow (Z2-FLOW.md) and the FA lock after it (ZT-96, ZT-97, ZT-27; tai-lieu/13)."""
import hashlib
import json
import os
import shutil

from lib import config, job, sync, ztools
from lib.envelope import fail, raw_ok
from lib import roles
from lib.roles import FLOW, resolve

Z2 = FLOW["z2"]
# H-56: the opening is fixed by flow.json, never chosen by the agent. H-26: Z2 only for the listed families.
OPENING, FAMILIES = Z2["opening"], set(Z2["families"])
DONE_HINT = ("Z2 xong và đã chạy khoá FA: báo done, fa_lock (lock_status, G1–G7, price_12m) và document (doc_id, summary của bài Z2 "
             "dựng bằng code khi khoá hiệu lực); verdict pass khi lock_status active và có price_12m.")


def inputs(snap, state):
    """forecast.flow's start input, every field filled from the job (flow.json z2.inputs); (input, [missing]).
    Nhánh ztools (ZT-95, BĐS…) cần đủ mọi đầu vào, kể cả đầu vào `optional` của họ L1 (B10)."""
    files, missing = {}, []
    for field, source in Z2["inputs"].items():
        if field.startswith("_"):
            continue
        files[field], lacking = resolve(source, state, need_pass=False)
        if lacking:
            missing.append(f"{field} ({source['from']})")
    return {"ticker": snap["ticker"], "data_as_of": snap["data_as_of"], "bundle_dir": snap["bundle_dir"],
            "extra_history": snap["extra_history"], **files,
            "opening": OPENING.get(snap["company_type"], "last_fy"), "store": os.path.join(config.STORES, "fstore"),
            "pin_store": os.path.join(config.STORES, "pins"),
            **({"sector_key": key} if (key := roles.runtime_sector_key(snap)) else {})}, missing


def view(flow, flow_dir):
    """What the agent sees of a flow state: the pending model requests, or the done block."""
    data = {"status": flow.get("status"), "path": flow.get("path"), "flow_dir": flow_dir,
            "model": flow.get("model"), "warnings": (flow.get("warnings") or [])[:12]}
    pending = flow.get("need_model")
    if pending:
        data["need_model"] = {"step": pending.get("step"), "attempt": pending.get("attempt"), "roles": pending.get("roles"),
                              "requests": [{"role": r.get("role"), "duty_vi": r.get("duty_vi"),
                                            "prompt_static": (r.get("prompt_block") or {}).get("static"),
                                            "prompt_variable": (r.get("prompt_block") or {}).get("variable"),
                                            "slots": [s.get("id") if isinstance(s, dict) else s for s in r.get("slots") or []],
                                            "retry_block": (r.get("retry") or {}).get("block")}
                                           for r in pending.get("requests") or []]}
    done = flow.get("done")
    if done:
        data["done"] = {"fa3": done.get("fa3"), "case3": {k: (done.get("case3") or {}).get(k) for k in ("case", "price", "code")},
                        "markdown": done.get("markdown"), "run": done.get("run"), "first_pin": done.get("first_pin"),
                        "pin": done.get("pin"), "proposed": done.get("proposed"), "next_vi": done.get("next_vi")}
    return data


def lock_after(snap):
    """The FA lock right after Z2; its failure is reported beside Z2, never into Z2's state."""
    try:
        lock = fa_lock(snap)
    except Exception as error:  # noqa: BLE001
        return {"error": {"code": "TOOL_ERROR", "message": f"{type(error).__name__}: {error}"}}
    return lock.get("data") if lock["status"] == "ok" else {"error": lock.get("error")}


def _run_answer(flow_dir, run_file):
    """The answer file the Z2 run used (first pin: answers/; short path: the review pack's keep answer), by its sha256."""
    try:
        with open(run_file) as f:
            want = json.load(f).get("answer_sha256")
    except (OSError, ValueError, TypeError):
        return None
    for base, _, files in os.walk(flow_dir):
        for name in sorted(files):
            if name.endswith(".json"):
                with open(os.path.join(base, name), "rb") as f:
                    if hashlib.sha256(f.read()).hexdigest() == want:
                        return os.path.join(base, name)
    return None


def fa_lock(snap):
    """ZT-96 z2_gate on copies of the stores, ZT-97 fa_lock check/propose, then the trial 12-month price (ZT-27)."""
    sid = snap["snapshot_id"]
    state = job.run_state(sid)
    z2 = state.get("z2") or {}
    flow_dir = z2.get("flow_dir")
    if z2.get("status") != "done" or not flow_dir:
        return fail("ORDER", "khoá FA chạy sau Z2 xong", fix="Chờ node du-phong ra done.")
    with open(os.path.join(flow_dir, "flow_state.json")) as f:
        flow = json.load(f)
    run_file = ((flow.get("done") or {}).get("run") or {}).get("file")
    run_file = os.path.join(flow_dir, run_file) if run_file else job.find_file(flow_dir, "forecast_run.json")
    pack_file = job.find_file(flow_dir, "forecast_pack.json")
    answer = _run_answer(flow_dir, run_file)
    pin_id = (flow.get("pin") or flow.get("first_pin") or {}).get("pin_id") or z2.get("pin_id")
    inp, missing = inputs(snap, state)
    if missing:
        return fail("ORDER", "khoá FA cần " + ", ".join(missing))
    base = job.next_dir("runs", sid, "fa_lock")
    steps = {}
    # ZT-96 reruns the run: it gets copies of the stores, never the real ones.
    for name in ("fstore", "pins"):
        if os.path.isdir(os.path.join(config.STORES, name)):
            shutil.copytree(os.path.join(config.STORES, name), os.path.join(base, "copy-" + name))
    gate_in = {"forecast_run": run_file, "pack": pack_file, "store": os.path.join(base, "copy-fstore"),
               "pin_store": os.path.join(base, "copy-pins"), "fa2": inp["fa2"], **({"answer": answer} if answer else {})}
    gate, gate_files = ztools.run("z2_gate", gate_in, os.path.join(base, "z2_gate"))
    steps["z2_gate"] = {"status": gate.get("status"), **((gate.get("meta") or {}).get("result") or {})}
    lock = {"ticker": snap["ticker"], "lock_store": os.path.join(config.STORES, "locks"), "bundle_dir": snap["bundle_dir"],
            "fa2": inp["fa2"], "share_basis": inp["share_basis"], "forecast_run": run_file,
            **({"z2_gate": gate_files["z2_gate.json"]} if "z2_gate.json" in gate_files else {}),
            **({"pin_id": pin_id} if pin_id else {})}

    def call(op, extra=None):
        result, files = ztools.run("fa_lock", {"op": op, **lock, **(extra or {})}, job.next_dir("runs", sid, "fa_lock", op))
        report = {}
        if "fa_lock.json" in files:
            with open(files["fa_lock.json"]) as f:
                report = json.load(f)
        return result, report

    result, check1 = call("check")
    if result.get("status") != "ok":
        return fail("TOOL_REFUSED", f"fa_lock check {ztools.refusal_text(result)}")
    steps["check"] = check1.get("status")
    active = check1 if check1.get("status") == "unchanged" else None
    if check1.get("status") in ("changed", "no_lock"):
        extra = {"analyst_reference": snap["analyst"]} if snap.get("analyst") else {}
        result, proposed = call("propose", extra)
        if result.get("status") != "ok":
            return fail("TOOL_REFUSED", f"fa_lock propose {ztools.refusal_text(result)}")
        steps["propose"] = {"status": proposed.get("status"), "lock_id": (proposed.get("lock") or {}).get("lock_id"),
                            "criteria": [{"id": c.get("id"), "status": c.get("status"), "reason_vi": c.get("reason_vi")}
                                         for c in proposed.get("criteria") or []]}
        if proposed.get("status") == "active":
            _, active = call("check")
            steps["check_after"] = (active or {}).get("status")
    data = {"steps": steps, "lock_status": "active" if active else (steps.get("propose") or {}).get("status")}
    if not active:
        job.update_state(sid, "fa_lock", **data)
        # A proposed lock waits for chuyen_vien or chu_du_an: the harness never approves.
        return raw_ok(data, next_hint="Bản khoá chưa hiệu lực: dừng, chuyển chuyên viên hoặc chủ dự án approve.")
    args27 = (active.get("lock") or {}).get("zt27_args") or {}
    tp_in = {"ticker": snap["ticker"], "reference_date": snap["data_as_of"], "ta_score": inp["ta_score"], **args27,
             "layers_config": os.path.join(ztools.package_path(), Z2["layers_config"])}  # H-58: interim layers, else ZT-27 gives case 2
    tp, tp_files = ztools.run("target_price", tp_in, os.path.join(base, "target_price"))
    if tp.get("status") == "ok" and "target_price.json" in tp_files:
        with open(tp_files["target_price.json"]) as f:
            doc = json.load(f)
        data["price_12m"] = {"case": doc.get("case"), "tp": doc.get("tp"), "active_layer": doc.get("active_layer"),
                             "fa2": (active.get("lock") or {}).get("fa2"), "fa3": (active.get("lock") or {}).get("fa3"),
                             # Thành phần của giá (như price_12m nhánh L1): bài Z2 nhánh ztools và Bảng 5 đọc lại đúng tệp này.
                             "ta": ((doc.get("ta") or {}).get("scale") or {}).get("value_on_adjusted_scale"),
                             "weights": doc.get("weights"), "file": os.path.relpath(tp_files["target_price.json"], config.ROOT),
                             "note_vi": "Giá 12 tháng của Z2 (FA3 đã khoá × 0,5 + TA × 0,5, lớp tạm): giá mục tiêu của mọi bản "
                                        "(quyết định D1, 30/11/2026); giá ruleset đã tắt. H-57: năm hiện hành chưa neo "
                                        "lũy kế quý; bản khoá PROVISIONAL."}
    else:
        data["price_12m"] = {"refused": ztools.refusal_text(tp)}
    job.update_state(sid, "fa_lock", **data)
    sync.audit(sid, "fa_lock.json", json.dumps(data, ensure_ascii=False, default=str))
    return raw_ok(data)
