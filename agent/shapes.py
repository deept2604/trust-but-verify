"""expected_answer_shape validation -> follow-up questions.

Requirement 3: turn vague answers into precise structured facts. Rather than
prompting a model to "ask a good follow-up", each question card declares the
shape its answer must take, and we re-ask deterministically until the answer
validates. Cheap, testable, and it cannot loop forever.
"""
import re

MAX_FOLLOW_UPS = 2

# A person saying they don't know is a legitimate, useful answer — it becomes
# "Unknown - needs confirmation" in the export. It must NOT be recorded as
# confirmed_by_user with the literal string "unknown" as the value.
DISCLAIM = re.compile(
    r"^\s*(unknown|don'?t know|do not know|no idea|not sure|n/?a|skip|tbd|"
    r"unsure|can'?t say|need to check|i'?ll check)\b", re.I)


def is_disclaimer(answer: str) -> bool:
    return bool(DISCLAIM.match((answer or "").strip()))

YES = re.compile(r"^\s*(yes|y|true|we do|correct|affirmative)\b", re.I)
NO = re.compile(r"^\s*(no|n|false|we do not|we don't|negative)\b", re.I)
VAGUE = re.compile(
    r"^\s*(i think|maybe|probably|not sure|dunno|don't know|kind of|sort of|"
    r"i guess|possibly|somewhat|we might)\b", re.I
)
CADENCE_WORDS = re.compile(
    r"\b(annual|annually|yearly|quarterly|monthly|weekly|daily|semi-annual|"
    r"biannual|continuous|continuously|every \d+ (days?|weeks?|months?|years?)|ad hoc)\b", re.I
)
NUM_UNIT = re.compile(
    r"\b\d{1,4}\s*(characters?|days?|hours?|business days?|weeks?|months?|years?|minutes?)\b", re.I
)


def validate(shape: str, answer: str) -> tuple[bool, str]:
    """Return (ok, follow_up_question_if_not_ok)."""
    text = (answer or "").strip()
    if not text:
        return False, "That came through empty — could you answer the question?"
    if VAGUE.match(text) and len(text.split()) < 12:
        return False, ("That's a bit uncertain and this goes into a real questionnaire. "
                       "Can you give a definite answer, or say \"unknown\" and I'll flag it "
                       "for confirmation?")

    if shape == "bool":
        if YES.match(text) or NO.match(text):
            return True, ""
        return False, "Is that a yes or a no? Please start with Yes or No (you can add detail after)."

    if shape == "enum":
        if CADENCE_WORDS.search(text):
            return True, ""
        return False, ("I need a specific frequency — for example annually, semi-annually, "
                       "quarterly, monthly, or continuously. Which is it?")

    if shape == "number+unit":
        if NUM_UNIT.search(text):
            return True, ""
        return False, ("I need a number with its unit (for example \"7 days\" or "
                       "\"12 characters\"). What's the exact figure?")

    if shape == "list":
        items = [p for p in re.split(r",|;|\n|\band\b", text) if p.strip()]
        if len(items) >= 2 or re.search(r"\bnone\b|\bn/a\b", text, re.I):
            return True, ""
        return False, ("Please give the full list (comma-separated), or say \"none\" if "
                       "there aren't any.")

    if len(text.split()) < 3:
        return False, "Could you give me a bit more detail than that — a sentence or two?"
    return True, ""
