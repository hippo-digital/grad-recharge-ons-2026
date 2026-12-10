class FakeCollection:
    """Stands in for a pymongo collection in tests."""

    def __init__(self, docs=(), fail_insert=False):
        self.docs = list(docs)
        self.fail_insert = fail_insert
        self.indexes = []

    def create_index(self, key, unique=False):
        self.indexes.append((key, unique))

    def distinct(self, key):
        return [d[key] for d in self.docs]

    def find_one(self, query):
        return next(
            (d for d in self.docs if all(d.get(k) == v for k, v in query.items())),
            None,
        )

    def insert_many(self, docs):
        if self.fail_insert:
            raise RuntimeError("database unavailable")
        self.docs.extend(docs)
