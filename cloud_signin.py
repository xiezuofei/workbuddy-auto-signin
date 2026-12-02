"""在无桌面客户端的环境中复用 WorkBuddy 的签到和成长中心逻辑。

只接受用户提供的明文 access token；不读取或刷新客户端的加密凭据。
敏感信息只从环境变量读取，不写入文件，也不放进命令行。
"""

import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone

import signin


EDITIONS = {
    "cn": (signin.DEFAULT_ENDPOINT, {"www.workbuddy.cn", "copilot.tencent.com"}),
    "ai": (signin.AI_ENDPOINT, {"www.workbuddy.ai"}),
}
RESPONSE_LIMIT = 1024 * 1024
OUTPUT_KEYS = frozenset(("result", "http", "report", "growth_result", "growth_credits",
                         "credits_gained", "remaining_credits", "pending_activities",
                         "needs_attention", "notification_warning", "time_utc",
                         "source", "task_code", "title", "valid_end", "reward_credit"))


class CloudConfigError(Exception):
    """不包含凭据的固定配置错误。"""


def load_cloud_session(environ):
    token = environ.get("WORKBUDDY_ACCESS_TOKEN", "")
    uid = environ.get("WORKBUDDY_UID", "")
    enterprise = environ.get("WORKBUDDY_ENTERPRISE_ID", "")
    # 注册后续日志脱敏，即使其他字段校验失败也不输出这些值。
    for value in (token, uid, enterprise, environ.get("WORKBUDDY_SERVERCHAN_SENDKEY", "")):
        if value:
            signin._sensitive_values.add(value)

    edition = (environ.get("WORKBUDDY_EDITION") or "cn").strip().lower()
    if edition not in EDITIONS:
        raise CloudConfigError("WORKBUDDY_EDITION 必须是 cn 或 ai")
    endpoint, domains = EDITIONS[edition]
    domain = environ.get("WORKBUDDY_DOMAIN", "")
    if domain and domain not in domains:
        raise CloudConfigError("WORKBUDDY_DOMAIN 与所选版本不匹配")
    if not signin._valid_token(token) or not uid:
        raise CloudConfigError("请配置有效的明文 WORKBUDDY_ACCESS_TOKEN 和 WORKBUDDY_UID")

    auth = {"accessToken": token, "endpoint": endpoint}
    account = {"uid": uid}
    if domain:
        auth["domain"] = domain
    if enterprise:
        account["enterpriseId"] = enterprise
    session = {"auth": auth, "account": account}
    try:
        signin._validate_session(session)
    except signin.AuthError:
        raise CloudConfigError("账号字段格式无效，请检查 Secrets") from None
    return session, endpoint


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Authorization 等请求头绝不能随重定向发送到其他服务。
        return None


def make_request(endpoint):
    """构造只允许访问所选官方 HTTPS 主机、禁止重定向的传输。"""
    host = urllib.parse.urlsplit(endpoint).hostname
    opener = urllib.request.build_opener(
        NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))

    def request(url, headers, method="GET", payload=None, timeout=signin.REQUEST_TIMEOUT):
        try:
            parsed = urllib.parse.urlsplit(url)
            if (parsed.scheme != "https" or parsed.hostname != host or
                    parsed.port not in (None, 443) or parsed.username or parsed.password):
                return signin.CODE_NO_NETWORK, {"error": "请求地址被安全策略拒绝"}
            body = None if payload is None else json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers=headers, method=method)
            try:
                with opener.open(req, timeout=timeout) as response:
                    code = response.status
                    raw = response.read(RESPONSE_LIMIT + 1)
            except urllib.error.HTTPError as error:
                code = error.code
                if 300 <= code < 400:
                    return code, {"error": "服务端重定向已阻止"}
                raw = error.read(RESPONSE_LIMIT + 1)
            if len(raw) > RESPONSE_LIMIT:
                return signin.CODE_NO_NETWORK, {"error": "服务端响应超过大小限制"}
            try:
                return code, json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                return code, {"raw": "服务端返回非 JSON 内容"}
        except Exception:
            # urllib 异常可能包含 URL 或服务端内容；不输出原始异常。
            return signin.CODE_NO_NETWORK, {"error": "网络或 TLS 请求失败"}

    return request


@contextmanager
def cloud_transport(endpoint):
    original = signin._request
    signin._request = make_request(endpoint)
    try:
        yield
    finally:
        signin._request = original


def run(mode, environ):
    session, endpoint = load_cloud_session(environ)
    signin._start_budget("auto")
    headers = signin.build_headers(session)
    with cloud_transport(endpoint):
        if mode == "status":
            code, out, _, steps = signin._dispatch("status", headers, endpoint)
            status = steps[-1] if steps else out
            # 状态 API 原始响应可能含账号数据，只输出状态码。
            result = "STATUS_OK" if code == 0 else status.get("result", "STATUS_FAILED")
            return code, {"result": result, "http": status.get("http"),
                          "needs_attention": code != 0,
                          "report": "只读认证检查通过" if code == 0 else "只读认证检查失败，请检查 HTTP 状态和凭据"}
        code, out, _ = signin.run_daily(headers, endpoint)
    # 不输出服务端原始响应，保留可读汇报及业务结果。
    fields = ("result", "http", "report", "growth_result", "growth_credits",
              "credits_gained", "remaining_credits", "pending_activities")
    safe = {key: out[key] for key in fields if key in out}
    safe["needs_attention"] = code != 0 or bool(out.get("needs_attention"))
    if safe["needs_attention"] and code == 0:
        code = 1
    return code, safe


def redact_output(value):
    """在 JSON 序列化前脱敏，避免短凭据破坏 JSON 语法。"""
    if isinstance(value, str):
        return signin._redact(value)
    if isinstance(value, list):
        return [redact_output(item) for item in value]
    if isinstance(value, dict):
        return {(key if key in OUTPUT_KEYS else signin._redact(str(key))): redact_output(item)
                for key, item in value.items()}
    if value is not None and not isinstance(value, bool) and str(value) in signin._sensitive_values:
        return "[REDACTED]"
    return value


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    mode = args[0] if len(args) == 1 else ""
    try:
        if mode not in ("status", "auto"):
            raise CloudConfigError("用法：python cloud_signin.py status|auto")
        code, out = run(mode, os.environ)
    except CloudConfigError as error:
        code, out = 2, {"result": "CONFIG_ERROR", "report": str(error), "needs_attention": True}
    except Exception:
        code, out = 2, {"result": "ERROR", "report": "云端执行异常，请检查配置和网络", "needs_attention": True}

    if code != 0 and os.environ.get("WORKBUDDY_SERVERCHAN_SENDKEY"):
        warning = signin._serverchan_notify("WorkBuddy 云端执行失败，请查看 GitHub Actions 日志。")
        if warning:
            out["notification_warning"] = warning
    out["time_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print(signin._dumps(redact_output(out)))
    return code


if __name__ == "__main__":
    sys.exit(main())
