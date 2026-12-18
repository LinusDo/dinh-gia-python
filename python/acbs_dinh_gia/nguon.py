"""Hai nguồn đọc cùng giao diện. Tệp lưu chứa đầu vào, không chứa trạng thái chạy."""

from datetime import date, datetime
from decimal import Decimal
import gzip
import hashlib
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo
from .trich import NGUON, dataset

VN = ZoneInfo("Asia/Ho_Chi_Minh")
MUC = {
    "one_offs",
    "scope_change",
    "legal_red_flag",
    "requires_sotp",
    "sotp",
    "stakes",
    "confirmation",
    "dividend_policy",
    "cash_dividend_per_share",
    "shares_outstanding",
    "dividend_schedule",
    "notes",
    "ra_soat",
    "qa",
    "source_check",
    "qualitative",
    "peers_extra",
    "sector_key",
    "catalyst",
    "verified_actions",
}


def hop_le(m):
    if not re.fullmatch("[A-Z0-9]{3,5}", m):
        raise ValueError("Sai mã chứng khoán")
    return m


def xac_nhan(rows, ma, day):
    active = []
    for row in rows:
        if row["ma"] != ma:
            continue
        start = str(row["hieu_luc_tu"])
        end = str(row.get("hieu_luc_den") or "9999-12-31")
        if date.fromisoformat(start) > date.fromisoformat(end):
            raise ValueError("Khoảng hiệu lực không hợp lệ")
        stamp = datetime.fromisoformat(str(row["xac_nhan_luc"]))
        if stamp.tzinfo is None:
            raise ValueError("Thời điểm xác nhận thiếu múi giờ")
        if not start <= day <= end or stamp.astimezone(VN).date().isoformat() > day:
            continue
        if not (row["nguoi_xac_nhan"] or "").strip():
            raise ValueError("Thiếu người xác nhận")
        content = row["noi_dung"]
        if isinstance(content, str):
            content = json.loads(content)
        if not isinstance(content, dict) or content.keys() - MUC:
            raise ValueError("Sai nội dung xác nhận")
        for key in ("legal_red_flag", "requires_sotp"):
            if key in content and type(content[key]) is not bool:
                raise ValueError("Cờ xác nhận phải là boolean")
        if (
            "dividend_policy" in content
            and {"cash_dividend_per_share", "shares_outstanding"} & content.keys()
        ):
            raise ValueError("Không dùng đồng thời chính sách và số cổ tức trực tiếp")
        for key in (
            "qa",
            "ra_soat",
            "scope_change",
            "qualitative",
            "source_check",
            "sotp",
            "dividend_policy",
            "catalyst",
        ):
            if key in content and not isinstance(content[key], dict):
                raise ValueError("Cần đối tượng JSON cho " + key)
        for key in (
            "one_offs",
            "stakes",
            "peers_extra",
            "verified_actions",
            "dividend_schedule",
        ):
            if key in content and not isinstance(content[key], list):
                raise ValueError("Cần danh sách cho " + key)
        active.append((stamp, content, row["nguoi_xac_nhan"]))
    if not active:
        return {}
    active.sort(key=lambda x: x[0])
    if len(active) > 1 and active[-1][0] == active[-2][0]:
        raise ValueError("Trùng thời điểm xác nhận")
    stamp, content, who = active[-1]
    content = dict(content)
    if "confirmation" in content:
        if content["confirmation"] not in ("pre", "post"):
            raise ValueError("Sai cơ sở cổ phiếu")
        content["confirmation"] = dict(
            basis=content["confirmation"],
            by=who,
            at=stamp.astimezone(VN).date().isoformat(),
        )
    return content


def doc_xac_nhan(client, target, names, day):
    from google.cloud import bigquery as bq

    sql = f"""SELECT ma,hieu_luc_tu,hieu_luc_den,xac_nhan_luc,nguoi_xac_nhan,noi_dung
    FROM `{dataset(target)}.xac_nhan_thu_cong` WHERE ma IN UNNEST(@ma)
    AND hieu_luc_tu<=@d AND (hieu_luc_den IS NULL OR hieu_luc_den>=@d)
    AND DATE(xac_nhan_luc,'Asia/Ho_Chi_Minh')<=@d"""
    params = [
        bq.ScalarQueryParameter("d", "DATE", day),
        bq.ArrayQueryParameter("ma", "STRING", names),
    ]
    return [
        dict(r)
        for r in client.query(
            sql, job_config=bq.QueryJobConfig(query_parameters=params)
        ).result()
    ]


def phien_ban_bang(client, source):
    sql = f"SELECT table_name,column_name FROM `{dataset(source)}.INFORMATION_SCHEMA.COLUMNS`"
    cols = {}
    for r in client.query(sql).result():
        if re.fullmatch("[A-Za-z_][A-Za-z_0-9]*", r.column_name):
            cols.setdefault(r.table_name.upper(), {})[
                r.column_name.upper().replace("_", "")
            ] = r.column_name
    if not cols:
        raise ValueError("Không đọc được cấu trúc bảng nguồn")
    return cols


def bigquery(client, source, day, cols, archive=None, mode="bao-cao"):
    dataset(source)
    date.fromisoformat(day)
    if archive:
        dataset(archive)

    def table(match):
        name = match[1]
        full = f"`{source}.{name}`"
        if name.upper() == "PERSON":
            raise RuntimeError("Bỏ thông tin cá nhân")
        if name.upper() == "SEC_PRICE_ADJ" and archive:
            return f"""(SELECT ma SEC_CD,d TRADE_DATE,o OPEN_PRICE,h HIGHEST_PRICE,l LOWEST_PRICE,
              c CLOSE_PRICE,truoc PREV_CLOSE_PRICE FROM `{archive}.anh_gia` WHERE ngay_du_lieu=DATE '{day}')"""
        c = cols.get(name.upper(), {})
        dates = [c[k] for k in ("UPDATEDATE", "CREATEDATE") if k in c]
        tests = []
        if dates:
            expr = dates[0] if len(dates) == 1 else f"COALESCE({','.join(dates)})"
            tests.append(f"DATE({expr})<=DATE '{day}'")
        if "PUBLICDATE" in c:
            tests.append(f"DATE({c['PUBLICDATE']})<=DATE '{day}'")
        if mode == "dashboard" and "ENDDATE" in c and "LENGTHREPORT" in c:
            from .cau_hinh import P

            if "PUBLICDATE" not in c or not dates:
                raise ValueError("Thiếu ngày công bố hoặc sửa báo cáo")
            tests.append(
                f"DATE_ADD(DATE({c['ENDDATE']}),INTERVAL {P['tre_quy']} DAY)<=DATE '{day}'"
            )
            tests.append(f"DATE({c['ENDDATE']})<=DATE({c['PUBLICDATE']})")
        if not tests:
            return full
        return f"(SELECT * FROM {full} WHERE {' AND '.join(tests)})"

    def native(x):
        if isinstance(x, dict):
            return {k: native(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [native(v) for v in x]
        if isinstance(x, (datetime, date)):
            return x.isoformat()
        if isinstance(x, Decimal):
            return str(x)
        return x

    def query(sql, **kw):
        # Mẫu thị trường có dấu chấm phẩy trong đơn vị tính.
        if ";" in sql and "WITH vni AS" in sql:
            from .luong import bundle

            if sql == bundle.recipes("HPG", day, int(day[:4]) - 11)["dl_thi_truong"]:
                sql = sql.replace("; ", ", ")
        if not re.match(r"\s*(SELECT|WITH)\b", sql, re.I) or ";" in sql.rstrip().rstrip(
            ";"
        ):
            raise ValueError("Chỉ nhận một câu đọc dữ liệu")
        sql = re.sub(
            r"`" + re.escape(NGUON) + r"\.([A-Za-z_0-9]+)`", table, sql, flags=re.I
        )
        return [
            {k: native(v) for k, v in row.items()} for row in client.query(sql).result()
        ]

    return query


def tu_tep(folder):
    def query(sql, **kw):
        path = folder / (hashlib.sha256(sql.encode()).hexdigest() + ".json.gz")
        if not path.is_file():
            raise RuntimeError("Thiếu kết quả truy vấn lưu " + path.name)
        return json.loads(gzip.decompress(path.read_bytes()))

    return query


def giai_nen(folder, root, ma, day, sid):
    from .luong import qm

    meta = json.loads(gzip.decompress((folder / "meta.json.gz").read_bytes()))
    if (meta["ticker"], meta["data_as_of"]) != (ma, day):
        raise ValueError("Sai mã hoặc ngày của mẫu")
    paths = {
        k: root / "data" / ma / name / day.replace("-", "")
        for k, name in (("bundle", "bundle"), ("extra", "extra_history"))
    }
    paths["qm"] = Path(qm.folder(sid))
    for key, dest in paths.items():
        for f in (folder / key).rglob("*.gz"):
            rel = f.relative_to(folder / key).with_suffix("")
            if (
                key == "qm"
                and rel.name != "organization.json"
                and rel.parent != Path("data")
            ):
                raise ValueError("Tệp không thuộc đầu vào L1")
            out = dest / rel
            out.parent.mkdir(exist_ok=True, parents=True)
            out.write_bytes(gzip.decompress(f.read_bytes()))
    record = paths["qm"] / "data/fetch.json"
    if record.exists() and json.loads(record.read_bytes())["data_as_of"] != day:
        raise ValueError("Sai ngày BCTC")
    return {
        k: meta.get(k)
        for k in ("sector_key", "cycle_group", "runtime_sector_key", "company_type")
    } | dict(bundle_dir=str(paths["bundle"]), extra_history=str(paths["extra"]))


def chuan_bi(root, ma, day, query, manual, folder=None, mode="bao-cao"):
    from .luong import bundle, ztools
    from bundle_build import ticker_params, sector_key_of

    sid = hop_le(ma) + "-" + day.replace("-", "")
    if folder and (folder / "meta.json.gz").exists():
        if "peers_extra" in manual:
            raise ValueError("Thay nhóm so sánh cần dựng lại dữ liệu từ truy vấn")
        meta = giai_nen(folder, root, ma, day, sid)
    else:
        params = ticker_params(ma)
        sector, cycle, runtime = sector_key_of(ma)
        custom = manual.get("sector_key") or params.get("sector_key")
        peers = manual.get("peers_extra") or (params.get("peers_extra") or "").split(
            ","
        )
        # Giữ chuỗi RTD trước khi bundle cắt còn 500 phiên, không đọc thêm.
        ratios = []
        ratio_sql = bundle.recipes(ma, day, int(day[:4]) - 11)["ratio_ttm_daily"]

        def read(sql, **kw):
            rows = query(sql, **kw)
            if sql == ratio_sql:
                # Giữ kỳ FIIN và RTD7 trong cùng dòng khi đọc riêng hoặc theo lô.
                rows = [dict(r, y=r.get("y", r.get("YEAR_REPORT")),
                             q=r.get("q", r.get("LENGTH_REPORT"))) for r in rows]
            if mode == "dashboard" and sql == ratio_sql:
                ratios.extend(
                    dict(date=r["d"], pe=r.get("RTD21"), pb=r.get("RTD25"))
                    for r in rows
                    if r["d"] <= day
                )
            return rows

        built = bundle.build(
            read,
            ma,
            day,
            str(root),
            peers_extra=tuple(hop_le(m.strip().upper()) for m in peers if m.strip()),
            sector=dict(sector_key=custom or runtime, cycle_group=cycle),
            sector_configs=bundle.load_sector_configs(ztools.package_path()),
        )
        if ratios:
            bundle.write_csv(
                str(Path(built["bundle_dir"]) / "ty_so_bo_sung.csv"),
                ["date", "pe", "pb"],
                ratios,
            )
        meta = dict(
            sector_key=custom or sector,
            cycle_group=cycle,
            runtime_sector_key=custom or runtime,
            **{k: built[k] for k in ("bundle_dir", "extra_history", "company_type")},
        )
    b = Path(meta["bundle_dir"])
    if "sector_key" in manual:
        meta["sector_key"] = meta["runtime_sector_key"] = manual["sector_key"]
    if "sotp" in manual:
        bundle.write_json(str(b / "sotp.json"), manual["sotp"])
    if "stakes" in manual:
        own = json.loads((b / "ownership.json").read_bytes())
        own.setdefault("gbq_subsidiaries", {})["units"] = manual["stakes"]
        bundle.write_json(str(b / "ownership.json"), own)
    return dict(
        **meta, snapshot_id=sid, ticker=ma, data_as_of=day, params={}, trigger="bctc"
    )
