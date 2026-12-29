"""Small BM25 index over plan documents, plus a grounding check on answers."""

import math
import re

# "fund" is in the list because it says nothing in a corpus that is all about one fund.
STOP = set("a an and are at be by can do does for fund how i if in is it many my of on or the to "
           "what when who will with".split())


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", re.sub(r"['’]s\b", "", text.lower()))
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words if w not in STOP]


def search(docs: list[dict], query: str, k: int = 2, min_score: float = 0.8) -> list[dict]:
    """Return the k best sections. An empty list tells the agent to say it doesn't know."""
    if not docs:
        return []
    bags = [tokens(d["title"] + " " + d["text"]) for d in docs]
    avg = sum(map(len, bags)) / len(bags)
    scored = []
    for doc, bag in zip(docs, bags, strict=True):
        score = 0.0
        for term in set(tokens(query)):
            tf = bag.count(term)
            if tf:
                df = sum(term in other for other in bags)
                idf = math.log(1 + (len(bags) - df + 0.5) / (df + 0.5))
                score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * len(bag) / avg))
        if score >= min_score:
            scored.append((score, doc))
    scored.sort(key=lambda pair: -pair[0])
    return [doc for _, doc in scored[:k]]


def ungrounded(answer: str, sources: list[str]) -> list[str]:
    """List cited sections and numbers in an answer that no tool result contained."""
    seen = "\n".join(sources)
    cited = re.findall(r"\[([A-Z]+-[\d.]+)\]", answer)
    prose = re.sub(r"\[[^\]]*\]", "", answer)
    numbers = re.findall(r"\d+(?:[.,]\d+)*", prose)
    known = set(re.findall(r"\d+(?:[.,]\d+)*", seen))
    return [c for c in cited if c not in seen] + [n for n in numbers if n not in known]
