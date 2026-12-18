"""Số cổ phiếu xung đột khi có đợt phát hành mới (lô 4, 09/12/2026, PROVISIONAL; luật NIEM_YET_HIEU_LUC_TAI_NGAY_DU_LIEU của phiên chính,
ACBS_Investment_Multiagent/_nguon/sua_loi/LUAT_SUA_LOI_NGUON.md mục 10, ghi_de_so_cp.json). Tham số ở mô-đun này (không ở flow.json).

Lỗi gốc (MBB, dữ liệu 08/12/2026, runId 01a2597e-880f-7783-85a3-0662911e7e8f, lô 3): ZT-04 share_basis (zt04_share_basis/tool.py dòng
214–232, decisions.SHARE_COUNT_TOLERANCE = 0) so RTD3 (market_snapshot.json shares_outstanding) với ORGANIZATION.OUT_STANDING_SHARE
(ownership.json gbq.organization) và từ chối SHARE_COUNT_CONFLICT khi lệch dù một cổ phiếu, không ghi share_basis.json vào gói ho-so;
qm.share_basis trả "chưa có share_basis của vai ho-so", node dinh-gia dừng ORDER. ORGANIZATION (cập nhật 09/12/2026 08:50, không có
ngày hiệu lực) đã cộng đợt phát hành riêng lẻ 07/12 chưa niêm yết: 10.268.630.600 so với RTD3 10.068.749.885, lệch 199.880.715.

Luật (`giai`):
1. Số cổ phiếu tại ngày dữ liệu D = RTD3 của phiên cuối ≤ D (market_snapshot.json shares_outstanding, ratio_date ≤ D).
2. ORGANIZATION chỉ dùng để phát hiện đợt mới: số ORGANIZATION − RTD3 phải bằng đúng khối lượng của một đợt (hay tổng tối đa TOI_DA_DOT
   đợt) trong share_issues.csv (issue_volume, không có thì plan_volume). Lệch không giải thích được bằng đợt phát hành: giữ như cũ.
3. Đợt chưa cộng khi: không có ngày niêm yết (LISTING_DATE rỗng; trong bundle là sự kiện niêm yết bổ sung AIS "Lists/Registers
   additional N shares" của su_kien.csv với N bằng khối lượng đợt, ngày ISSUEDATE), hoặc ngày niêm yết, ngày hiệu lực/phát hành hay
   ngày GDKHQ sau D (share_issues.csv; dòng sự kiện phát hành ISS cùng ngày công bố, cùng tỷ lệ của su_kien.csv, nơi ngày sau D vẫn
   giữ). Đợt đã niêm yết và có hiệu lực tới D mà RTD3 chưa có thì không thuộc luật này: giữ như cũ (chờ người).
4. Kiểm chéo RTD3: OWNER_SHIP (ownership.json gbq.owner_ship, phiên cuối ≤ D), BSA80 quý gần nhất ÷ MENH_GIA (fundamentals_quarterly.csv
   charter_capital, tỷ đồng), vốn hoá RTD11 ÷ giá (dòng của chính mã trong peers.csv); khớp khi lệch không quá NGUONG_KIEM. Cần ít
   nhất một nguồn kiểm khớp; không nguồn nào khớp thì giữ như cũ.
5. Gắn cờ CO (SO_CP_GHI_DE_CHO_PHAT_HANH_MOI: số dùng, số gồm đợt chưa niêm yết, đợt, kiểm chéo, lý do) vào share basis; qm.share_basis
   đưa cờ vào kết quả định giá (bài Định giá ghi một dòng lưu ý), không chặn.

Cách áp (`ap_dung`), không sửa vendor ztools: khi ZT-04 trong gói của vai cho share basis (flow.json z2.inputs.share_basis) dừng
SHARE_COUNT_CONFLICT, ZT-04 chạy lại trên một bản nhìn của bundle trong gói (tools/sb_giai/NN): market_snapshot.json, events.csv,
share_issues.csv chép nguyên, ownership.json bỏ số của ORGANIZATION. share_basis.json ở đó là tệp ZT-04 thật (sự kiện chờ, hạn dùng như
mọi mã); cạnh nó là tệp cờ share_count_resolved.json. Bundle gốc không đổi. Gọi ở role_pack ngay sau gói của vai đó; qm.share_basis gọi
lại khi gói dựng trước lô 4 còn thiếu tệp (job MBB-20261208 chạy lại từ node dinh-gia). Mã không xung đột: không làm gì, số không đổi.
"""
import csv
import datetime as dt
import itertools
import json
import os
import re
import shutil

from lib import config, job, packedit, ztools
from lib.roles import FLOW

BAT = True                                            # tắt: như lô 3 (ZT-04 dừng, dinh-gia dừng ORDER)
LUAT = "NIEM_YET_HIEU_LUC_TAI_NGAY_DU_LIEU"
TRANG_THAI = "PROVISIONAL · lô 4 (09/12/2026), luật của phiên chính (LUAT_SUA_LOI_NGUON.md mục 10); chờ chủ dự án chốt"
CO = "SO_CP_GHI_DE_CHO_PHAT_HANH_MOI"
CO_QUYEN = "SO_CP_NGAY_KHONG_HUONG_QUYEN"
MENH_GIA = 10000
TOI_DA_DOT = 3
NGUONG_KIEM = 0.0001                                  # 0,01%: lệch tối đa của nguồn kiểm so với RTD3
NGUON = FLOW["z2"]["inputs"]["share_basis"]          # vai cho share basis và tên tệp trong gói của vai
ORG = "ownership.json gbq.organization.outstanding_shares"
THU_MUC = "sb_giai"
TEP_CO = "share_count_resolved.json"
# Mục từ chối của ZT-71 khi bước ZT-04 dừng SHARE_COUNT_CONFLICT (sa_pack.config@0.1.0.json, refusal SHARE_COUNT_CONFLICT).
TU_CHOI = "cơ sở số cổ phiếu"
CHEP = ("market_snapshot.json", "ownership.json", "events.csv", "share_issues.csv")
TEN_DOT = {"div": "cổ tức bằng cổ phiếu", "stockdiv": "cổ tức bằng cổ phiếu", "bonus": "cổ phiếu thưởng", "split": "chia tách cổ phiếu",
           "rights": "phát hành cho cổ đông hiện hữu", "empl": "phát hành cho người lao động", "esop": "phát hành cho người lao động",
           "pp": "phát hành riêng lẻ"}


def _so(v):
    """Số cổ phiếu nguyên dương từ số JSON hay chữ số; None khi không đọc được."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v) if v > 0 and float(v) == int(v) else None
    try:
        return _so(float(str(v).strip()))
    except ValueError:
        return None


def _so_thuc(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x > 0 else None


def _vn(n):
    return f"{int(round(n)):,}".replace(",", ".")


def _ngay_vn(iso):
    y, m, d = (str(iso or "").split("-") + ["", "", ""])[:3]
    return f"{d}/{m}/{y}" if y and m and d else str(iso or "")


def _csv(path):
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _ky_vn(period):
    return f"Q{period[-1]}/{period[:4]}"


def _het_quy(period):
    m = re.fullmatch(r"(\d{4})Q([1-4])", str(period or ""))
    if not m:
        return None
    y, q = int(m[1]), int(m[2])
    return dt.date(y, 12, 31) if q == 4 else dt.date(y, 3 * q + 1, 1) - dt.timedelta(days=1)


def so_luu_hanh(bundle_dir):
    """[(nguồn, số)]: các số cổ phiếu lưu hành ZT-04 đối chiếu (market_snapshot.json shares_outstanding; ownership.json
    share_basis[0].outstanding_shares, gbq.organization.outstanding_shares)."""
    out = []
    snap = _json(os.path.join(bundle_dir, "market_snapshot.json"))
    if _so(snap.get("shares_outstanding")):
        out.append(("market_snapshot.json shares_outstanding", _so(snap["shares_outstanding"])))
    path = os.path.join(bundle_dir, "ownership.json")
    if os.path.isfile(path):
        own = _json(path)
        rows = own.get("share_basis") if isinstance(own.get("share_basis"), list) else []
        if rows and isinstance(rows[0], dict) and _so(rows[0].get("outstanding_shares")):
            out.append(("ownership.json share_basis[0].outstanding_shares", _so(rows[0]["outstanding_shares"])))
        org = (own.get("gbq") or {}).get("organization") if isinstance(own.get("gbq"), dict) else None
        if isinstance(org, dict) and _so(org.get("outstanding_shares")):
            out.append((ORG, _so(org["outstanding_shares"])))
    return out


def _dot_khop(bundle_dir, lech):
    """Các đợt của share_issues.csv có tổng khối lượng đúng bằng `lech` (một đợt trước, rồi hai, ba đợt; đợt mới nhất trước); []."""
    dots = []
    for i, r in enumerate(_csv(os.path.join(bundle_dir, "share_issues.csv"))):
        kl = _so(r.get("issue_volume")) or _so(r.get("plan_volume"))
        if kl:
            dots.append({"dong": i + 2, "method": (r.get("method") or "").strip(), "public_date": r.get("public_date") or "",
                         "exright_date": r.get("exright_date") or "", "issue_date": r.get("issue_date") or "",
                         "ratio": r.get("exercise_ratio") or "", "issue_status": r.get("issue_status") or "", "khoi_luong": kl})
    dots.sort(key=lambda d: (d["issue_date"] or d["public_date"], d["public_date"]), reverse=True)
    for k in range(1, TOI_DA_DOT + 1):
        for nhom in itertools.combinations(dots, k):
            if sum(d["khoi_luong"] for d in nhom) == lech:
                return list(nhom)
    return []


def _ngay_cua_dot(su_kien, dot):
    """(ngày niêm yết, [ngày GDKHQ, phát hành] đã biết) của một đợt. Niêm yết: AIS của su_kien.csv có đúng khối lượng đợt (ISSUEDATE);
    GDKHQ, phát hành: dòng share_issues.csv, cộng dòng ISS của su_kien.csv cùng ngày công bố và cùng tỷ lệ (ngày sau D vẫn giữ)."""
    niem_yet, khac = [], [x for x in (dot["exright_date"], dot["issue_date"]) if x]
    for r in su_kien:
        loai, title = (r.get("type") or "").strip().upper(), str(r.get("event") or "")
        if loai == "AIS" or ("additional" in title.lower() and loai != "ISS"):
            so = {int(re.sub(r"[.,]", "", t)) for t in re.findall(r"\d{1,3}(?:[.,]\d{3})+|\d+", title)}
            if dot["khoi_luong"] in so and r.get("issue_date"):
                niem_yet.append(r["issue_date"][:10])
        elif loai == "ISS" and r.get("public_date") == dot["public_date"] and _so_thuc(r.get("ratio")) is not None \
                and _so_thuc(dot["ratio"]) is not None and abs(float(r["ratio"]) - float(dot["ratio"])) < 1e-9:
            khac += [r[k][:10] for k in ("exright_date", "issue_date") if r.get(k)]
    return (min(niem_yet) if niem_yet else None), sorted(set(khac))


def kiem_cheo(bundle_dir, as_of, rtd3):
    """{nguồn: {so, khop, ...}} của ba nguồn kiểm RTD3 (OWNER_SHIP, BSA80 ÷ mệnh giá, RTD11 ÷ giá); nguồn không có trong bundle thì vắng."""
    out = {}
    own_path = os.path.join(bundle_dir, "ownership.json")
    if os.path.isfile(own_path):
        rows = [r for r in ((_json(own_path).get("gbq") or {}).get("owner_ship") or [])
                if isinstance(r, dict) and str(r.get("date") or "") <= as_of and _so_thuc(r.get("share_base"))]
        if rows:
            r = max(rows, key=lambda r: r["date"])
            out["so_huu"] = {"so": float(r["share_base"]), "ngay": r["date"], "nguon": "OWNER_SHIP.OUTSTANDING_SHARE"}
    tot = None
    for r in _csv(os.path.join(bundle_dir, "fundamentals_quarterly.csv")):
        end, von = _het_quy(r.get("period")), _so_thuc(r.get("charter_capital"))
        if end and end.isoformat() <= as_of and von and (tot is None or r["period"] > tot["ky"]):
            tot = {"ky": r["period"], "von_dieu_le_ty": von}
    if tot:
        out["bctc"] = {"so": tot["von_dieu_le_ty"] * 1e9 / MENH_GIA, "ky": tot["ky"], "von_dieu_le_ty": tot["von_dieu_le_ty"],
                       "nguon": f"BSA80 ÷ {MENH_GIA}"}
    ticker = _json(os.path.join(bundle_dir, "market_snapshot.json")).get("ticker")
    for r in _csv(os.path.join(bundle_dir, "peers.csv")):
        mcap, gia = _so_thuc(r.get("market_cap_bn")), _so_thuc(r.get("close"))
        if r.get("ticker") == ticker and mcap and gia and str(r.get("ratio_date") or r.get("as_of") or "") <= as_of:
            out["von_hoa"] = {"so": mcap * 1e9 / gia, "ngay": r.get("ratio_date") or r.get("as_of"), "nguon": "RTD11 ÷ giá"}
            break
    for v in out.values():
        v["khop"] = abs(v["so"] - rtd3) <= NGUONG_KIEM * rtd3
        v["so"] = round(v["so"], 2)
    return out


def _ngay_chot_quyen(folder, ngay, rtd3, org, nguon):
    """Ngày GDKHQ, giá đã điều chỉnh theo lượng dự kiến, hồ sơ ghi lượng thực phát hành."""
    dots = [r for r in _csv(os.path.join(folder, "share_issues.csv")) if r.get("exright_date") == ngay]
    if len(dots) != 1:
        return None
    dot = dots[0]
    plan, actual = _so(dot.get("plan_volume")), _so(dot.get("issue_volume"))
    rate = _so_thuc(dot.get("exercise_ratio"))
    if (dot.get("method", "").lower() not in ("div", "bonus") or dot.get("issue_status") != "D"
            or not "0" < dot.get("public_date", "") <= ngay or dot.get("issue_price") not in ("0", "0.0")
            or not plan or not actual or not rate or not 0 < plan - actual == rtd3 - org):
        return None
    before = rtd3 - plan
    history = _csv(os.path.join(folder, "shares_history.csv"))
    prior = max((r for r in history if "0" < r.get("date", "") < ngay), key=lambda r: r["date"], default={})
    if before <= 0 or _so(prior.get("shares")) != before:
        return None
    check = kiem_cheo(folder, ngay, rtd3)
    owner, cap = check.get("so_huu", {}), check.get("von_hoa", {})
    if (owner.get("ngay") != ngay or owner.get("so") != before or cap.get("ngay") != ngay
            or not cap.get("khop") or abs(cap["so"] - rtd3) > 0.5
            or abs(plan / before - rate) > 0.0000005):
        return None
    reason = (f"Ngày giao dịch không hưởng quyền {_ngay_vn(ngay)}, giá và vốn hóa tương ứng với {_vn(rtd3)} cổ phiếu. "
              f"Hồ sơ doanh nghiệp ghi {_vn(org)} cổ phiếu. Chênh lệch bằng lượng dự kiến trừ lượng thực phát hành.")
    return dict(chon=rtd3, bo=org, luat=CO_QUYEN, trang_thai=TRANG_THAI, data_as_of=ngay, ngay_rtd3=ngay,
                dot=[dot], kiem_cheo=check, nguon_chon=[s for s, n in nguon if n == rtd3], nguon_bo=[ORG], ly_do=reason)


def giai(bundle_dir, as_of):
    """(kết quả, None) khi ORGANIZATION lệch RTD3 đúng bằng đợt phát hành chưa niêm yết tại D và RTD3 qua kiểm chéo; (None, lý do) khi
    không xung đột hay luật không áp được. Kết quả: chon (RTD3), bo (số gồm đợt chưa niêm yết), luat, dot, kiem_cheo, ly_do."""
    try:
        nguon = so_luu_hanh(bundle_dir)
        snap = _json(os.path.join(bundle_dir, "market_snapshot.json"))
    except (OSError, ValueError) as error:
        return None, f"không đọc được số cổ phiếu của bundle ({error})"
    if len({n for _, n in nguon}) < 2:
        return None, "không xung đột: các nguồn cùng một số cổ phiếu lưu hành"
    rtd3, ngay_rtd3 = _so(snap.get("shares_outstanding")), str(snap.get("ratio_date") or snap.get("price_date") or "")
    if not rtd3 or not ngay_rtd3 or ngay_rtd3 > as_of:
        return None, f"không có RTD3 của phiên tới ngày dữ liệu {as_of} (ratio_date {ngay_rtd3 or 'trống'})"
    khac = {(s, n) for s, n in nguon if n != rtd3}
    if {s for s, _ in khac} != {ORG}:
        return None, "nguồn lệch RTD3 không chỉ là ORGANIZATION: " + "; ".join(f"{s} {_vn(n)}" for s, n in sorted(khac))
    org = next(n for s, n in khac)
    if org < rtd3 and ngay_rtd3 == as_of and snap.get("price_date") == as_of:
        if result := _ngay_chot_quyen(bundle_dir, as_of, rtd3, org, nguon):
            return result, None
    dots = _dot_khop(bundle_dir, org - rtd3) if org > rtd3 else []
    if not dots:
        return None, (f"ORGANIZATION {_vn(org)} lệch RTD3 {_vn(rtd3)} một lượng ({_vn(org - rtd3)}) không bằng đợt phát hành nào của "
                      "share_issues.csv: không chọn tự động")
    su_kien = _csv(os.path.join(bundle_dir, "su_kien.csv"))
    for d in dots:
        d["ngay_niem_yet"], d["ngay_khac"] = _ngay_cua_dot(su_kien, d)
        d["ten"] = TEN_DOT.get(d["method"].lower(), "phát hành thêm")
        sau, ny, vi_sao = [x for x in d["ngay_khac"] if x > as_of], d["ngay_niem_yet"], []
        if not ny:
            vi_sao.append("chưa có ngày niêm yết tới ngày dữ liệu")
        elif ny > as_of:
            vi_sao.append(f"niêm yết ngày {_ngay_vn(ny)}, sau ngày dữ liệu")
        if sau:
            vi_sao.append(f"ngày GDKHQ hay phát hành {_ngay_vn(min(sau))}, sau ngày dữ liệu")
        d["chua_cong"] = "; ".join(vi_sao)                # rỗng: đã niêm yết, hiệu lực tới D
    da = [d for d in dots if not d["chua_cong"]]
    if da:
        return None, ("đợt " + ", ".join(f"{d['ten']} {_vn(d['khoi_luong'])} cổ phiếu" for d in da) + f" đã niêm yết, hiệu lực tới "
                      f"{as_of} mà RTD3 chưa có: không thuộc luật {LUAT}, giữ như cũ")
    kiem = kiem_cheo(bundle_dir, as_of, rtd3)
    khop = [k for k, v in kiem.items() if v["khop"]]
    if not khop:
        return None, (f"RTD3 {_vn(rtd3)} không khớp nguồn kiểm nào (" + "; ".join(f"{v['nguon']} {_vn(v['so'])}" for v in kiem.values())
                      + "): không chọn tự động")
    ten_kiem = {"so_huu": f"số lưu hành theo sở hữu ngày {_ngay_vn(kiem.get('so_huu', {}).get('ngay'))}",
                "bctc": f"vốn góp BCTC {_ky_vn(kiem['bctc']['ky'])} ÷ mệnh giá" if "bctc" in kiem else "",
                "von_hoa": "vốn hoá ÷ giá"}
    dot_chu = "; ".join(f"{_vn(d['khoi_luong'])} cổ phiếu của đợt {d['ten']}"
                        + (f" ngày {_ngay_vn(d['issue_date'])}" if d["issue_date"] else "") + f" ({d['chua_cong']})" for d in dots)
    ds = [ten_kiem[k] for k in khop]
    ly_do = (f"số cổ phiếu ngày dữ liệu {_ngay_vn(as_of)} là {_vn(rtd3)}, số niêm yết có hiệu lực, khớp "
             + (", ".join(ds[:-1]) + " và " + ds[-1] if len(ds) > 1 else ds[0])
             + f"; chưa cộng {dot_chu}; số gồm đợt chưa niêm yết là {_vn(org)}")
    return {"chon": rtd3, "bo": org, "luat": LUAT, "trang_thai": TRANG_THAI, "data_as_of": as_of, "ngay_rtd3": ngay_rtd3, "dot": dots,
            "kiem_cheo": kiem, "nguon_chon": [s for s, n in nguon if n == rtd3], "nguon_bo": [ORG], "ly_do": ly_do}, None


def co_cua(kq):
    """Cờ của share basis từ kết quả `giai`."""
    if kq["luat"] == CO_QUYEN:
        return dict(code=CO_QUYEN, text=kq["ly_do"], shares=kq["chon"], so_ho_so=kq["bo"],
                    luat=kq["luat"], date=kq["data_as_of"], dot=kq["dot"], kiem_cheo=kq["kiem_cheo"])
    return {"code": CO, "text": kq["ly_do"], "shares": kq["chon"], "so_co_phieu_gom_dot_chua_niem_yet": kq["bo"], "luat": kq["luat"],
            "date": kq["data_as_of"], "dot": [{k: d[k] for k in ("method", "khoi_luong", "issue_date", "ngay_niem_yet", "chua_cong")}
                                              for d in kq["dot"]],
            "kiem_cheo": {k: {"so": v["so"], "khop": v["khop"]} for k, v in kq["kiem_cheo"].items()}}


def zt04_xung_dot(pack_dir):
    """True khi bước ZT-04 (share_basis) trong gói ZT-71 ở `pack_dir` bị từ chối SHARE_COUNT_CONFLICT (bản gốc sa_pack.ztools.json nếu
    có, không thì sa_pack.json)."""
    for name in ("sa_pack.ztools.json", "sa_pack.json"):
        path = os.path.join(pack_dir, name)
        if os.path.isfile(path):
            calls = _json(path).get("tool_calls") or []
            return any(c.get("tool") == "share_basis" and c.get("code") == "SHARE_COUNT_CONFLICT" for c in calls)
    return False


def _ban_nhin(bundle_dir, dest, kq):
    """Bản nhìn của bundle cho ZT-04: tệp ZT-04 đọc chép nguyên, ownership.json bỏ số bị bỏ (bundle gốc không đổi)."""
    os.makedirs(dest)
    for name in CHEP:
        src = os.path.join(bundle_dir, name)
        if os.path.isfile(src):
            shutil.copyfile(src, os.path.join(dest, name))
    path = os.path.join(dest, "ownership.json")
    own = _json(path)
    org = (own.get("gbq") or {}).get("organization")
    if isinstance(org, dict) and _so(org.get("outstanding_shares")) == kq["bo"]:
        org.pop("outstanding_shares")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(own, f, ensure_ascii=False, indent=1)


def _thu_muc_moi(parent):
    """Thư mục đánh số mới dưới `parent` (như job.next_dir): mỗi lần áp giữ tệp riêng, không xoá gì."""
    os.makedirs(parent, exist_ok=True)
    n = 1 + len([d for d in os.listdir(parent) if d[:2].isdigit()])
    folder = os.path.join(parent, f"{n:02d}")
    os.makedirs(folder)
    return folder


def ap_dung(pack_dir, bundle_dir, as_of):
    """(đường dẫn share_basis.json, kết quả `giai`) khi gói ở `pack_dir` thiếu share basis vì ZT-04 dừng SHARE_COUNT_CONFLICT và luật áp
    được: ZT-04 chạy lại trên bản nhìn, cạnh tệp kết quả là tệp cờ. (tệp đã có, None) khi gói đã có share_basis.json; (None, lý do) trong
    mọi trường hợp khác (tắt, không phải SHARE_COUNT_CONFLICT, luật không áp được, ZT-04 vẫn không ghi tệp)."""
    if not BAT:
        return None, "luật số cổ phiếu lô 4 tắt"
    if not pack_dir or not os.path.isdir(pack_dir):
        return None, "không có gói"
    have = job.find_file(pack_dir, NGUON["pack_file"])
    if have:
        return have, None
    if not zt04_xung_dot(pack_dir):
        return None, "ZT-04 không dừng SHARE_COUNT_CONFLICT"
    kq, why = giai(bundle_dir, as_of)
    if kq is None:
        return None, why
    work = _thu_muc_moi(os.path.join(pack_dir, "tools", THU_MUC))
    view = os.path.join(work, "bundle")
    _ban_nhin(bundle_dir, view, kq)
    result, files = ztools.run("share_basis", {"bundle_dir": view, "as_of": as_of}, os.path.join(work, "zt04"))
    file = files.get(NGUON["pack_file"])
    if not file:
        return None, f"ZT-04 trên bản nhìn vẫn không ghi share basis ({ztools.refusal_text(result)})"
    if kq["luat"] == CO_QUYEN:
        used = _so(_json(file).get("shares_used"))
        if used != kq["chon"]:
            return None, "Số cổ phiếu sau quyền chưa được ZT-04 xác nhận"
        kq["shares_used"] = used
    with open(os.path.join(os.path.dirname(file), TEP_CO), "w", encoding="utf-8") as f:
        json.dump({**kq, "flag": co_cua(kq), "bundle_goc": bundle_dir, "zt04_status": result.get("status")}, f, ensure_ascii=False,
                  indent=1)
    return file, kq


def sau_goi(role, snap, pack_dir):
    """role_pack: gói của vai cho share basis vừa dựng; (tệp, kết quả) như ap_dung, (None, None) với vai khác."""
    if role != NGUON["from"]:
        return None, None
    try:
        return ap_dung(pack_dir, snap["bundle_dir"], snap["data_as_of"])
    except (OSError, RuntimeError, ValueError) as error:  # không làm hỏng gói của vai: share basis thiếu như trước lô 4
        return None, f"{type(error).__name__}: {error}"


def _snap_cua_goi(pack_dir):
    """(bundle_dir, data_as_of) của job có gói `pack_dir`: snap/<sid>.json khi gói nằm ở runs/<sid>/… của thư mục job; không thì đầu vào
    ZT-71 của gói (in.json cạnh thư mục stage). (None, None) khi không có."""
    rel = os.path.relpath(pack_dir, config.ROOT).split(os.sep)
    if len(rel) > 2 and rel[0] == "runs":
        snap = job.load("snap", f"{rel[1]}.json")
        if snap and snap.get("bundle_dir") and snap.get("data_as_of"):
            return snap["bundle_dir"], snap["data_as_of"]
    path = os.path.join(os.path.dirname(pack_dir), "in.json")
    if os.path.isfile(path):
        inp = _json(path)
        return (inp.get("snapshot") or {}).get("bundle_dir"), inp.get("data_as_of")
    return None, None


def bo_sung(pack_dir):
    """qm.share_basis: gói của vai cho share basis thiếu tệp (gói dựng trước lô 4): áp luật như role_pack; trả đường dẫn tệp hay None."""
    if not BAT or not pack_dir or not os.path.isdir(pack_dir) or not zt04_xung_dot(pack_dir):
        return None
    bundle_dir, as_of = _snap_cua_goi(pack_dir)
    if not bundle_dir or not as_of or not os.path.isdir(bundle_dir):
        return None
    try:
        return ap_dung(pack_dir, bundle_dir, as_of)[0]
    except (OSError, RuntimeError, ValueError):
        return None


def _dau(pack, *refs):
    """Dấu nguồn ' [Sx]' của nguồn đầu tiên trong gói có ref bắt đầu bằng một trong `refs`; '' khi không có."""
    for ref in refs:
        for src in pack.get("sources") or []:
            if str(src.get("ref") or "").startswith(ref):
                return f" [{src['id']}]"
    return ""


# Dữ kiện ti-data của dòng lưu ý: ZT-61 (A-NUM-NOT-IN-TIDATA) đòi mỗi số của khung bài bằng một giá trị ti-data; cả hai số có trong
# snapshot/ownership.json (share_basis[0], owner_ship là RTD3; gbq.organization là ORGANIZATION).
SO_DUNG, SO_GOM = "hs.so_cp.dung", "hs.so_cp.gom_dot_chua_niem_yet"


def cau_luu_y(pack, kq, co_so=True):
    """Dòng lưu ý lời thường của bài ho-so thay câu THIẾU ĐẦU VÀO về cơ sở số cổ phiếu: số dùng, đợt chưa niêm yết, số gồm đợt đó; số
    mang dấu nguồn của tệp gói có số đó (ownership.json, lịch sự kiện ZT-03). `co_so` False (gói không có nguồn ownership.json): không
    in hai số cổ phiếu lưu hành."""
    if kq["luat"] == CO_QUYEN:
        if not co_so:
            return "Số cổ phiếu dùng để định giá đã điều chỉnh theo quyền nhận cổ phiếu."
        src = _dau(pack, "snapshot/ownership.json")
        return (f"Giá sau điều chỉnh quyền tương ứng với {_vn(kq['chon'])} cổ phiếu{src}. "
                f"Hồ sơ ghi {_vn(kq['bo'])} cổ phiếu{src} theo lượng thực phát hành.")
    dot = "; ".join(f"{_vn(d['khoi_luong'])} cổ phiếu{_dau(pack, 'facts.events_calendar@')} của đợt {d['ten']}"
                    + (f" ngày {_ngay_vn(d['issue_date'])}" if d["issue_date"] else "") + f" ({d['chua_cong']})" for d in kq["dot"])
    if not co_so:
        return f"Lưu ý số cổ phiếu: số cổ phiếu dùng là số niêm yết có hiệu lực tại ngày dữ liệu; chưa cộng {dot}."
    own = _dau(pack, "snapshot/ownership.json")
    return (f"Lưu ý số cổ phiếu: số cổ phiếu ngày dữ liệu {_ngay_vn(kq['data_as_of'])} là {_vn(kq['chon'])}{own}, số niêm yết có hiệu lực "
            f"tại ngày dữ liệu; chưa cộng {dot}; số {_vn(kq['bo'])}{own} của hồ sơ doanh nghiệp đã gồm đợt chưa niêm yết.")


def sua_goi(role, pack, kq):
    """Lọc sau gói (role_pack), chỉ khi luật vừa giải được số (`kq` của ap_dung, cờ CO): gói ho-so bỏ mục từ chối TU_CHOI ở cả bốn nơi
    (refusals của gói, front matter, ti-data, câu THIẾU ĐẦU VÀO của thân bài) và in dòng lưu ý `cau_luu_y` vào chỗ câu đó. Trả (gói,
    thay đổi); vai khác, mã không xung đột hay gói không có mục đó thì giữ nguyên gói."""
    if role != NGUON["from"] or not isinstance(kq, dict) or pack.get("status") == "refused":
        return pack, []
    bo = [r for r in pack.get("refusals") or [] if isinstance(r, dict) and r.get("field") == TU_CHOI]
    if not bo:
        return pack, []
    p = packedit.Pack(pack)
    pack["refusals"] = [r for r in pack["refusals"] if not (isinstance(r, dict) and r.get("field") == TU_CHOI)]
    p.td["refusals"] = [r for r in p.td.get("refusals") or [] if not (isinstance(r, dict) and r.get("field") == TU_CHOI)]
    end, khoa = p.front_end(), f'"field": {json.dumps(TU_CHOI, ensure_ascii=False)}'
    for i in reversed(range(1, end)):
        if p.head[i].startswith("  - {") and khoa in p.head[i]:
            del p.head[i]
    end = p.front_end()
    for i in range(1, end):
        if p.head[i] == "refusals:" and not (i + 1 < end and p.head[i + 1].startswith("  - ")):
            p.head[i] = "refusals: []"
    src = _dau(pack, "snapshot/ownership.json").strip(" []")
    if src:
        have = {m.get("id") for m in p.td.get("metrics") or []}
        if kq.get("shares_used") and "sb.shares_used" not in have:
            p.td.setdefault("metrics", []).append(dict(id="sb.shares_used", period=None, source=src, state="ok",
                                        unit="shares", value=kq["shares_used"]))
        other = "hs.so_cp.ho_so" if kq["luat"] == CO_QUYEN else SO_GOM
        p.td.setdefault("metrics", []).extend(
            {"id": mid, "period": kq["data_as_of"], "source": src, "state": "ok", "unit": "shares", "value": v}
            for mid, v in ((SO_DUNG, kq["chon"]), (other, kq["bo"])) if mid not in have)
    cau = cau_luu_y(pack, kq, co_so=bool(src))
    thay = [i for i in range(end + 1, len(p.head)) if p.head[i].startswith(f"THIẾU ĐẦU VÀO: {TU_CHOI} — ")]
    for i in thay:
        p.head[i] = cau
    if not thay:
        p.insert_after(bo[0].get("section") or "", ["", cau])
    p.changes.append({"rule": "so_co_phieu", "field": TU_CHOI, "co": co_cua(kq)["code"], "shares": kq["chon"]})
    return p.finish(f"so-co-phieu-1|{kq['chon']}|{kq['bo']}"), list(p.changes)


def co(file):
    """[cờ] của share basis `file` khi nó dựng theo luật này (tệp cờ cạnh nó); [] khi không."""
    path = os.path.join(os.path.dirname(file), TEP_CO)
    if not os.path.isfile(path):
        return []
    flag = _json(path).get("flag")
    return [flag] if isinstance(flag, dict) and flag.get("code") else []
