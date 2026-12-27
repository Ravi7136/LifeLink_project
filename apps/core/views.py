from django.db import OperationalError
from django.shortcuts import render

from apps.inventory.views import search_context


def home(request):
    """The public blood search. No login, by design - requirements 1.3.

    The database guard is deliberate: with Supabase behind this, an unreachable
    database is a plausible demo-day failure, and it should explain itself
    rather than show a stack trace.
    """
    try:
        context = search_context(request)
        context["db_ok"] = True
    except OperationalError as exc:
        context = {"db_ok": False, "db_error": str(exc), "records": [], "form": None}
    return render(request, "core/home.html", context)
