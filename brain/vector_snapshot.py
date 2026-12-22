"""Experimental read-only search over one immutable branch snapshot."""
from collections import defaultdict

from brain.concepts import concepts
from brain.retrieval import MODEL, encoder, rank, terms


class VectorSnapshot:
    def __init__(self, db, repo, branch):
        self.db = db
        self.scope = (repo, branch)
        self.rows = db.execute("""MATCH (m:Memory)
            WHERE m.repo_id=$repo AND m.branch=$branch AND m.status='active'
            RETURN m.kind, m.subject_key, m.title, m.content, m.authority, m.topic
            ORDER BY m.updated_at DESC, m.id""", {"repo": repo, "branch": branch}).get_all()
        self.postings = defaultdict(set)
        self.required = set()
        self.encode, _ = encoder(MODEL)
        db.execute("CREATE NODE TABLE Candidate(id INT64 PRIMARY KEY, embedding FLOAT[256])")
        batch = []
        for i, (kind, key, title, body, _, topic) in enumerate(self.rows):
            meta = f"{title} {key} {topic}"
            if kind == "constraint":
                self.required.add(i)
            for token in (*terms(meta), *terms(body), *concepts(meta)):
                self.postings[token].add(i)
            label = " ".join(terms(meta))
            for offset, text in enumerate((label, label + " " + body[:384])):
                batch.append({"id": 2*i + offset, "embedding": self.encode(text).tolist()})
            if len(batch) == 256 or i == len(self.rows) - 1:
                db.execute("""UNWIND $batch AS row CREATE (:Candidate {
                    id: row.id, embedding: row.embedding})""", {"batch": batch})
                batch.clear()
        if self.rows:
            db.execute("CALL CREATE_VECTOR_INDEX('Candidate','nearest','embedding')")

    def search(self, query, repo, branch):
        if (repo, branch) != self.scope:
            raise ValueError("Snapshot scope mismatch")
        if not self.rows or not query.strip():
            return rank(query, self.rows)[0]
        ids = self.required.copy()
        words = terms(query)
        for token in (*words, *concepts(query)):
            ids.update(self.postings.get(token, ()))
        if words:
            vector = self.encode(" ".join(words))
            if vector.any():
                limit = min(96, 2 * len(self.rows))
                hits = self.db.execute(f"""CALL QUERY_VECTOR_INDEX(
                    'Candidate','nearest',$v,{limit}) RETURN node.id""",
                    {"v": vector.tolist()}).get_all()
                ids.update(row[0] // 2 for row in hits)
        return rank(query, [self.rows[i] for i in sorted(ids)])[0]
