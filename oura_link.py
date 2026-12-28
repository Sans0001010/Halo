"""Oura v2. Only authorization, token rotation and read-only main sleep details.

https://cloud.ouraring.com/docs/authentication
https://cloud.ouraring.com/v2/docs
"""
import base64
from datetime import datetime, timedelta
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import secrets
import socket
import ssl
import time
from urllib.parse import parse_qs, urlencode, urlsplit
from sleep_summary import oura_nights

HOST = "api.ouraring.com"
# Oura permits plain HTTP only for the literal localhost name. Bind only to loopback.
ADDRESS = ("127.0.0.1", 8879)
CALLBACK = "http://localhost:8879/oura/callback"
GRANT = "https://cloud.ouraring.com/oauth/authorize"
SLEEP = "/v2/usercollection/sleep"
TOKEN = "/oauth/token"


class LinkError(Exception):
    """Only static, non-secret UI messages."""


def check(condition, message="Oura 返回的资料不完整，请重试。"):
    if not condition:
        raise LinkError(message)


def valid(s, limit=4096):
    return type(s) is str and 0 < len(s) <= limit and s.isascii() and s.isprintable() and not any(c.isspace() for c in s)


def authorization(client, state, verifier):
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
    return GRANT + "?" + urlencode(dict(response_type="code", client_id=client, redirect_uri=CALLBACK,
        scope="daily", state=state, code_challenge=challenge, code_challenge_method="S256"))


def callback(path, host, state):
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
    if "error" in params or params.get("scope",["daily"]) != ["daily"]:
        return ""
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
        value=callback(self.path,hosts[0],self.server.expected) if len(hosts)==1 else None
        self.server.code=value
        self.send_response(200 if value else 400)
        self.send_header("Content-Type","text/html; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'none'; frame-ancestors 'none'")
        self.end_headers()
        note="授权已返回，请切回 Halo 查看同步结果。" if value else "本次未授权，请返回 Halo。"
        self.wfile.write(("<!doctype html><meta charset=utf-8><title>Halo</title><h2>Halo</h2><p>"+note+"</p>").encode())


def browser_code(client, verifier):
    try:
        local=LocalAuth(ADDRESS,Handler)
    except OSError:
        raise LinkError("本机授权端口 8879 不可用。请关闭其他授权窗口后重试。") from None
    with local:
        local.expected=secrets.token_urlsafe(32)
        local.code=None
        local.timeout=.5
        os.startfile(authorization(client,local.expected,verifier))
        until=time.monotonic()+300
        while local.code is None and time.monotonic()<until:
            local.handle_request()
        check(local.code is not None,"授权已超时，请重新连接。")
        check(local.code,"没有获得 Oura 的 daily 权限。")
        return local.code


def request(path, *, fields=None, access=None):
    # Fixed HTTPS origin. Never follow a redirect or relay authentication to another service.
    check((path==TOKEN and fields and not access) or (path.startswith(SLEEP+"?") and not fields and valid(access)))
    c=http.client.HTTPSConnection(HOST,context=ssl.create_default_context(),timeout=15)
    headers={"Accept":"application/json","User-Agent":"Halo-Windows/1.0"}
    try:
        if fields:
            headers["Content-Type"]="application/x-www-form-urlencoded"
            c.request("POST",path,urlencode(fields),headers)
        else:
            headers["Authorization"]="Bearer "+access
            c.request("GET",path,headers=headers)
        r=c.getresponse()
        check(r.status not in (400,401,403),"Oura 未接受授权，请核对应用凭据、回调地址和 daily 权限。")
        check(r.status!=429,"Oura 请求过于频繁，请稍后同步。")
        check(r.status==200,"Oura 服务暂时不可用。")
        buf=r.read(4194305)
        check(len(buf)<=4194304,"Oura 数据量超出本机限制。")
        data=json.loads(buf)
        check(isinstance(data,dict))
        return data
    except (OSError,http.client.HTTPException,ValueError):
        raise LinkError("无法完成 Oura 请求，请检查网络后重试。") from None
    finally:
        c.close()


def issue(client,secret,**params):
    data=request(TOKEN,fields=dict(client_id=client,client_secret=secret,**params))
    check(str(data.get("token_type","")).lower()=="bearer" and valid(data.get("access_token"))
          and valid(data.get("refresh_token")) and data.get("scope","daily")=="daily")
    seconds=int(data.get("expires_in",0))
    check(60<seconds<=366*86400)
    return dict(client=client,secret=secret,access=data["access_token"],refresh=data["refresh_token"],
                expires=int(time.time())+seconds)


def connect(client,secret):
    check(valid(client,256) and valid(secret,512),"请填写 Oura 的 Client ID 和 Client Secret。")
    verifier=secrets.token_urlsafe(64)
    code=browser_code(client,verifier)
    return issue(client,secret,grant_type="authorization_code",code=code,redirect_uri=CALLBACK,code_verifier=verifier)


def nights(account,save,now=None):
    if account["expires"]<=time.time()+90:
        account=issue(account["client"],account["secret"],grant_type="refresh_token",refresh_token=account["refresh"])
        save(account)  # Single-use refresh tokens must be rotated even when the subsequent read fails.
    now=now or datetime.now().astimezone()
    day=now.date()
    args=dict(start_date=str(day-timedelta(days=6)),end_date=str(day))
    docs=[]
    for _ in range(4):
        data=request(SLEEP+"?"+urlencode(args),access=account["access"])
        check(type(data.get("data")) is list and len(data["data"])<=512)
        docs.extend(data["data"])
        token=data.get("next_token")
        if not token:
            return oura_nights(docs,now)
        check(valid(token) and args.get("next_token")!=token)
        args["next_token"]=token
    raise LinkError("Oura 分页异常，请稍后再试。")
