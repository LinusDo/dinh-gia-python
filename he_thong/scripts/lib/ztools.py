"""[đã ẩn]'s ztools package (zero-LLM tools, release 17/11/2026, commit 80ef5c27), run by its CLI from vendor/."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import zipfile

from lib import config

PYTHON = os.environ.get("RT_ZTOOLS_PYTHON", "python3.12")


# Lớp vá ztools: một tệp nén (không để .py thô dưới vendor/: dry run của skill_update import mọi thư viện dưới vendor/).
OVERLAY = os.path.join(config.VENDOR, "ztools_overlay.tar.xz")
OVERLAY_SHA = os.path.join(config.VENDOR, "ztools_overlay.sha256")
# Dạng văn bản của lớp vá (đẩy được qua skill_update mà không cần base64): vendor/ztools_overlay/MANIFEST.json
# {đường dẫn dưới ztools/: sha256} và mỗi tệp ở vendor/ztools_overlay/tep/<đường dẫn>.txt (bản đầy đủ) hoặc
# tep/<đường dẫn>.patch (unified diff so với tệp của bản phát hành, khi nhỏ hơn); đuôi .txt/.patch để bước chạy thử của
# skill_update không biên dịch hay import. Có tệp .tar.xz thì dùng .tar.xz.
OVERLAY_DIR = os.path.join(config.VENDOR, "ztools_overlay")


def overlay_sha(path=OVERLAY, sha_file=OVERLAY_SHA, folder=OVERLAY_DIR):
    """sha256 của tệp lớp vá (đã kiểm với tệp .sha256 khi có); với dạng văn bản là sha256 của MANIFEST.json (MANIFEST ghi sha
    từng tệp nên đủ khoá); None khi không có lớp vá."""
    if not os.path.exists(path):
        manifest = os.path.join(folder, "MANIFEST.json")
        if os.path.exists(manifest):
            with open(manifest, "rb") as f:
                return hashlib.sha256(f.read()).hexdigest()
        return None
    with open(path, "rb") as f:
        got = hashlib.sha256(f.read()).hexdigest()
    if os.path.exists(sha_file):
        with open(sha_file) as f:
            want = f.read().split()[0]
        if got != want:
            raise RuntimeError(f"vendor/ztools_overlay.tar.xz: sha256 {got} khác {want}")
    return got


def overlay_files(tar=None, manifest_bytes=None):
    """{đường dẫn: sha256} của MANIFEST.json trong tệp lớp vá (hoặc của nội dung MANIFEST truyền vào); đường dẫn phải nằm
    dưới ztools/, không tuyệt đối, không `..`. Khoá bắt đầu bằng `_` là ghi chú."""
    if manifest_bytes is None:
        manifest_bytes = tar.extractfile(tar.getmember("MANIFEST.json")).read()
    files = {k: v for k, v in json.loads(manifest_bytes).items() if not k.startswith("_")}
    for rel in files:
        parts = rel.replace("\\", "/").split("/")
        if os.path.isabs(rel) or ".." in parts or parts[0] != "ztools":
            raise RuntimeError(f"MANIFEST.json của lớp vá ztools: đường dẫn {rel!r} phải nằm dưới ztools/, không '..'")
    return files


# Bản vá chênh lệch (30/11/2026): tep/<đường dẫn>.patch là unified diff so với tệp cùng đường dẫn của bản phát hành (`base`), hoặc
# so với tệp khác của bản phát hành ghi ở khoá ghi chú `_patch_from` {đường dẫn: đường dẫn tệp gốc} (tệp đổi tên, ví dụ cấu hình
# @0.1.0 -> @0.2.0); MANIFEST.json ghi sha256 của KẾT QUẢ như với tệp .txt, và khoá ghi chú `_patch_base` {đường dẫn: sha256 của tệp
# bản phát hành mà bản vá dựng trên}. Bộ áp tự viết (không thư viện ngoài, không dò lệch): mọi dòng ngữ cảnh và dòng xoá phải trùng
# từng byte với bản phát hành, số dòng của mỗi hunk phải đúng đầu hunk, kết quả phải đúng sha của MANIFEST; sai một điều là từ chối.
NO_EOL = "\\ No newline at end of file"
_HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def split_lines(text):
    """Các dòng của `text`, mỗi dòng giữ '\\n' cuối (dòng cuối không có '\\n' nếu tệp không kết thúc bằng xuống dòng). Chỉ tách ở
    '\\n' (không tách ở '\\r' hay ký tự xuống dòng Unicode như str.splitlines), để bản vá giữ đúng từng byte."""
    if not text:
        return []
    parts = text.split("\n")
    lines = [p + "\n" for p in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


def apply_patch(old, patch, name="?"):
    """Áp unified diff `patch` (str) lên nội dung `old` (str) của bản phát hành, trả nội dung mới (str). Nhận đầu tệp `--- `/`+++ `,
    các hunk `@@ -a,b +c,d @@` theo thứ tự không chồng nhau, dòng ' ' (ngữ cảnh), '-' (xoá), '+' (thêm) và dấu
    `\\ No newline at end of file` sau dòng không có xuống dòng. Tệp mới là hunk `@@ -0,0 +1,n @@` trên `old` rỗng."""
    old_lines = split_lines(old)
    rows = patch.split("\n")
    if rows and rows[-1] == "":
        rows.pop()
    i = 0
    while i < len(rows) and not rows[i].startswith("@@"):
        if not rows[i].startswith(("--- ", "+++ ")):
            raise RuntimeError(f"bản vá {name}: dòng {i + 1} trước hunk đầu không phải đầu tệp '--- '/'+++ ': {rows[i][:60]!r}")
        i += 1
    out, pos, hunks = [], 0, 0
    while i < len(rows):
        m = _HUNK.match(rows[i])
        if not m:
            raise RuntimeError(f"bản vá {name}: dòng {i + 1} không phải đầu hunk: {rows[i][:60]!r}")
        o_start, o_len = int(m[1]), 1 if m[2] is None else int(m[2])
        n_len = 1 if m[4] is None else int(m[4])
        head, i, body = i + 1, i + 1, []
        while i < len(rows) and not rows[i].startswith("@@"):
            row = rows[i]
            if row.startswith("\\"):
                if not body or not body[-1][1].endswith("\n"):
                    raise RuntimeError(f"bản vá {name}: dòng {i + 1}: dấu 'No newline' không đứng sau một dòng")
                body[-1][1] = body[-1][1][:-1]
            elif row[:1] in (" ", "-", "+"):
                body.append([row[0], row[1:] + "\n"])
            else:
                raise RuntimeError(f"bản vá {name}: dòng {i + 1} không phải ' ', '-', '+' hay '\\\\': {row[:60]!r}")
            i += 1
        olds = [t for tag, t in body if tag != "+"]
        news = [t for tag, t in body if tag != "-"]
        if len(olds) != o_len or len(news) != n_len:
            raise RuntimeError(f"bản vá {name}: hunk ở dòng {head} có {len(olds)} dòng cũ, {len(news)} dòng mới, đầu hunk ghi "
                               f"{o_len}, {n_len}")
        start = o_start - 1 if o_len else o_start   # hunk không có dòng cũ: chèn SAU dòng o_start (quy ước unified diff)
        if start < pos or start + o_len > len(old_lines):
            raise RuntimeError(f"bản vá {name}: hunk ở dòng {head} nằm ngoài tệp gốc hoặc chồng hunk trước")
        if old_lines[start:start + o_len] != olds:
            raise RuntimeError(f"bản vá {name}: hunk ở dòng {head} không khớp tệp gốc từ dòng {start + 1} (bản phát hành khác bản dựng "
                               f"bản vá)")
        out.extend(old_lines[pos:start])
        out.extend(news)
        pos, hunks = start + o_len, hunks + 1
    if not hunks:
        raise RuntimeError(f"bản vá {name}: không có hunk nào")
    out.extend(old_lines[pos:])
    return "".join(out)


def _text_overlay(folder, base=None):
    """[(đường dẫn, bytes)] của lớp vá dạng văn bản, kiểm sha256 từng tệp (kết quả) với MANIFEST. Mỗi đường dẫn có đúng một trong
    tep/<đường dẫn>.txt (bản đầy đủ) hoặc tep/<đường dẫn>.patch (unified diff so với `base`/<đường dẫn>, hoặc `base`/<tệp gốc> của
    `_patch_from`); tệp thừa, thiếu hay có cả hai thì từ chối."""
    with open(os.path.join(folder, "MANIFEST.json"), "rb") as f:
        raw = f.read()
    files = overlay_files(manifest_bytes=raw)
    notes = json.loads(raw)
    patch_base = notes.get("_patch_base") or {}
    patch_from = notes.get("_patch_from") or {}
    overlay_files(manifest_bytes=json.dumps({v: "" for v in patch_from.values()}).encode())   # tệp gốc cũng phải dưới ztools/
    root = os.path.join(folder, "tep")
    have = set()
    for dirpath, _, names in os.walk(root):
        for name in names:
            have.add(os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, "/"))
    extra = sorted(have - {rel + ext for rel in files for ext in (".txt", ".patch")})
    if extra:
        raise RuntimeError(f"lớp vá ztools có tệp không ghi trong MANIFEST.json: {extra[:3]}")
    out = []
    for rel, want in sorted(files.items()):
        txt, pat = rel + ".txt" in have, rel + ".patch" in have
        if txt == pat:
            raise RuntimeError(f"lớp vá ztools: {rel} phải có đúng một trong tep/{rel}.txt, tep/{rel}.patch "
                               f"({'có cả hai' if txt else 'không có tệp nào'})")
        if txt:
            with open(os.path.join(root, rel + ".txt"), "rb") as f:
                data = f.read()
        else:
            if base is None:
                raise RuntimeError(f"lớp vá ztools: {rel} là bản vá chênh lệch, cần thư mục bản phát hành")
            src = os.path.join(base, patch_from.get(rel, rel))
            old = b""
            if os.path.exists(src):
                with open(src, "rb") as f:
                    old = f.read()
            if rel in patch_base and hashlib.sha256(old).hexdigest() != patch_base[rel]:
                raise RuntimeError(f"lớp vá ztools: bản vá {rel} dựng trên tệp có sha256 {patch_base[rel]}, bản phát hành có "
                                   f"{hashlib.sha256(old).hexdigest()}")
            with open(os.path.join(root, rel + ".patch"), "rb") as f:
                patch = f.read().decode("utf-8")
            data = apply_patch(old.decode("utf-8"), patch, rel).encode("utf-8")
        got = hashlib.sha256(data).hexdigest()
        if got != want:
            raise RuntimeError(f"lớp vá ztools: sha256 của {rel} là {got}, MANIFEST ghi {want}")
        out.append((rel, data))
    return out


def _write_over(temp, rel, data):
    dest = os.path.join(temp, rel)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if os.path.islink(dest):
        os.remove(dest)
    with open(dest, "wb") as f:
        f.write(data)


def apply_overlay(base, target, path=OVERLAY, folder=OVERLAY_DIR):
    """Chép bản phát hành đã giải nén `base` sang `target`, rồi chép đè từng tệp của lớp vá theo MANIFEST (kiểm sha256 từng tệp;
    tệp trong gói mà MANIFEST không ghi thì từ chối). Không có tệp .tar.xz thì dùng dạng văn bản ở `folder`: tệp `.txt` là bản
    đầy đủ, tệp `.patch` là unified diff so với tệp của `base` (kết quả kiểm sha như bản đầy đủ)."""
    import tarfile
    temp = f"{target}.{os.getpid()}.tmp"
    shutil.rmtree(temp, ignore_errors=True)
    shutil.copytree(base, temp, symlinks=True)
    try:
        if not os.path.exists(path):
            for rel, data in _text_overlay(folder, base):
                _write_over(temp, rel, data)
            if not os.path.exists(target):
                os.replace(temp, target)
            else:
                shutil.rmtree(temp, ignore_errors=True)
            return target
        with tarfile.open(path, "r:xz") as tar:
            files = overlay_files(tar)
            extra = [m.name for m in tar.getmembers() if m.isfile() and m.name != "MANIFEST.json" and m.name not in files]
            if extra:
                raise RuntimeError(f"lớp vá ztools có tệp không ghi trong MANIFEST.json: {extra[:3]}")
            for rel, want in sorted(files.items()):
                member = tar.getmember(rel)
                if not member.isfile():
                    raise RuntimeError(f"lớp vá ztools: {rel} không phải tệp thường")
                data = tar.extractfile(member).read()
                got = hashlib.sha256(data).hexdigest()
                if got != want:
                    raise RuntimeError(f"lớp vá ztools: sha256 của {rel} là {got}, MANIFEST ghi {want}")
                dest = os.path.join(temp, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                if os.path.islink(dest):
                    os.remove(dest)
                with open(dest, "wb") as f:
                    f.write(data)
    except Exception:
        shutil.rmtree(temp, ignore_errors=True)
        raise
    if not os.path.exists(target):
        os.replace(temp, target)
    else:
        shutil.rmtree(temp, ignore_errors=True)
    return target


def _release(want, target):
    """vendor/ztools.zip.NN joined, sha256 checked, unpacked once at target."""
    if os.path.exists(os.path.join(target, "ztools", "__init__.py")):
        return target
    parts = sorted(n for n in os.listdir(config.VENDOR) if re.fullmatch(r"ztools\.zip\.\d{2}", n))
    if not parts:
        raise RuntimeError(f"không có vendor/ztools.zip.NN trong {config.VENDOR}")
    archive, digest = f"{target}.{os.getpid()}.zip", hashlib.sha256()
    os.makedirs(os.path.dirname(archive), exist_ok=True)
    with open(archive, "wb") as out:
        for name in parts:
            with open(os.path.join(config.VENDOR, name), "rb") as f:
                chunk = f.read()
            digest.update(chunk)
            out.write(chunk)
    if digest.hexdigest() != want:
        os.remove(archive)
        raise RuntimeError(f"vendor/ztools.zip: sha256 {digest.hexdigest()} khác {want}")
    temp = f"{target}.{os.getpid()}.tmp"
    with zipfile.ZipFile(archive) as z:
        z.extractall(temp)
    os.remove(archive)
    if not os.path.exists(target):
        os.replace(temp, target)
    else:
        shutil.rmtree(temp, ignore_errors=True)
    return target


def package_path():
    """RT_ZTOOLS_PATH, else vendor/ztools.zip.NN joined, sha256 checked, unpacked once under /tmp/ztools; với lớp vá
    vendor/ztools_overlay.tar.xz (MANIFEST.json {đường dẫn: sha256} bên trong, sha của tệp ở vendor/ztools_overlay.sha256) thì thư
    mục chạy là bản phát hành chép đè các tệp vá, khoá theo sha của bản phát hành cộng sha của lớp vá. Không có lớp vá: như cũ."""
    if os.environ.get("RT_ZTOOLS_PATH"):
        return os.environ["RT_ZTOOLS_PATH"]
    with open(os.path.join(config.VENDOR, "ztools.zip.sha256")) as f:
        want = f.read().split()[0]
    root = os.environ.get("RT_ZTOOLS_CACHE", "/tmp/ztools")
    base = _release(want, os.path.join(root, want[:16]))
    osha = overlay_sha()
    if not osha:
        return base
    target = os.path.join(root, f"{want[:16]}-{osha[:16]}")
    if os.path.exists(os.path.join(target, "ztools", "__init__.py")):
        return target
    return apply_overlay(base, target)


def run(name, inp, work):
    """Runs one ztools CLI call in its own fresh workdir (H-36); returns the ToolResult and {file name: path}."""
    os.makedirs(work, exist_ok=True)
    inp_file, out_file = os.path.join(work, "in.json"), os.path.join(work, "out.json")
    with open(inp_file, "w") as f:
        json.dump(inp, f, ensure_ascii=False)
    stage = os.path.join(work, "stage")
    os.makedirs(stage, exist_ok=True)
    env = dict(os.environ, PYTHONPATH=package_path(), ZTOOLS_LOG="0", PYTHONDONTWRITEBYTECODE="1")
    done = subprocess.run([PYTHON, "-m", "ztools", name, "--in", inp_file, "--out", out_file, "--workdir", stage],
                          cwd=work, env=env, capture_output=True, text=True, timeout=300)
    if not os.path.exists(out_file):
        raise RuntimeError(f"ztools {name} exit {done.returncode}: {done.stderr[-400:]}")
    with open(out_file) as f:
        result = json.load(f)
    files = {}
    for output in result.get("outputs") or []:
        file = output.get("uri", "").removeprefix("file://")
        if file:
            files[os.path.basename(file)] = file
    return result, files


def refusal_text(result):
    refusal = result.get("refusal") or result.get("error") or {}
    missing = "; ".join(f"{m.get('field')}: {m.get('why')}" for m in refusal.get("missing") or [])
    return f"{refusal.get('code')}: {missing or refusal.get('message') or refusal.get('detail') or ''}"
