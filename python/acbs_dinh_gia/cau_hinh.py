"""Kiểm toàn bộ cây nguồn trước khi nhập các mô-đun của hệ thống."""

import hashlib
import json
from pathlib import Path
import sys
from ._phien_ban import COMMIT as VERSION, MANIFEST

ROOT = Path(__file__).resolve().parent
CORE = (
    ROOT / "he_thong" if (ROOT / "he_thong").is_dir() else ROOT.parents[1] / "he_thong"
)


def kiem_tra(root=CORE):
    path = root / "PHIEN-BAN.json"
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != MANIFEST:
        raise RuntimeError("Sai SHA-256 của PHIEN-BAN.json")
    version = json.loads(data)
    files = {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
        and p != path
        and not (p.parent.name == "__pycache__" and p.suffix == ".pyc")
    }
    expected = version["sha256"]
    if version["commit"] != VERSION or files != expected:
        diff = [
            p
            for p in sorted(files.keys() | expected.keys())
            if files.get(p) != expected.get(p)
        ]
        raise RuntimeError(f"Sai SHA-256 của hệ thống {diff[:3]}")


sys.dont_write_bytecode = True
kiem_tra()


def doc(name):
    return json.loads((ROOT / (name + ".json")).read_bytes())


def ref(name):
    return json.loads((CORE / "references" / (name + ".json")).read_bytes())


rules = ref("tham-so-v2")
flow = ref("flow")["z2"]
menus = ref("thuc-don-nganh")
MENU = {
    k: v["thu_tu_code"] for k, v in {"chung": menus["chung"], **menus["nganh"]}.items()
}
NHOM = rules["fa_du_phong"]["nhom"]
P = dict(
    nam=rules["c1f2"]["nam"],
    phien_toi_thieu=flow["khong_du_phong"]["phien_toi_thieu"],
    nam_du_phong=flow["quick_model"]["years"],
    trong_so_ta=rules["tp"]["trong_so_ta"],
    **{
        k: rules["fa_du_phong"][k]
        for k in ("tre_quy", "tre_nam", "han_ty_so", "nam_toi_thieu")
    },
)

P.update(rules["ta_hai_chieu"])
P.update({k: rules["c1f2"][k] / 100 for k in ("san", "tran", "thieu")})
P.update({k: rules["thresholds"][k] for k in ("max_pe", "peer_cap_bn", "circular")})
P.update(rf=rules["capm"]["rf"], erp=rules["capm"]["erp_vn"])
P["gia_min"], P["gia_max"] = flow["khong_du_phong"]["khoang_gia_tri"]

P.update(nam_dau=flow["quick_model"]["first_year"])
P.update({k: ref("lo9f-q")["q2"][k] for k in ("he_so_mad", "nguong_z")})
