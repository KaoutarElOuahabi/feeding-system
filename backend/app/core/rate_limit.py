"""Shared slowapi rate limiter.

Defined in its own module so both the app factory (to register the middleware
and error handler) and the auth router (to decorate the login endpoint) use the
same instance. Storage is in-memory by default — no database involvement, so
this stays database-agnostic.
"""

from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address)
