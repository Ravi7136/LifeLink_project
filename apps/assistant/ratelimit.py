"""AD-22: the assistant endpoint is rate-limited per actor.

Every question costs a provider call, so an unthrottled endpoint is a way to
spend someone's API budget. Keyed on the user id when signed in and on the
client address otherwise, in the Django cache - which is per-process locmem by
default. That is honest for a local POC and noted as a limitation: a real
deployment needs a shared cache, or the limit resets whenever the server does.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.core.cache import cache

WINDOW_SECONDS = 60
MAX_QUESTIONS_PER_WINDOW = 10


@dataclass(frozen=True)
class RateLimitState:
    allowed: bool
    used: int
    limit: int = MAX_QUESTIONS_PER_WINDOW

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)


def actor_key(request) -> str:
    if request.user.is_authenticated:
        return f"assistant:user:{request.user.pk}"
    # Anonymous visitors may use Tier A, so they are limited by address. Behind
    # a proxy this would need the forwarded header; locally it is the peer.
    return f"assistant:ip:{request.META.get('REMOTE_ADDR', 'unknown')}"


def consume(request) -> RateLimitState:
    """Count this question against the actor's window."""
    key = actor_key(request)
    used = cache.get(key, 0) + 1
    # set() with a fresh timeout each time makes this a sliding-ish window. A
    # strict fixed window would need an atomic incr the locmem backend lacks.
    cache.set(key, used, WINDOW_SECONDS)
    return RateLimitState(allowed=used <= MAX_QUESTIONS_PER_WINDOW, used=used)


def reset(request) -> None:
    """For tests, and for the management of a demo that hits the limit."""
    cache.delete(actor_key(request))
