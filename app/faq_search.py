import math
import re

STOPWORD_TEXT = """
a an and are as at be by can do does for from get how i if in is it me my of on or
our the there this to what when where which who why will with you your much many any
we us monday tuesday wednesday thursday friday saturday sunday today tomorrow see back happen
"""
STOPWORDS = set(STOPWORD_TEXT.split())
SYNONYMS = {
    **dict.fromkeys(
        ["move", "moved", "moving", "postpone", "postponed", "postponing"],
        "reschedule",
    ),
    **dict.fromkeys(["shift", "shifted", "shifting"], "reschedule"),
    **dict.fromkeys(["switch", "switched", "switching"], "change"),
    **dict.fromkeys(["pay", "paid", "paying"], "payment"),
    "holiday": "break",
    "holidays": "break",
    "vacation": "break",
    "child": "student",
    "kid": "student",
    "program": "programme",
    "programs": "programme",
}
# Lower values return entries that only share a common word.
MIN_COVERAGE = 0.6
# A word used by at most this many FAQs is rare: it carries the question's topic.
RARE_MAX_USES = 3


def terms(text: str) -> set[str]:
    # Only as a phrase: "money" alone is also about fees, not refunds.
    text = text.casefold().replace("money back", "refund")
    # Two or more characters: "Thursday's" must not leave a word "s".
    words = re.findall(r"[a-z0-9]{2,}", text)
    return {
        stem(SYNONYMS.get(word, word))
        for word in words
        if word not in STOPWORDS and stem(word) not in STOPWORDS
    }


def stem(word: str) -> str:
    # Repeated, so a plural ends like its singular: "siblings" -> "sibling" -> "sibl".
    for suffix in ("ing", "ed", "es", "s", "e"):
        shortest = 3 if suffix == "s" else 4
        if word.endswith(suffix) and len(word) - len(suffix) >= shortest:
            return stem(word[: -len(suffix)])
    return word


def search(query: str, faqs: list[dict]) -> list[dict]:
    query_terms = terms(query)
    documents = [(faq, terms(faq["question"]), terms(faq["answer"])) for faq in faqs]

    uses = {
        term: sum(term in q or term in a for _, q, a in documents)
        for term in query_terms
    }
    weights = {
        term: math.log((len(documents) + 1) / (used + 1)) + 1
        for term, used in uses.items()
    }
    total = sum(weights.values())
    rare = {term for term, used in uses.items() if 1 <= used <= RARE_MAX_USES}
    ranked = []
    for faq, question, answer in documents:
        in_question = sum(w for t, w in weights.items() if t in question)
        in_either = sum(w for t, w in weights.items() if t in question | answer)
        # A rare word must be in the question, and none may be missing: common
        # words alone ("session") or another topic ("pay" for the app) is a guess.
        if (
            rare & question
            and rare <= question | answer
            and in_either / total >= MIN_COVERAGE
        ):
            score = 2 * in_question + in_either
            # On a tie, the question with fewer other words is the closer one.
            closeness = -len(question - query_terms)
            ranked.append((score, closeness, faq["updated_at"], faq))
    ranked.sort(key=lambda item: item[:3], reverse=True)
    return [item[3] for item in ranked]
