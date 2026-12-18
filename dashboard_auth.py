"""Shared dashboard password validation and bounded hosted login throttling."""
import hmac, os, threading, time
MIN_PASSWORD_LENGTH=6
USERNAME='harshgau01'
CONFIG_MESSAGE=(
    'Dashboard password is not configured. In Render > Environment, set '
    'DASHBOARD_PASSWORD to at least 6 characters, save and redeploy. '
    'For localhost set the same variable in .env or terminal and restart.'
)
def configured_password():
    return os.getenv('DASHBOARD_PASSWORD','')
def password_ready(password=None):
    p=configured_password() if password is None else password
    return isinstance(p,str) and len(p)>=MIN_PASSWORD_LENGTH and bool(p.strip())
class LoginGuard:
    """Single-account cooldown shared by all proxy addresses. No IP-header trust."""
    def __init__(self,limit=6,period=60,clock=time.monotonic):
        self.limit=limit;self.period=period;self.clock=clock
        self.lock=threading.Lock();self.failures=0;self.blocked_until=0
        self.window_start=None
    def verify(self,username,password,expected,throttle=True):
        if not password_ready(expected):return 'unconfigured',0
        # A browser's first request has no credentials. Do not count a challenge.
        if username is None or password is None:return 'invalid',0
        with self.lock:
            now=self.clock()
            if throttle and now<self.blocked_until:
                return 'throttled',max(1,int(self.blocked_until-now+0.999))
            if self.window_start is None or now-self.window_start>=self.period:
                self.window_start=now;self.failures=0
            good_user=hmac.compare_digest(str(username).encode(),USERNAME.encode())
            good_password=hmac.compare_digest(str(password).encode(),expected.encode())
            if good_user and good_password:return 'ok',0
            if throttle:
                self.failures+=1
                if self.failures>=self.limit:
                    self.blocked_until=now+self.period
                    self.failures=0;self.window_start=None
                    return 'throttled',self.period
            return 'invalid',0
