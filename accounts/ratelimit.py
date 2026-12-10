import functools
import logging

from django.core.cache import cache
from django.http import HttpResponse

logger = logging.getLogger(__name__)


def get_client_ip(request) -> str:
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "unknown")


def rate_limit(key_prefix: str, limit: int = 15, window: int = 60, methods=("POST",)):
    """Simple cache-backed rate limiter for Django HTML endpoints."""
    def decorator(view_func):
        @functools.wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if request.method in methods:
                ip = get_client_ip(request)
                cache_key = f"rl:{key_prefix}:{ip}"
                try:
                    count = cache.get(cache_key, 0)
                    if count >= limit:
                        return HttpResponse(
                            "Too many requests. Please wait a minute and try again.",
                            status=429,
                            content_type="text/plain",
                        )
                    if count == 0:
                        cache.set(cache_key, 1, timeout=window)
                    else:
                        try:
                            cache.incr(cache_key)
                        except ValueError:
                            cache.set(cache_key, count + 1, timeout=window)
                except Exception as exc:
                    logger.warning("Rate-limit cache unavailable (%s): %s", type(exc).__name__, exc)
            return view_func(request, *args, **kwargs)

        return wrapper

    return decorator
