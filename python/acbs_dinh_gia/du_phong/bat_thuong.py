"""Nhận diện khoản bất thường theo quý (vá 04) để loại khỏi chuỗi dùng ước tính giả định.

Nhận lịch sử báo cáo và cấu hình `one_off` của ngành. Trả danh sách `(dòng, mã FIIN, quý, số tiền lệch)`, đơn vị đồng.
Có hai cách: `isolated_spike` (một quý vọt lên rồi quý sau hồi về) và mặc định (lệch xa đường xu hướng).
"""

import numpy as np
import pandas as pd


def isolated(s, i, c):
    """Số kỳ vọng thay cho quý `i` nếu đó là quý vọt lên hoặc tụt xuống đơn lẻ. Không phải thì trả None."""
    so_quy_nen = c["base"]
    truoc = s.iloc[max(0, i - so_quy_nen) : i].dropna()
    if len(truoc) < so_quy_nen or (trung_vi := float(truoc.median())) <= 0:
        return None
    x = float(s.iloc[i])
    k = c["latest_cap"]
    if i + 1 == len(s) or pd.isna(s.iloc[i + 1]):
        # Quý mới nhất chưa có quý sau để xác nhận, chỉ kẹp về khoảng [trung vị / k, trung vị × k].
        return max(trung_vi / k, min(k * trung_vi, x)) if x > k * trung_vi or x < trung_vi / k else None
    # Dung sai khi xét quý sau đã hồi về: một tỷ lệ của trung vị, có trần tuyệt đối.
    dung_sai = min(c["revert_tolerance_cap"], c["revert_tolerance_share"] * trung_vi)
    if x >= c["spike_ratio"] * trung_vi and s.iloc[i + 1] <= c["revert_ratio"] * trung_vi + dung_sai:
        return trung_vi
    if x <= trung_vi / c["spike_ratio"] and s.iloc[i + 1] >= trung_vi / c["revert_ratio"] - dung_sai:
        return trung_vi


def _chuoi_theo_dong(data, c):
    # Mỗi dòng là tổng có dấu của các mã FIIN, ví dụ "+ISA7", "-ISA8".
    out = {}
    for dong, spec in c["lines"].items():
        phan = [data[k[1:]] * (-1 if k[0] == "-" else 1) for k in spec["codes"]]
        out[dong] = pd.concat(phan, axis=1).sum(axis=1, min_count=1)
    return out


def _duong_xu_huong(s, quy_dau, c):
    """Hồi quy tuyến tính trên tối đa `window` quý trước năm xét. Trả (dốc, chặn, độ lệch chuẩn, số liệu) hoặc None."""
    truoc = s[s.index < quy_dau].dropna().iloc[-c["window"] :]
    if len(truoc) < c["min_obs"]:
        return None
    x = s.index.get_indexer(truoc.index).astype(float)
    y = truoc.to_numpy(dtype=float)
    doc, chan = np.polyfit(x, y, 1)
    sigma = float((y - (chan + doc * x)).std(ddof=2))
    return doc, chan, sigma, y


def _ky_vong_theo_xu_huong(s, i, xu_huong, c):
    doc, chan, sigma, y = xu_huong
    lech = float(s.iloc[i]) - float(chan + doc * i)
    # sigma = 0 thì mọi độ lệch khác 0 đều coi là vượt ngưỡng.
    if abs(lech / sigma if sigma > 0 else float("inf") if lech else 0) <= c["threshold"]:
        return None
    return float(y.mean())


def detect(h, c):
    # Một cờ `auto` bật hoặc tắt cả năm hiện tại lẫn các năm lịch sử. Trước đây có hai cờ nhưng chỉ tắt cả hai mới có tác dụng.
    if not c["auto"]:
        return []
    data = h.flows()
    nam_hien_tai = int(h.origin) + 1
    result = []
    # Dùng chuỗi gốc cho mọi năm. Khoản đã loại ở năm trước không đổi mẫu của năm sau.
    chuoi = _chuoi_theo_dong(data, c)
    for nam in [nam_hien_tai, *range(nam_hien_tai - c["history_years"], nam_hien_tai)]:
        quy = [q for q in data.index if int(q[:4]) == nam]
        if not quy:
            continue
        for dong, spec in c["lines"].items():
            s = chuoi[dong]
            dot_bien = spec.get("rule") == "isolated_spike"
            if not dot_bien:
                xu_huong = _duong_xu_huong(s, quy[0], c)
                if xu_huong is None:
                    continue
            for q in quy:
                if pd.isna(s[q]):
                    continue
                i = s.index.get_loc(q)
                ky_vong = isolated(s, i, spec) if dot_bien else _ky_vong_theo_xu_huong(s, i, xu_huong, c)
                if ky_vong is None:
                    continue
                so_tien = float(s[q]) - ky_vong
                # Bỏ qua khoản nhỏ so với doanh thu quý.
                if abs(so_tien) >= c["materiality_to_revenue"] * abs(data.at[q, "ISA3"]):
                    result.append((dong, spec["codes"][0][1:], q, so_tien))
    return result


def adjustments(items, annual):
    """Cộng dồn khoản bất thường theo (mã FIIN, kỳ). Bảng năm gộp theo năm."""
    out = {}
    for _, code, q, x in items:
        key = code, q[:4] if annual else q
        out[key] = out.get(key, 0.0) + x
    return out
