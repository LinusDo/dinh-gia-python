"""bundle_build — node prepare: the data bundle of one ticker and date from FIIN on BigQuery, checked, as snapshot_id.

stdin: {"ticker", "data_as_of" (YYYY-MM-DD, T-1 or earlier), "trigger", "config_version", optional "sector_key",
"peers_extra", "analyst_price", "analyst_date", "analyst_method", "force", "force_reason"}. A bundle of the date is reused;
every call opens a new job (the last job's state is archived), unless that job is still running.

Bundle cũ hoặc thiếu cấu trúc được dựng lại. Bundle đủ nhưng chưa lấy được tỷ giá USD/VND
vì lỗi mạng, được bổ sung lên bản hiện hành (lib/bundle.upgrade): tệp cũ giữ nguyên byte, lý do ghi ở manifest.upgrades,
state/bundle-upgrade/, bản kiểm toán
bundle-upgrade/<thời điểm>.json và khoá bundle_upgrade của snapshot; bộ kiểm chạy sau khi bổ sung.

B11 (30/11/2026): lượt hỏng không tới finalize nên job cũ bị coi là đang chạy 15 phút. `force: true` kèm `force_reason`
(ít nhất 10 ký tự) bỏ qua JOB_RUNNING: trạng thái cũ vẫn được lưu vào state/archive/ như mọi lần mở job, bản ghi nhả khoá
ghi ở state/release/, bản kiểm toán job-release/<thời điểm>.json của job và khoá `job_release` của snapshot.
"""
import csv
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import shutil
import tempfile
import subprocess
import sys
import time

from lib import bundle, config, fiin, job, sync, ztools
from lib.envelope import envelope, fail, ok, refuse
from lib.roles import RUN_NOTE
from lib.runtime import main

REQUIRED = ["ticker", "data_as_of", "trigger", "config_version"]
TRIGGERS = ("schedule", "bctc", "event", "on_demand", "thu")  # thu: lượt chạy thử, node finalize không nạp KB (30/11/2026)
FORCE_KEYS = ("force", "force_reason")  # không vào params của snapshot (bản ghi nhả khoá giữ chúng)
JOB_QUIET_SECS = 15 * 60
# Tỷ giá USD/VND dùng chung giữa các job (stores/ được kéo về ở mọi lời gọi, lib/sync.scope): một ngày dữ liệu chỉ gọi bảng tỷ giá
# một lần, job sau (kể cả chạy song song sau đó) dùng lại đúng kết quả, không phụ thuộc mạng.
FX_CACHE = os.path.join(config.STORES, "fx")
FORCE_REASON_MIN = 10


def ticker_params(ticker):
    """The designer's row in references/tham-so-ma.csv: sector_key, peers_extra, analyst price, date, method; {} when absent."""
    try:
        with open(config.TICKER_PARAMS, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                if row.get("ma", "").strip().upper() == ticker:
                    return {k: v.strip() for k, v in row.items() if v and v.strip()}
    except FileNotFoundError:
        pass
    return {}


def sector_key_of(ticker):
    """The owner's ticker map (references/sector_keys.csv): sector_key, provisional cycle group, and the key the
    forecast runtime supports (runtime_du_kien; "khung chung" = none, the general frame)."""
    try:
        with open(config.SECTOR_KEYS, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                if row["ma"] == ticker:
                    runtime = (row.get("runtime_du_kien") or "").strip()
                    return (row.get("sector_key") or None, row.get("nhom_chu_ky_tam") or None,
                            None if runtime in ("", "khung chung") else runtime)
    except FileNotFoundError:
        pass
    return None, None, None


def bundle_check(bundle_dir, extra):
    """[đã ẩn]'s checker vendor/kiem_bundle.py (tai-lieu/14 mục 5), run isolated and read-only."""
    run = subprocess.run([sys.executable, "-I", config.BUNDLE_CHECK, bundle_dir, extra],
                         capture_output=True, text=True, timeout=120)
    lines = run.stdout.splitlines()
    return {"verdict": "ĐẠT" if "KẾT LUẬN: ĐẠT" in run.stdout else "KHÔNG ĐẠT",
            "errors": [l.strip()[5:].strip() for l in lines if l.strip().startswith("LỖI:")],
            "notes": [l.strip()[6:].strip() for l in lines if l.strip().startswith("CHÚ Ý:")],
            "summary": [l for l in lines if not l.strip().startswith(("LỖI:", "CHÚ Ý:", "KẾT LUẬN"))]
            + ([run.stderr[-300:]] if run.returncode else [])}


# Lỗi lịch sử ngắn của bộ kiểm (mã niêm yết chưa đủ 5 năm); runtime.json `lich_su_ngan.loi` ghi đè.
SHORT_HISTORY = (r"^valuation_history bắt đầu \S+, chưa đủ 5 năm$", r"^extra_history: giá chưa đủ 5 năm$",
                 r"^extra_history: \d+ quý, cần ít nhất 24$")
SHORT_VERDICT = "ĐẠT (lịch sử ngắn)"


def short_history(check):
    """Cờ lịch sử ngắn (PROVISIONAL, runtime.json `lich_su_ngan`): bộ kiểm không đạt chỉ vì mã niêm yết chưa đủ 5 năm (giá, bội số,
    24 quý) thì prepare chạy tiếp, các vai sau dùng phần lịch sử có. {errors, status} hoặc None (tắt, đạt, hay có lỗi khác)."""
    cfg = config.SETTINGS.get("lich_su_ngan") or {}
    if not cfg.get("bat") or check.get("verdict") == "ĐẠT" or not check.get("errors"):
        return None
    patterns = cfg.get("loi") or SHORT_HISTORY
    if not all(any(re.search(p, e) for p in patterns) for e in check["errors"]):
        return None
    return {"errors": list(check["errors"]), "status": cfg.get("trang_thai")}


def open_job(snapshot_id, force_reason=None):
    """Archives the last job's state and work folders; (None, bản ghi nhả khoá hoặc None), or (the JOB_RUNNING envelope, None)
    when that job is live and the call has no force_reason."""
    old = job.run_state(snapshot_id)
    beat = max((e.get("updated_at") or 0 for e in old.values()), default=0)
    live = bool(old) and RUN_NOTE not in old and time.time() - beat < JOB_QUIET_SECS
    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S')
    if live and not force_reason:
        return fail("JOB_RUNNING", f"job {snapshot_id} đang chạy (cập nhật {int(time.time() - beat)} s trước, chưa finalize)",
                    fix=f"Chờ job đó xong, hoặc chờ {JOB_QUIET_SECS // 60} phút không có cập nhật rồi chạy lại. Lượt trước đã hỏng "
                        f"(failed, cancelled, attention không gỡ) thì người vận hành gọi lại bundle_build với force=true và "
                        f"force_reason nêu id lượt hỏng."), None
    release = None
    if force_reason:
        # Bản ghi nhả khoá: ai cũng đọc lại được vì sao job cũ bị bỏ dù chưa finalize.
        release = {"snapshot_id": snapshot_id, "released_at": stamp, "reason": force_reason, "was_live": live,
                   "previous_roles": sorted(old), "previous_run_note": RUN_NOTE in old,
                   "previous_last_update_age_s": int(time.time() - beat) if beat else None,
                   "previous_states": {k: {f: v.get(f) for f in ("passed", "failed", "refused", "status", "pack_status")
                                           if f in v} for k, v in sorted(old.items())}}
        job.save(release, "state", "release", f"{snapshot_id}-{stamp}.json")
        sync.audit(snapshot_id, f"job-release/{stamp}.json", json.dumps(release, ensure_ascii=False, sort_keys=True))
    if old:
        job.save(old, "state", "archive", f"{snapshot_id}-{stamp}.json")
        shutil.rmtree(os.path.join(config.ROOT, "state", snapshot_id))
        # State no longer points at the old work folders, and FA locks keep their own copies.
        for old_dir in ("runs", "drafts"):
            shutil.rmtree(os.path.join(config.ROOT, old_dir, snapshot_id), ignore_errors=True)
    return None, release


def force_reason_of(args):
    """(lý do, None) khi lời gọi có force hợp lệ; (None, None) khi không force; (None, envelope từ chối) khi force thiếu lý do."""
    force = args.get("force")
    if force in (None, False, "", 0, "false"):
        return None, None
    reason = str(args.get("force_reason") or "").strip()
    if force not in (True, "true", 1) or len(reason) < FORCE_REASON_MIN:
        return None, refuse("force_reason", f"force cần true kèm force_reason ít nhất {FORCE_REASON_MIN} ký tự "
                                            "(vd id lượt hỏng và trạng thái của nó)")
    return reason, None


def sector_configs():
    """Cấu hình ZT-73/ZT-90 từ gói ztools (panel ngành, B5); lỗi thì {"error": lý do}, bundle vẫn dựng, panel vắng."""
    try:
        return bundle.load_sector_configs(ztools.package_path())
    except (OSError, ValueError, RuntimeError) as error:
        return {"error": f"{type(error).__name__}: {error}"[:300]}


def dung_moi(folder, extra, ticker, as_of, **kwargs):
    """Dựng riêng rồi đổi cả hai thư mục. Khôi phục bản trước nếu đổi không trọn."""
    with tempfile.TemporaryDirectory(dir=config.ROOT) as tmp:
        built = bundle.build(fiin.query, ticker, as_of, tmp, **kwargs)
        moved = []
        try:
            for key, dest in (("extra_history", extra), ("bundle_dir", folder)):
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                if os.path.exists(dest):
                    backup = os.path.join(tmp, key)
                    os.rename(dest, backup)
                    moved.append((backup, dest))
                os.rename(built[key], dest)
                moved.append((dest, built[key]))
                built[key] = dest
        except OSError:
            for src, dst in reversed(moved):
                os.rename(src, dst)
            raise
    return built


def bundle_build(args):
    ticker = str(args.get("ticker", "")).strip().upper()
    as_of = str(args.get("data_as_of", "")).strip()
    trigger = args.get("trigger")
    config_version = str(args.get("config_version", "")).strip()
    if not re.fullmatch(r"[A-Z0-9]{3,5}", ticker):
        return refuse("ticker", "không có trong danh sách niêm yết")
    try:
        as_of_date = dt.date.fromisoformat(as_of)
    except ValueError:
        return refuse("data_as_of", "không phải ngày dạng YYYY-MM-DD")
    if as_of_date >= dt.date.today():
        return refuse("data_as_of", f"{as_of} chưa phải T-1")
    if trigger not in TRIGGERS:
        return refuse("trigger", "phải là " + " | ".join(TRIGGERS))
    force_reason, refused = force_reason_of(args)
    if refused:
        return refused
    snapshot_id = f"{ticker}-{as_of.replace('-', '')}"
    lock = open(job.path("snap", snapshot_id + ".lock"), "w")
    fcntl.flock(lock, fcntl.LOCK_EX)  # two calls for one job build the bundle once
    params = {**ticker_params(ticker), **{k: v for k, v in args.items() if v not in (None, "", 0) and k not in FORCE_KEYS}}
    running, release = open_job(snapshot_id, force_reason)
    if running:
        return running
    mapped_key, cycle_group, runtime_key = sector_key_of(ticker)
    sector_key = str(params.get("sector_key") or mapped_key or "").strip() or None
    # The designer's override wins for the tools too; otherwise only a key the ztools runtime knows is passed.
    runtime_sector_key = str(params.get("sector_key") or runtime_key or "").strip() or None
    folder = os.path.join(config.ROOT, "data", ticker, "bundle", as_of.replace("-", ""))
    extra = os.path.join(config.ROOT, "data", ticker, "extra_history", as_of.replace("-", ""))
    sector = {"cycle_group": cycle_group, "sector_key": runtime_sector_key}
    upgrade = None
    try:
        with open(os.path.join(folder, "manifest.json")) as f:
            old_manifest = json.load(f)
    except (FileNotFoundError, ValueError):
        old_manifest = None
    if isinstance(old_manifest, dict) and bundle.dung_lai_duoc(folder, extra, old_manifest):
        built = {"bundle_dir": folder, "extra_history": extra, "company_type": old_manifest["company_type"], "reused": True}
        if bundle.needs_upgrade(old_manifest):
            # Chỉ làm mới nguồn đến hạn khi cấu trúc đã đủ.
            try:
                upgrade = bundle.upgrade(fiin.query, folder, sector=sector, sector_configs=sector_configs(), fx_cache=FX_CACHE)
            except Exception as error:  # noqa: BLE001 — phần bổ sung không được làm hỏng bundle cũ vẫn dùng được
                built["warnings"] = [f"bổ sung bundle lên bundle_version {bundle.BUNDLE_VERSION} không xong, dùng nguyên bản "
                                     f"cũ (lần sau bổ sung lại): {type(error).__name__}: {error}"[:400]]
        # Quý trống mọi cột KQKD (BID 2025Q3 trong bundle 27/11): dựng từ báo cáo luỹ kế STATUS 1, ghi đúng ô của quý đó.
        try:
            quarter_fill = bundle.fill_upgrade(fiin.query, folder)
        except Exception as error:  # noqa: BLE001 — không làm hỏng bundle cũ vẫn dùng được
            quarter_fill = None
            built.setdefault("warnings", []).append(f"dựng quý trống từ báo cáo luỹ kế không xong, dùng nguyên bundle: "
                                                    f"{type(error).__name__}: {error}"[:400])
        if quarter_fill and quarter_fill.get("written"):
            stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S")
            quarter_fill = {"snapshot_id": snapshot_id, "bundle_dir": folder, "filled_at": stamp, **quarter_fill}
            job.save(quarter_fill, "state", "bundle-upgrade", f"{snapshot_id}-quy-{stamp}.json")
            sync.audit(snapshot_id, f"bundle-upgrade/quy-{stamp}.json", json.dumps(quarter_fill, ensure_ascii=False, sort_keys=True))
            upgrade = {**(upgrade or {}), "quarter_fill": quarter_fill}
        if refreshed := bundle.nang_cap_ty_so_cu(folder):
            upgrade = {**(upgrade or {}), "ty_so_tinh_lai": refreshed}
        if upgrade:
            stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S")
            upgrade = {"snapshot_id": snapshot_id, "bundle_dir": folder, "upgraded_at": stamp, **upgrade}
            job.save(upgrade, "state", "bundle-upgrade", f"{snapshot_id}-{stamp}.json")
            sync.audit(snapshot_id, f"bundle-upgrade/{stamp}.json", json.dumps(upgrade, ensure_ascii=False, sort_keys=True))
    else:
        try:
            extra_peers = params.get("peers_extra") or ()
            if isinstance(extra_peers, str):
                extra_peers = [t.strip().upper() for t in extra_peers.split(",") if t.strip()]
            built = dung_moi(folder, extra, ticker, as_of, peers_extra=tuple(extra_peers),
                             sector=sector, sector_configs=sector_configs(), fx_cache=FX_CACHE)
        except ValueError as error:
            return envelope("refused", None, error={"code": "INPUT_MISSING", "message": str(error)})
    analyst = None
    if params.get("analyst_price"):
        analyst = {"price": float(params["analyst_price"]), "date": params.get("analyst_date"),
                   "method": params.get("analyst_method")}
    with open(os.path.join(built["bundle_dir"], "manifest.json"), "rb") as f:
        manifest = f.read()
    snap = {"snapshot_id": snapshot_id, "ticker": ticker, "data_as_of": as_of, "trigger": trigger,
            "config_version": config_version, "bundle_dir": built["bundle_dir"], "extra_history": built["extra_history"],
            "company_type": built["company_type"], "sector_key": sector_key, "runtime_sector_key": runtime_sector_key,
            "cycle_group": cycle_group,
            "analyst": analyst, "params": {k: v for k, v in params.items() if k not in ("ticker", "data_as_of")},
            "hash": hashlib.sha256(manifest).hexdigest(), "build_warnings": built.get("warnings", []),
            "check": bundle_check(built["bundle_dir"], built["extra_history"]),
            "taken_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    from lib import hai_chieu, qm
    snap["ta_hai_chieu"] = hai_chieu.tu_snap(snap)
    short = short_history(snap["check"])
    if short:
        # Mã niêm yết chưa đủ 5 năm (VCK, TCX, GEE, VPL 30/11): chạy tiếp có cờ; lỗi gốc của bộ kiểm giữ ở check.errors.
        snap["check"] = {**snap["check"], "verdict": SHORT_VERDICT, "lich_su_ngan": True}
        snap["lich_su_ngan"] = short
        snap["build_warnings"] = list(snap["build_warnings"]) + ["lịch sử ngắn: " + "; ".join(short["errors"])]
    try:
        snap["dau_vao_dinh_gia"] = qm.dau_vao_dinh_gia(snap)
    except (OSError, ValueError):
        # Vẫn trả tóm tắt các quý vừa bổ sung khi dữ liệu thị trường không đạt.
        snap["dau_vao_dinh_gia"] = {}
        snap["check"]["verdict"] = "KHÔNG ĐẠT"
        snap["check"]["errors"].append("Thiếu hoặc sai dữ liệu thị trường dùng cho định giá.")
    panel_dir = os.path.join(built["bundle_dir"], "sector_panel")
    if os.path.exists(os.path.join(panel_dir, "panel.csv")):
        snap["sector_panel_dir"] = panel_dir  # B5: role_pack truyền vào sa_pack (sector.panel_dir) cho ZT-73
    if release:
        snap["job_release"] = release
    if upgrade:
        snap["bundle_upgrade"] = upgrade
    job.save(snap, "snap", snapshot_id + ".json")
    sync.audit(snapshot_id, "snapshot.json", json.dumps(snap, ensure_ascii=False, sort_keys=True))
    sync.audit(snapshot_id, "bundle/manifest.json", manifest)
    check = snap["check"]
    data = {"snapshot_id": snapshot_id, "ticker": ticker, "data_as_of": as_of, "company_type": snap["company_type"],
            "sector_key": snap["sector_key"], "analyst": snap["analyst"], "bundle_check": check, "ta_hai_chieu": snap["ta_hai_chieu"],
            "build_warnings": snap["build_warnings"]}
    if release:
        data["job_release"] = {k: release[k] for k in ("released_at", "reason", "was_live", "previous_roles")}
    if upgrade:
        # Bổ sung chỉ có quý dựng từ luỹ kế (bundle đã ở bản mới, BID 27/11) thì không có khoá của bổ sung theo bản.
        data["bundle_upgrade"] = {k: upgrade[k] for k in ("from_version", "to_version", "added", "sector_panel") if k in upgrade}
        if "quarter_fill" in upgrade:
            data["bundle_upgrade"]["quarter_fill"] = {k: upgrade["quarter_fill"][k] for k in ("quarters_from_cumulative", "written")}
    if short:
        data["lich_su_ngan"] = short
    if check["verdict"] not in ("ĐẠT", SHORT_VERDICT):
        # H-60: a bundle that fails the check is never handed to a tool; pull again into a new folder.
        return envelope("refused", data, error={"code": "BUNDLE_CHECK_FAILED", "message": "; ".join(check["errors"])},
                        fix="Không gọi tool vai. Báo lỗi; kéo lại dữ liệu vào thư mục mới rồi kiểm lại.")
    return ok(data, next_hint="Các vai gọi role_pack với snapshot_id này.")


if __name__ == "__main__":
    sys.exit(main("bundle_build", bundle_build, REQUIRED))
