"""Dùng kho có khóa SHA-256 của L1, tách phiên bản và cơ sở cổ phiếu."""

import hashlib
import json
import logging
from pathlib import Path
from unittest.mock import patch
from .cau_hinh import VERSION


def lap(stack, root, snap, mode):
    from .luong import qm

    if root is None:
        return
    raw = snap["dau_vao_dinh_gia"]
    # Khóa gốc đã bao gồm SHA của BCTC mẹ và con, mô hình, giả định,
    # chính sách cổ tức. Bổ sung RTD3 ngay cả khi không chia cổ tức.
    key = [VERSION, mode, raw.get("shares"), raw["sha256"].get("dividends.csv")]
    store = (
        Path(root).resolve()
        / snap["ticker"]
        / hashlib.sha256(json.dumps(key).encode()).hexdigest()
    )
    try:
        store.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError as exc:
        logging.warning(
            "Không ghi được bộ nhớ đệm L1, tiếp tục với thư mục tạm (%s)", exc.strerror
        )
        return
    original = qm.folder

    def folder(sid, *parts):
        if sid == snap["snapshot_id"] and parts == ("store",):
            return str(store)
        return original(sid, *parts)

    stack.enter_context(patch.object(qm, "folder", folder))
    tool = qm.tools()["forecast"]
    run = tool.run

    def invoke(inp):
        out = run(inp)
        if out.get("cached"):
            logging.info("%s dùng lại dự phóng L1", snap["ticker"])
        return out

    stack.enter_context(patch.object(tool, "run", invoke))


def co_tuc(policy):
    """Ngày của nguồn số cổ phiếu là chú thích, giữ giá trị thật trong khóa."""

    def read(*args, **kwargs):
        data = policy(*args, **kwargs)
        if data and "shares_source" in data:
            return dict(data, shares_source="FIIN RTD3")
        return data

    return read
