"""Phiên bản của skill research-tools trong một lượt chạy (việc 9, D-04, 09/12/2026): digest skill và commit gốc, để truy ngược phiên bản.

- digest: sha256 của các dòng "đường dẫn\\0sha256(tệp)\\n" xếp theo đường dẫn tương đối, mọi tệp dưới thư mục skill trừ tệp, thư mục ẩn (tên
  bắt đầu bằng ".") và __pycache__, *.pyc: đúng cách nền tảng tính digest ở skill_get (kiểm 09/12/2026 trên digest 7ca7c141…, 202 tệp).
- commit: lấy HEAD của worktree nếu chạy từ Git, dùng references/phien-ban.json khi chạy từ bản phát hành.
  Ngày đẩy chỉ nằm ở tệp cấu hình, không ghi vào bài
  (luật tầng A A5 chặn ngày sau ngày dữ liệu trong bài).
Tính một lần mỗi tiến trình; lỗi đọc thì trả None ở khoá đó, không chặn lượt chạy."""
import hashlib
import json
import os
import subprocess

from lib import config

GOC = config.SKILL
_DA_TINH = {}


def digest(goc=GOC):
    """(digest, số tệp) của thư mục skill `goc`."""
    dong = []
    for base, dirs, files in os.walk(goc):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__pycache__"]
        for name in files:
            if name.startswith(".") or name.endswith(".pyc"):
                continue
            p = os.path.join(base, name)
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            dong.append((os.path.relpath(p, goc).replace(os.sep, "/"), h.hexdigest()))
    dong.sort()
    return hashlib.sha256("".join(f"{p}\0{s}\n" for p, s in dong).encode()).hexdigest(), len(dong)


def doc():
    """{skill_digest, so_tep, nhanh, commit} của lượt chạy; khoá nào không đọc được thì None."""
    if not _DA_TINH:
        out = {"skill_digest": None, "so_tep": None, "nhanh": None, "commit": None}
        try:
            out["skill_digest"], out["so_tep"] = digest()
        except OSError:
            pass
        try:
            with open(os.path.join(config.REFERENCES, "phien-ban.json"), encoding="utf-8") as f:
                pb = json.load(f)
            out.update({k: pb.get(k) for k in ("nhanh", "commit")})
        except (OSError, ValueError):
            pass
        if os.path.exists(os.path.join(GOC, ".git")):
            try:
                def git(*args):
                    return subprocess.check_output(["git", "-C", GOC, *args], text=True, stderr=subprocess.DEVNULL).strip()

                out["commit"] = git("rev-parse", "HEAD")
                out["nhanh"] = git("rev-parse", "--abbrev-ref", "HEAD")
                out["worktree_co_thay_doi"] = bool(git("status", "--porcelain"))
            except (OSError, subprocess.CalledProcessError):
                pass
        _DA_TINH.update(out)
    return dict(_DA_TINH)


def mot_dong(pb=None):
    """Một dòng ngắn cho chú thích cuối f2.md: "research-tools <digest 12> (<n> tệp), gốc <nhánh>@<commit>"."""
    pb = pb or doc()
    d = (pb.get("skill_digest") or "?")[:12]
    return f"research-tools {d} ({pb.get('so_tep') or '?'} tệp), gốc {pb.get('nhanh') or '?'}@{pb.get('commit') or '?'}"
