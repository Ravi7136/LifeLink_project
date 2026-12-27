from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from apps.assistant import ratelimit
from apps.assistant.forms import AskForm
from apps.assistant.services import answer_question

# The assistant answers Tier A questions for anyone, signed in or not - the data
# is already public on the search pages, so requiring a login would protect
# nothing and lose the demo's best first impression.


@require_http_methods(["GET", "POST"])
def ask(request):
    """The assistant page. POST asks a question; htmx swaps the answer in."""
    form = AskForm(request.POST or None)
    answer = None
    limit_state = None

    if request.method == "POST" and form.is_valid():
        limit_state = ratelimit.consume(request)
        if limit_state.allowed:
            # The identity is passed in, not looked up inside the service, so
            # the tier routing is always explicit about whose records it may read.
            answer = answer_question(form.cleaned_data["question"], user=request.user)

    template = (
        "partials/assistant_answer.html"
        if request.headers.get("HX-Request")
        else "assistant/ask.html"
    )
    return render(
        request,
        template,
        {
            "form": form,
            "answer": answer,
            "limit": limit_state,
            "examples": [
                "Which blood banks have recorded O- in Hyderabad?",
                "Is there any platelets stock in Pune?",
                "Where are the blood banks in Chennai?",
            ],
        },
    )
