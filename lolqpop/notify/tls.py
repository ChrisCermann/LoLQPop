"""Trusted certificates for connections to push services (ntfy, Apple, Google).

Windows fills its root store lazily: a root that no browser has needed yet
(e.g. the one behind web.push.apple.com) is missing, and Python's check fails
with "unable to get local issuer certificate". So the Windows store is combined
with Mozilla's bundle from certifi.
"""

from __future__ import annotations

import functools
import logging
import ssl

log = logging.getLogger(__name__)


@functools.cache
def client_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()  # Windows certificate store
    try:
        import certifi

        ctx.load_verify_locations(cafile=certifi.where())
    except (ImportError, OSError, ssl.SSLError) as exc:
        log.warning("certifi bundle not available, only the Windows store is used: %s", exc)
    return ctx
