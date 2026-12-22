"""C của G353. Các số tiền trong cùng bảng phải cùng đơn vị."""
from decimal import Decimal


def kiem(bang):
    cot = bang.get('@ky', {})
    thuc = [k for k in cot if k.endswith(' A') and 'Q' in k]
    if not thuc or 'debt_cap' not in bang:
        return None
    goc = max(thuc)
    den = int(goc[:4]) + 1
    ts = Decimal(str(bang['total_assets'][goc] or 0))
    if not ts.is_finite() or ts <= 0:
        return None
    du = []
    for k in cot:
        if not (k.endswith(' F') and goc < k and int(k[:4]) <= den):
            continue
        no, tran = bang['total_debt'].get(k), bang['debt_cap'].get(k)
        if no is not None and tran is not None:
            du.append((max(Decimal(0), Decimal(str(no)) - Decimal(str(tran))), k))
    if not du:
        return None
    no, ky = max(du)
    return dict(goc=goc, ts=float(ts), ky=ky, vuot=float(no), ty_le=float(no/ts), chan=no*2 > ts)


def tu_bang(grid):
    b = {'@ky': grid['columns']}
    for r in grid['rows']:
        if r['line_id'] in ('total_assets', 'total_debt', 'debt_cap'):
            b[r['line_id']] = dict(zip(grid['columns'], r['values'], strict=True))
    return kiem(b)
