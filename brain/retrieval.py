"""Exact identifiers, inverse document frequency and optional offline Model2Vec."""
import math
import os
import re
import unicodedata
from collections import Counter, OrderedDict
from hashlib import sha256
from threading import Lock
from functools import lru_cache
from pathlib import Path

from brain.concepts import concepts

STOP = set("""a an the what why how which who when where is are was were do does did
can could should would please tell show me my we our you your this that it there
of for with in on to and or about from have has had be been i us use using
decide decided project remember recall saved general""".split())
WORD = re.compile(r"[^\W_]+(?:\+\+|#)?")
CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
MODEL = Path.home() / ".cortex" / "potion-8m"


def terms(text):
    text = unicodedata.normalize("NFKC", text)
    return tuple(dict.fromkeys(w for w in WORD.findall(CAMEL.sub(" ", text).casefold())
                               if w not in STOP))


@lru_cache(maxsize=1)
def encoder(folder):
    import numpy as np
    from safetensors.numpy import load_file
    from tokenizers import Tokenizer
    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    table = load_file(str(folder / "model.safetensors"))["embeddings"]
    if table.shape != (tokenizer.get_vocab_size(), 256):
        raise ValueError("Model and vocabulary disagree")

    unknown = tokenizer.token_to_id("[UNK]")

    def encode(text):
        ids = [i for i in tokenizer.encode(text, add_special_tokens=False).ids
               if i != unknown]
        if not ids:
            return np.zeros(256, dtype=np.float32)
        v = table[ids].mean(axis=0)
        return v / max(float(np.linalg.norm(v)), 1e-9)
    # Cache only derived document vectors. Recheck live Kuzu rows on every call.
    cache = OrderedDict()
    lock = Lock()

    def document(text):
        key = sha256(text.encode()).digest()
        with lock:
            if key in cache:
                cache.move_to_end(key)
                return cache[key]
            cache[key] = encode(text)
            if len(cache) > 4096:
                cache.popitem(last=False)
            return cache[key]

    return encode, document


def rank(query, rows):
    words = terms(query)
    if len(words) > 48:
        words = words[:24] + words[-24:]
    if not query.strip():
        return sorted([(0, k == "constraint", k, t, b, a) for k, _, t, b, a, _ in rows],
                      key=lambda x: x[1], reverse=True), "broad"
    docs, freq = [], Counter()
    for kind, key, title, body, authority, topic in rows:
        meta = terms(f"{title} {key} {topic}")
        content = set(terms(body))
        freq.update(set(meta) | content)
        docs.append((kind, title, body, authority, meta, content))
    weights = {w: math.log(1 + (len(rows) + 1) / (freq[w] + 1)) for w in words}
    related = concepts(query)
    mode = "lexical"
    # Skip semantic startup for an unambiguous literal match. Never embed opaque IDs alone.
    semantic = words and any(w.isalpha() and len(w) >= 3 for w in words) and not all(
        freq[w] for w in words)
    similarities = {}
    if semantic and docs and os.getenv("CORTEX_SEMANTIC", "1") != "0" and MODEL.is_dir():
        try:
            encode, document = encoder(MODEL)
            vector = encode(" ".join(words))
            for i, (_, _, body, _, meta, _) in enumerate(docs):
                # Keep numeric IDs in exact ranking. Do not let repeated serial
                # numbers dominate a semantic query.
                label = " ".join(w for w in meta if not w.isdecimal())
                title_score = float(vector @ document(label)) if label else 0
                combined = label + " " + body[:384]
                similarities[i] = max(title_score, float(vector @ document(combined)) - 0.04)
            mode = "hybrid"
        except Exception:
            similarities = {}
            mode = "lexical-fallback"
    results = []
    for i, (kind, title, body, authority, meta, content) in enumerate(docs):
        exact = sum(weight * (3 if w in meta else 1 if w in content else 0)
                    for w, weight in weights.items())
        sim = similarities.get(i, 0)
        alias = related and not exact and related.intersection(concepts(" ".join(meta)))
        if not exact and not alias and sim < 0.37 and kind != "constraint":
            continue
        score = (2 + exact if exact else 1 if alias else 0) + max(0, sim)
        results.append((score, kind == "constraint", kind, title, body, authority))
    results.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return results, mode
