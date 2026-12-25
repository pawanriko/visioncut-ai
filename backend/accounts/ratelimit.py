"""Tiny fixed-window rate limiting on Django's cache.

The default cache backend is per-process memory — on the single
instance that is exactly the process that matters. If HireSense
ever runs multiple workers, point CACHES at Redis and this module keeps
working unchanged.

Limits are generous for a person and useless for a script: login
10/min, signup 5/min, password reset 5/min, all per client IP.
"""

import time
from functools import wraps

from django.core.cache import cache
from django.http import HttpResponse, JsonResponse


def _client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        # Behind Render's single proxy hop the LAST entry is the one the
        # proxy appended (the real client); earlier entries can be
        # spoofed by the client to dodge per-IP limits.
        return forwarded.split(",")[-1].strip()
    return request.META.get("REMOTE_ADDR", "unknown")


def rate_limit(name, limit, window_seconds=60, json_response=True):
    """Limit POSTs to ``limit`` per ``window_seconds`` per client IP."""

    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.method == "POST":
                bucket = int(time.time()) // window_seconds
                key = f"ratelimit:{name}:{_client_ip(request)}:{bucket}"
                try:
                    count = cache.incr(key)
                except ValueError:
                    cache.add(key, 1, timeout=window_seconds + 5)
                    count = 1
                if count > limit:
                    if json_response:
                        return JsonResponse(
                            {"error": "Too many requests — please slow down."},
                            status=429,
                        )
                    return HttpResponse(
                        "Too many requests — please slow down.", status=429
                    )
            return view(request, *args, **kwargs)

        return wrapped

    return decorator
