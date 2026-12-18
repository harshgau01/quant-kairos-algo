"""Bounded, non-secret preflight errors for dashboard and logs."""
import re
from risk import RiskError
def failure_reason(stage,exc):
    if isinstance(exc,RiskError):
        reason=str(exc)[:220]
    elif isinstance(exc,RuntimeError) and re.fullmatch(r'HTTP \d{3}(?: [A-Za-z0-9_.-]{1,80})?',str(exc)):
        reason=str(exc)
    elif isinstance(exc,KeyError):
        # Only expose a short schema field name, never arbitrary response bodies.
        field=str(exc.args[0]) if exc.args else ''
        reason='Required API field missing: '+field if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,45}',field) else 'Required API field missing'
    else:
        reason='Unable to complete check ('+type(exc).__name__+')'
    return stage+': '+reason
