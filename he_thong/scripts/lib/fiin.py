"""Read-only SQL on BigQuery data-prod-cura.FIIN over MCP: the FIIN AgentCore runtime (SigV4) when runtime.json
names `fiin_runtime_arn`, else the AIGW `bigquery` mount."""
import json
import os
import random
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from lib import config

PROJECT = "data-prod-cura"
ATTEMPTS = 6
TIMEOUT = 90  # giây chờ mỗi thao tác mạng (mặc định của mọi truy vấn); truy vấn không bắt buộc truyền trần riêng (lô 38: rổ 20 giây)
_key = []
# One MCP session per process: on AgentCore each session is a microVM, so a session per
# query exhausts the account's VMs; the server is stateless, so threads share it.
_session = {"id": None}
_session_lock = threading.Lock()

if config.AIGW_IP:
    # Pins the AIGW host to an address (like --add-host); TLS still checks the host name.
    _resolve, _pinned = socket.getaddrinfo, urllib.parse.urlparse(config.AIGW_URL).hostname
    socket.getaddrinfo = lambda host, *a, **k: _resolve(config.AIGW_IP if host == _pinned else host, *a, **k)


def key():
    """AIGW_DEVTEST_KEY in local tests, else the Secrets Manager secret of runtime.json, read once."""
    if not _key:
        value = os.environ.get("AIGW_DEVTEST_KEY")
        if not value:
            import boto3
            secrets = boto3.Session(region_name=config.REGION).client("secretsmanager")
            value = secrets.get_secret_value(SecretId=config.AIGW_SECRET)["SecretString"]
        _key.append(value)
    return _key[0]


def _signed(url, data, headers):
    """Headers with a SigV4 signature of this sandbox's role for bedrock-agentcore."""
    import boto3
    from botocore.auth import SigV4Auth
    from botocore.awsrequest import AWSRequest
    request = AWSRequest("POST", url, data=data, headers=headers)
    credentials = boto3.Session(region_name=config.REGION).get_credentials().get_frozen_credentials()
    SigV4Auth(credentials, "bedrock-agentcore", config.REGION).add_auth(request)
    return dict(request.headers)


def _post(body, sid=None, timeout=TIMEOUT):
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "MCP-Protocol-Version": "2025-06-18"}
    if sid:
        headers["Mcp-Session-Id"] = sid
    data = json.dumps(body).encode()
    if config.FIIN_RUNTIME_URL:
        url, headers = config.FIIN_RUNTIME_URL, _signed(config.FIIN_RUNTIME_URL, data, headers)
    else:
        url, headers = config.AIGW_URL, dict(headers, Authorization="Bearer " + key())
    request = urllib.request.Request(url, data, headers)
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        raw, sid = reply.read().decode(), reply.headers.get("Mcp-Session-Id") or sid
    messages = [json.loads(l[5:]) for l in raw.splitlines() if l.startswith("data:") and l[5:].strip()]
    if not messages and raw.strip():
        messages = [json.loads(raw)]
    return (messages[-1] if messages else {}), sid


def _open(timeout=TIMEOUT):
    """The process's MCP session id, initialised once; `None` makes the next call open a new one."""
    with _session_lock:
        if not _session["id"]:
            _, sid = _post({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {
                "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "rt", "version": "1"}}}, timeout=timeout)
            _post({"jsonrpc": "2.0", "method": "notifications/initialized"}, sid, timeout=timeout)
            _session["id"] = sid
        return _session["id"]


class QueryError(RuntimeError):
    """Lỗi do công cụ GBQ báo cho câu truy vấn (isError, error): lỗi SQL thì không thử lại."""


class QueryIncomplete(RuntimeError):
    """Kết quả chưa đủ: jobComplete false (quá timeoutMs), còn pageToken, hay totalRows lớn hơn số dòng nhận."""


def _complete(data, rows, all_rows=False):
    """QueryIncomplete khi kết quả của execute_sql_readonly chưa xong (jobComplete false: trước đây trả trang rỗng như không có số), và khi
    `all_rows` mà còn trang sau (pageToken) hay totalRows lớn hơn số dòng nhận. Truy vấn khác giữ hành vi cũ ở trang đầu (bundle chưa kiểm
    từng câu có vượt 3.000 dòng không)."""
    if not isinstance(data, dict):
        return
    if data.get("jobComplete") is False:
        raise QueryIncomplete(f"QUERY_INCOMPLETE: jobComplete false (job {data.get('jobId') or data.get('queryId') or '?'} chưa xong)")
    if not all_rows:
        return
    if data.get("pageToken"):
        raise QueryIncomplete(f"QUERY_INCOMPLETE: còn trang sau (pageToken), nhận {len(rows)} dòng")
    try:
        total = int(data.get("totalRows")) if data.get("totalRows") not in (None, "") else None
    except (TypeError, ValueError):
        total = None
    if total is not None and total > len(rows):
        raise QueryIncomplete(f"QUERY_INCOMPLETE: totalRows {total} > {len(rows)} dòng nhận")


def _retryable(error):
    """Throttling, the account VM quota, a lost session or a transient server fault: wait and try again."""
    text = str(error)
    if isinstance(error, urllib.error.HTTPError):
        return error.code in (404, 408, 409, 429) or error.code >= 500
    return isinstance(error, (urllib.error.URLError, TimeoutError)) or any(
        mark in text for mark in ("429", "Too Many Requests", "maxVms", "-32003", "ThrottlingException", "session"))


def query(sql, attempts=None, timeout=None, timeout_ms=None, job_timeout_ms=None, all_rows=False):
    """The rows of one SQL statement; retries with jittered backoff, then RuntimeError QUERY_FAILED. `attempts`: số lần thử tối đa
    (mặc định ATTEMPTS); `timeout`: giây chờ mỗi thao tác mạng (mặc định TIMEOUT = 90; tính cho từng lần gửi của initialize, notification
    và tools/call, không phải hạn tổng: hạn tổng do người gọi đặt, như lib/nhan_diem.co_tran). `timeout_ms`, `job_timeout_ms`: timeoutMs
    (chờ đồng bộ) và jobTimeoutMs (BigQuery tự dừng job) của execute_sql_readonly. Kết quả chưa đủ (jobComplete false, pageToken, totalRows
    lớn hơn số dòng; hai điều sau chỉ khi `all_rows`) là lỗi QUERY_INCOMPLETE, không trả trang thiếu; lỗi SQL công cụ báo (không phải
    quá tải, phiên) không thử lại.
    Truy vấn không bắt buộc (rổ của nhãn theo điểm, lô 38) thử một lần, trần ngắn để không kéo dài lượt chạy."""
    attempts = int(attempts or ATTEMPTS)
    timeout = float(timeout or TIMEOUT)
    args = {"projectId": PROJECT, "query": sql, **({"timeoutMs": int(timeout_ms)} if timeout_ms else {}),
            **({"jobTimeoutMs": str(int(job_timeout_ms))} if job_timeout_ms else {})}
    for attempt in range(attempts):
        sid = None
        try:
            sid = _open(timeout)
            out, _ = _post({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                "name": "execute_sql_readonly", "arguments": args}}, sid, timeout=timeout)
            result = out.get("result") or {}
            text = (result.get("content") or [{}])[0].get("text", "")
            if result.get("isError") or "error" in out:
                raise QueryError(text or json.dumps(out.get("error")))
            data = result.get("structuredContent") or json.loads(text)
            rows = data.get("rows", []) if isinstance(data, dict) else data
            _complete(data, rows, all_rows)
            return rows
        except (urllib.error.URLError, TimeoutError, RuntimeError) as error:
            if isinstance(error, QueryError) and not _retryable(error):  # lỗi SQL: thử lại cũng vậy
                raise RuntimeError(f"QUERY_FAILED: {error}")
            if attempt + 1 >= (attempts if _retryable(error) else min(3, attempts)):
                raise RuntimeError(f"QUERY_FAILED: {error}")
            lost = (isinstance(error, urllib.error.HTTPError) and error.code == 404) or "session" in str(error).lower()
            with _session_lock:
                if lost and _session["id"] == sid:
                    _session["id"] = None
            time.sleep(min(30.0, 2 ** attempt) * (0.5 + random.random()))
