"""Mask untrusted values before rendering logs or local diagnostic reports."""
import hashlib
import re

PRIVATE = re.compile(r'(?i)(?:[a-z][\w+.-]*://|[a-z]:[\\/]|/(?:home|Users)/|(?:bearer|password|token|signature|secret|apikey|api_key|auth|credential)[=: ]|\bgh[pousr]_|github[_]pat_|[?&][\w.-]+=|\b(?:10|127|192\.168|172\.(?:1[6-9]|2\d|3[01])|198\.1[89]|169\.254)\.\d+\.\d+|[\w.+-]+@[\w.-]+\.)')


def safe(value):
    if isinstance(value, dict):
        return {safe(key): safe(item) for key,item in value.items()
                if str(key).lower() not in ('dns','exception_message','strerror','authorization','cookie','raw','body','headers')}
    if isinstance(value,(list,tuple)):
        return [safe(item) for item in value]
    if isinstance(value,str) and (PRIVATE.search(value) or "::" in value or len(value)>512):
        return "redacted-"+hashlib.sha256(value.encode()).hexdigest()[:16]
    return value
