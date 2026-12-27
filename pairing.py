"""One short-lived, scope-limited phone session. All calls serialized by Host.lock."""
import hmac
import secrets
import time


class Denied(Exception):
    def __init__(self, message="此设备未获授权。请从电脑托盘重新进入。", status=403):
        super().__init__(message)
        self.status = status


def equals(a, b):
    return bool(a and b and a.isascii() and b.isascii() and hmac.compare_digest(a, b))


class Pairing:
    def __init__(self, origin, clock=time.monotonic):
        self.clock = clock
        self.local = origin + "/phone"
        self.lan = ""
        self.qr = None
        self.clear()

    def clear(self):
        self.token = self.code = self.check = None
        self.companion = False
        self.approved = False
        self.attempts = self.until = 0

    def expire(self):
        if self.until and self.clock() >= self.until:
            self.clear()
            return True
        return False

    def issue(self):
        self.expire()
        if self.approved or self.check:
            raise Denied("请先撤销现有连接或申请。", 409)
        self.clear()
        self.code = f"{secrets.randbelow(100_000_000):08d}"
        self.until = self.clock() + 120

    def claim(self, code):
        self.expire()
        if not self.code or not equals(self.code, code):
            if self.code:
                self.attempts += 1
                if self.attempts >= 5:
                    self.clear()
            raise Denied("配对码无效、已使用或已过期。请在电脑上重新生成。", 401)
        self.code = None
        self.token = secrets.token_urlsafe(32)
        self.check = f"{secrets.randbelow(10_000):04d}"
        self.until = self.clock() + 90
        return self.token

    def approve(self, check, companion=False):
        self.expire()
        if not self.token or not equals(self.check, check):
            raise Denied("核对号不符或已过期。")
        self.check = None
        self.approved = True
        self.companion = companion
        self.until = self.clock() + 1200

    def info(self):
        return dict(enabled=True, url=self.lan or self.local, qr=self.qr,
                    reason=("局域网 HTTPS 已开启。仅在 iPhone 信任本机证书后连接，配对有效 20 分钟。"
                            if self.lan else "仅本机联调。iPhone 请从托盘开启局域网 HTTPS，未配对可用延迟试听。"),
                    code=self.code, check=self.check, connected=self.approved, companion=self.companion,
                    expires=max(0, int(self.until - self.clock())))
