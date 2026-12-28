"""Oura v2. Owner-authorized, read-only health access over a fixed origin.

https://cloud.ouraring.com/docs/authentication
https://cloud.ouraring.com/v2/docs
"""
import base64
from datetime import datetime
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import re
import secrets
import socket
import ssl
import time
from urllib.parse import parse_qs, urlencode, urlsplit
from sleep_summary import oura_nights
from oura_health import ROUTES, scope_set, profiles, HEALTH_BASE, date_bounds

HOST = "api.ouraring.com"
# Oura permits plain HTTP only for the literal localhost name. Bind only to loopback.
ADDRESS = ("127.0.0.1", 8879)
CALLBACK = "http://localhost:8879/oura/callback"
GRANT = "https://cloud.ouraring.com/oauth/authorize"
SLEEP = "/v2/usercollection/sleep"
TOKEN = "/oauth/token"


class LinkError(Exception):
    """Only static, non-secret UI messages."""


def check(condition, message):
    if not condition:
        raise LinkError(message)


def valid(s, limit=16384):
    return type(s) is str and 0 < len(s) <= limit and s.isascii() and s.isprintable() and not any(c.isspace() for c in s)


def authorization(client, state, verifier, mode="sleep"):
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
    return GRANT + "?" + urlencode(dict(response_type="code", client_id=client, redirect_uri=CALLBACK,
        scope=" ".join(profiles[mode]), state=state, code_challenge=challenge, code_challenge_method="S256"))


def callback(path, host, state, mode="sleep", received=None):
    if not host or host != urlsplit(CALLBACK).netloc or len(path)>8192 or not path.startswith("/oura/callback?"):
        return None
    parsed = urlsplit(path)
    if parsed.path!="/oura/callback" or parsed.netloc or parsed.fragment:
        return None
    try:
        params = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=12)
    except ValueError:
        return None
    if any(len(v)!=1 for v in params.values()):
        return None
    returned = params.get("state",[""])[0]
    if not valid(returned) or not secrets.compare_digest(returned,state):
        return None
    if "error" in params:
        return ""
    if "scope" in params:
        try:
            scopes=grants(params["scope"][0],profiles[mode])
        except LinkError:
            return ""
        if received is not None:
            received.extend(scopes)
    code = params.get("code",[""])[0]
    return code if valid(code) else ""


class LocalAuth(HTTPServer):
    allow_reuse_address=False

    def server_bind(self):
        if hasattr(socket,"SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()

    def handle_error(self,*_):
        pass


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(2)
        super().setup()

    def log_message(self,*_):
        pass

    def do_GET(self):
        hosts=self.headers.get_all("Host",[])
        value=callback(self.path,hosts[0],self.server.expected,self.server.mode,self.server.received) if len(hosts)==1 else None
        self.server.code=value
        self.send_response(200 if value else 400)
        self.send_header("Content-Type","text/html; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'none'; frame-ancestors 'none'")
        self.end_headers()
        note="授权已返回，请切回 Halo 查看同步结果。" if value else "本次未授权，请返回 Halo。"
        self.wfile.write(("<!doctype html><meta charset=utf-8><title>Halo</title><h2>Halo</h2><p>"+note+"</p>").encode())


def browser_code(client, verifier, mode="sleep"):
    try:
        local=LocalAuth(ADDRESS,Handler)
    except OSError:
        raise LinkError("本机授权端口 8879 不可用。请关闭其他授权窗口后重试。") from None
    with local:
        local.expected=secrets.token_urlsafe(32)
        local.mode=mode
        local.received=[]
        local.code=None
        local.timeout=.5
        os.startfile(authorization(client,local.expected,verifier,mode))
        until=time.monotonic()+300
        while local.code is None and time.monotonic()<until:
            local.handle_request()
        check(local.code is not None,"授权已超时，请重新连接。")
        check(local.code,"Oura 授权被取消或权限与选择不符。请核对应用范围后重试。")
        return local.code,local.received


def request(path, *, fields=None, access=None):
    # Fixed HTTPS origin. Never follow a redirect or relay authentication to another service.
    route=path.partition("?")[0]
    read=route in {HEALTH_BASE+k for k in ROUTES}
    check((path==TOKEN and fields and not access) or (read and not fields and valid(access)),
          "Oura 请求未通过本机检查。请重新连接。")
    c=http.client.HTTPSConnection(HOST,context=ssl.create_default_context(),timeout=15 if fields else 8)
    headers={"Accept":"application/json","User-Agent":"Halo-Windows/1.0"}
    try:
        if fields:
            headers["Content-Type"]="application/x-www-form-urlencoded"
            c.request("POST",path,urlencode(fields),headers)
        else:
            headers["Authorization"]="Bearer "+access
            c.request("GET",path,headers=headers)
        r=c.getresponse()
        if r.status in (400,401,403):
            if fields:
                if fields.get("grant_type")=="refresh_token":
                    raise AccessDenied("Oura 授权已失效，请重新授权。")
                raise LinkError("Oura 拒绝了授权码，请核对应用密钥和回调地址后重试。")
            if r.status==400:
                raise LinkError("Oura 无法识别这项数据请求。")
            raise AccessDenied("请核对 Oura 权限和会员状态。")
        if r.status==429:
            raise RateLimited("Oura 请求过于频繁，请稍后同步。")
        check(r.status==200,"Oura 服务暂时不可用。")
        buf=r.read(4194305)
        check(len(buf)<=4194304,"Oura 数据量超出本机限制。")
        data=json.loads(buf)
        check(isinstance(data,dict),"Oura 授权响应格式异常。" if fields else "Oura 数据响应格式异常。")
        return data
    except (OSError,http.client.HTTPException,ValueError):
        raise LinkError("无法完成 Oura 请求，请检查网络后重试。") from None
    finally:
        c.close()


class AccessDenied(LinkError):
    pass


class RateLimited(LinkError):
    pass


def grants(raw, allowed):
    granted=scope_set(raw)
    check(raw,"Oura 返回了空权限。请重新授权并选择需要的数据。")
    check(granted,"Oura 返回的权限格式无法识别。未保存本次授权。")
    check(granted.issubset(allowed),"Oura 返回了所选范围以外的权限，请核对授权页。")
    return sorted(granted)


def issue(client,secret,*,mode="sleep",allowed=None,**params):
    data=request(TOKEN,fields=dict(client_id=client,client_secret=secret,**params))
    check(str(data.get("token_type","")).strip().lower()=="bearer","Oura 返回的令牌类型异常。")
    check(valid(data.get("access_token")),"Oura 未返回有效的访问令牌。请重新授权。")
    check(valid(data.get("refresh_token")),"Oura 未返回有效的刷新令牌。请重新授权。")
    # A server-side response may omit scope. Never enlarge a grant on refresh.
    bound=set(profiles[mode]).intersection(profiles[mode] if allowed is None else allowed)
    scopes=grants(data.get("scope",sorted(bound)),bound)
    raw=data.get("expires_in")
    if type(raw) is str and re.fullmatch(r"[0-9]{1,12}",raw):
        raw=int(raw)
    check(type(raw) in (float,int) and 0<raw<=10**12,"Oura 返回的授权有效期异常。请重新授权。")
    # Do not reject longer-lived credentials. Refresh locally at least every 30 days.
    seconds=min(int(raw),30*86400)
    check(seconds>90,"Oura 的授权即将过期，请重新授权。")
    return dict(client=client,secret=secret,access=data["access_token"],refresh=data["refresh_token"],
                expires=int(time.time())+seconds,scopes=scopes,mode=mode)


def connect(client,secret,mode="sleep"):
    check(mode in profiles,"请选择 Oura 连接范围。")
    check(valid(client,256) and valid(secret,512),"请填写 Oura 的 Client ID 和 Client Secret。")
    verifier=secrets.token_urlsafe(64)
    code,received=browser_code(client,verifier,mode)
    return issue(client,secret,mode=mode,allowed=received or profiles[mode],
                 grant_type="authorization_code",code=code,redirect_uri=CALLBACK,code_verifier=verifier)


def fresh(account,save,*,margin=90):
    if account["expires"]<=time.time()+margin:
        mode=account.get("mode","sleep")
        account=issue(account["client"],account["secret"],mode=mode,allowed=account.get("scopes",["daily"]),
                      grant_type="refresh_token",refresh_token=account["refresh"])
        save(account)
    return account


def current(db, permitted=lambda grant:True):
    """Single-use refresh tokens must rotate once across host and window processes."""
    def account(records):
        grant=records.get("oura")
        check(grant and permitted(grant),"连接或隐私状态已变化。")
        return grant
    grant=account(db.load())
    if grant.get("expires",float("inf"))>time.time()+120:
        return grant
    # The write reservation covers token rotation only, never a sleep or health query.
    with db.edit() as records:
        grant=account(records)
        def replace(updated):
            if "wake" in grant:
                updated["wake"]=grant["wake"]
            records["oura"]=updated
        return fresh(grant,replace,margin=120)


def nights(account,save,now=None):
    if save is not None:
        account=fresh(account,save)
    now=now or datetime.now().astimezone()
    args=date_bounds("sleep",now)
    docs=[]
    for _ in range(4):
        data=request(SLEEP+"?"+urlencode(args),access=account["access"])
        check(type(data.get("data")) is list and len(data["data"])<=512,"Oura 睡眠列表格式异常。")
        docs.extend(data["data"])
        token=data.get("next_token")
        if not token:
            return oura_nights(docs,now)
        check(valid(token) and args.get("next_token")!=token,"Oura 睡眠分页无效。")
        args["next_token"]=token
    raise LinkError("Oura 分页异常，请稍后再试。")


def health(account, save, now=None):
    """A granted scope cannot introduce an arbitrary endpoint or expand an older sleep-only link."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from oura_health import queries, reduce_health

    if save is not None:
        account = fresh(account, save)
    mode = account.get("mode", "sleep")
    check(mode in ("health", "full"), "请先授权健康数据。")
    scopes = grants(account.get("scopes", []), profiles[mode])
    now = now or datetime.now().astimezone()
    pages, problems = {}, {}
    stop = Event()
    deadline = time.monotonic()+42

    def read(item):
        name, args = item
        rows = []
        seen = set()
        try:
            for _ in range(12 if name=="heartrate" else 4):
                if stop.is_set():
                    return name, [], "请求过于频繁"
                if time.monotonic() > deadline:
                    return name, [], "同步超时"
                path = HEALTH_BASE+name+("?"+urlencode(args) if args else "")
                page = request(path, access=account["access"])
                if name=="personal_info":
                    return name, [page], ""
                block = page.get("data")
                if not isinstance(block, list) or len(block)>8192 or len(rows)+len(block)>16384:
                    return name, [], "数据格式异常"
                rows.extend(block)
                token = page.get("next_token")
                if not token:
                    return name, rows, ""
                if not valid(token,4096) or token in seen:
                    return name, [], "分页异常"
                seen.add(token)
                args["next_token"] = token
            return name, [], "分页超限"
        except AccessDenied:
            return name, [], "请核对权限或会员"
        except RateLimited:
            stop.set()
            return name, [], "请求过于频繁"
        except LinkError as exc:
            return name, [], str(exc)

    # Bounded parallel reads. No auto-retries, no requests after leaving the owner page.
    with ThreadPoolExecutor(max_workers=4) as pool:
        for name, rows, error in pool.map(read,queries(mode,scopes,now)):
            if error:
                problems[name] = error
            else:
                pages[name] = rows
    result = reduce_health(pages,problems,scopes,now)
    if not pages:
        result["error"] = next(iter(problems.values()),"未获得所需权限。请重新授权。")
    return result
