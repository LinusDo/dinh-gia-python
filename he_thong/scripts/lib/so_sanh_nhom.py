"""Số so sánh nhóm của bài Định giá (lô 39, 02/12/2026, PROVISIONAL): bài Định giá dựng bằng code nên không còn gói ZT-71 sa-dinh-gia
cho ô agent viết; gói đó chỉ còn chạy một lần ở valuation_flow op start để lấy

- dữ kiện so sánh nhóm `pc.<cột>.{subject, median, percentile, peer.<MÃ>}` (công cụ research.peer_compare của ZT-71) và khối
  `peer_table` (rổ, số mã của trung vị); vị trí bội số so với 5 năm của chính mã `cp.valuation.pe.*` (dải trung bình ± độ lệch chuẩn) và
  `val.{pe,pb}_{now, median_5y, sd_5y, sigma}` (công cụ analysis.cycle_position): bài Định giá in lại đúng các id này trong ti-data (F2
  đọc Bảng 9, P/E trung bình, trung vị 5 năm, so với trung vị lịch sử từ `ti:dinh-gia:…` như trước, cùng định nghĩa cửa sổ của ZT-71),
  nguồn là hash đầu ra của từng công cụ;
- tệp scores.json (ZT-26) ở pack_dir của vai dinh-gia: S0 không có S3 của bản tổng hợp (roles.tong-hop.upstream.scores).

Không lấy FA2, giá ruleset hay điểm S3 của gói. Gói không dựng được (vai ptkt trượt, ZT-71 từ chối) thì bài Định giá ghi THIẾU ĐẦU VÀO
cho phần so sánh nhóm, không chặn định giá (B10).
"""
import json
import os

from lib import job, ztools
from lib.gate import split_doc

ROLE = "dinh-gia"


def lay(snap):
    """{facts: [mục pc.* của ti-data gói], hash, ref, as_of} hoặc {ly_do}; ghi pack, pack_dir của vai dinh-gia khi gói dựng được."""
    sid = snap["snapshot_id"]
    try:
        import role_pack  # script cùng thư mục scripts/ (đường dẫn của skill); lỗi thì op start vẫn chạy, không có số nhóm
        inp, missing = role_pack.pack_input(snap, ROLE, job.run_state(sid))
        if missing:
            return {"ly_do": f"chưa có bài đạt của {missing} để dựng số so sánh nhóm"}
        result, files = ztools.run("sa_pack", inp, job.next_dir("runs", sid, ROLE, "pack"))
        if result.get("status") != "ok" or "sa_pack.json" not in files:
            return {"ly_do": "công cụ so sánh nhóm không cho kết quả (" + ztools.refusal_text(result)[:160] + ")"}
        with open(files["sa_pack.json"], encoding="utf-8") as f:
            pack = json.load(f)
    except Exception as error:  # noqa: BLE001 - số so sánh nhóm không bắt buộc
        return {"ly_do": f"công cụ so sánh nhóm lỗi ({type(error).__name__})"}
    job.update_state(sid, ROLE, pack=files["sa_pack.json"], pack_dir=os.path.dirname(files["sa_pack.json"]), pack_status=pack.get("status"))
    out = tu_goi(pack, snap["data_as_of"])
    if out.get("facts"):
        out["nhom"] = muc_nhom(snap.get("bundle_dir"), [f["id"].split(".peer.", 1)[1] for f in out["facts"] if ".peer." in f["id"]])
    return out


def muc_nhom(bundle_dir, peers=None):
    """Mức ICB của nhóm so sánh (lô 3, 09/12/2026) đọc từ bundle của lượt: {muc_icb: 4 hoặc 2, ten: tên ICB của mức đó, và khi mức 2:
    ten_icb4, so_ma_icb4, nguong}. manifest.extras.nhom_so_sanh (bundle_version 9) ghi mức; bundle cũ hơn: nhóm ICB cấp 4 (peers.csv
    vẫn dựng như vậy). `peers`: các mã đang in ở bảng; mức 2 chỉ khi trong đó có mã của nhóm ICB cấp 2 (bảng dựng từ gói trước khi
    bundle được bổ sung vẫn là nhóm ICB cấp 4). Không đọc được manifest.json thì {}."""
    if not bundle_dir:
        return {}
    try:
        with open(os.path.join(bundle_dir, "manifest.json"), encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        return {}
    try:
        with open(os.path.join(bundle_dir, "profile.json"), encoding="utf-8") as f:
            profile = json.load(f)
    except (OSError, ValueError):
        profile = {}
    info = (manifest.get("extras") or {}).get("nhom_so_sanh") or {}
    hai = info.get("muc_icb") == 2 and (peers is None or bool(set(peers) & set(info.get("them") or [])))
    out = {"muc_icb": 2 if hai else 4, "ten": profile.get("industry_level_2" if hai else "industry_level_4")}
    if hai:
        out.update(ten_icb4=profile.get("industry_level_4"), so_ma_icb4=info.get("so_ma_icb4"), nguong=info.get("nguong"))
    return out


def cum_nhom(nhom):
    """Cụm lời thường của mức nhóm: "cùng ICB cấp 2 (Bảo hiểm)"; không có mức thì ""."""
    if not (nhom or {}).get("muc_icb"):
        return ""
    return f"cùng ICB cấp {nhom['muc_icb']}" + (f" ({nhom['ten']})" if nhom.get("ten") else "")


TIEN_TO = ("pc.", "cp.", "val.")  # so sánh nhóm, vị trí bội số so với 5 năm của chính mã; không lấy fa2, fa_value, target_price, S3


def tu_goi(pack, day):
    """{facts, nguon {id nguồn của gói: {hash, ref}}, peer_table, hash, ref, as_of} hoặc {ly_do} từ một gói sa-dinh-gia (dict hoặc đường
    dẫn sa_pack.json): mục pc.*, cp.*, val.* của ti-data khung. Dùng cả khi dựng lại bài Định giá của job có gói cũ."""
    if isinstance(pack, str):
        if not os.path.exists(pack):
            return {"ly_do": "không có gói so sánh nhóm của lần chạy"}
        with open(pack, encoding="utf-8") as f:
            pack = json.load(f)
    _, _, _, td, _ = split_doc((pack or {}).get("skeleton") or "")
    facts = [e for e in (td or {}).get("metrics") or [] if str(e.get("id") or "").startswith(TIEN_TO) and e.get("state") == "ok"
             and isinstance(e.get("value"), (int, float))]
    if not facts:
        return {"ly_do": "gói không có số so sánh nhóm"}
    srcs = {s.get("id"): s for s in pack.get("sources") or []}
    nguon = {f.get("source"): {"hash": (srcs.get(f.get("source")) or {}).get("hash") or "", "ref": (srcs.get(f.get("source")) or {}).get("ref")}
             for f in facts}
    first = next((srcs.get(f.get("source")) for f in facts if f["id"].startswith("pc.")), None) or {}
    return {"facts": facts, "nguon": nguon, "peer_table": (td or {}).get("peer_table"), "hash": first.get("hash") or "",
            "ref": first.get("ref") or "research.peer_compare", "as_of": day}


def tom_tat(so_sanh):
    """Số so sánh nhóm cho agent ở op start (lô 39, `do_them.so_sanh_nhom`): cùng nguồn `pc.*`, `cp.*`, `val.*` mà bài Định giá in, để
    nhận định và lý do chỉ dẫn số có nguồn (op choose đối chiếu). Không có gói thì {ly_do}."""
    if not (so_sanh or {}).get("facts"):
        return {"ly_do": (so_sanh or {}).get("ly_do") or "không có số so sánh nhóm"}
    v = {f["id"]: round(f["value"], 4) for f in so_sanh["facts"]}
    out = {}
    for col, ten in (("pe", "pe"), ("pb", "pb"), ("roe_ttm_pct", "roe_ttm_pct")):
        nhom = {k: v[f"pc.{col}.{k2}"] for k, k2 in (("ma", "subject"), ("trung_vi_nhom", "median"), ("phan_vi", "percentile"))
                if f"pc.{col}.{k2}" in v}
        if nhom:
            out[ten] = nhom
    pt = so_sanh.get("peer_table") or {}
    if "pc.members" in v or pt.get("members") is not None:
        out["so_ma_nhom"] = v.get("pc.members", pt.get("members"))
    if pt.get("median_n") is not None:
        out["so_ma_trung_vi"] = pt["median_n"]
    if (so_sanh.get("nhom") or {}).get("muc_icb") == 2:  # lô 3: nhóm ICB cấp 4 thiếu mã, nhóm so sánh là ICB cấp 2 (mã đủ nhóm: như cũ)
        out["muc_nhom"] = cum_nhom(so_sanh["nhom"])
    for bs in ("pe", "pb"):
        nam = {k: v[f"val.{bs}_{k2}"] for k, k2 in (("hien_tai", "now"), ("trung_vi_5_nam", "median_5y"), ("do_lech_chuan_5_nam", "sd_5y"),
                                                     ("so_sigma", "sigma")) if f"val.{bs}_{k2}" in v}
        if bs == "pe" and "cp.valuation.pe.band.mean" in v:
            nam["trung_binh_dai"] = v["cp.valuation.pe.band.mean"]
        if nam:
            out[f"{bs}_5_nam"] = nam
    out["nguon"] = "research.peer_compare (rổ " + str(pt.get("basket") or "?") + "), analysis.cycle_position; bài Định giá in đúng các số này"
    return out
