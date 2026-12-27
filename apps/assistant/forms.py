from django import forms

from apps.assistant.services import MAX_QUESTION_LENGTH


class AskForm(forms.Form):
    question = forms.CharField(
        label="Ask about blood availability",
        max_length=MAX_QUESTION_LENGTH,
        widget=forms.TextInput(
            attrs={
                "placeholder": "Which blood banks have recorded O- in Hyderabad?",
                "autocomplete": "off",
            }
        ),
    )
