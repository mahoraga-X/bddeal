"""AI Shopping Assistant views."""

from django.shortcuts import render

from apps.assistant.services import get_cx_insights_for_user, run_assistant_query
from apps.core.security import rate_limit


@rate_limit("ai_assistant", limit=30, window_seconds=300)
def assistant_chat_view(request):
    """Interactive natural-language AI Shopping Assistant grounded in real DB records."""
    query = (request.POST.get("q") or request.GET.get("q") or "").strip()
    result = run_assistant_query(request.user, query) if query else None
    cx = get_cx_insights_for_user(request.user)
    return render(
        request,
        "assistant/chat.html",
        {
            "query": query,
            "result": result,
            "cx": cx,
            "active_nav": "assistant",
        },
    )
