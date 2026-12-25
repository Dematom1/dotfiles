"""Share links: <stall>.<expiry in seconds>.<signature>."""

import hashlib
import hmac

KEY = b"stall-links"


def sign(stall, expires):
    body = f"{stall}.{expires}"
    return f"{body}.{hmac.new(KEY, body.encode(), hashlib.sha256).hexdigest()[:16]}"


def open_link(link, now):
    """The stall a link points to, or None when the link is forged or expired."""
    stall, expires, _ = link.rsplit(".", 2)
    if not hmac.compare_digest(sign(stall, expires), link):
        return None
    if now >= int(expires):
        return None
    return stall
