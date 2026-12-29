"""A small in-memory Firestore for the tests. Transactions behave like Firestore's: a commit is refused (Aborted) if a
document the transaction read has changed since, and `retrying` runs the function again, as firestore.transactional does."""

from google.api_core.exceptions import Aborted, AlreadyExists
from firebase_admin import firestore


class Snap:
    def __init__(self, id, data, reference=None):
        self.id, self._data, self.exists, self.reference = id, data, data is not None, reference

    def to_dict(self):
        return None if self._data is None else {k: (dict(v) if isinstance(v, dict) else v) for k, v in self._data.items()}


class Store:
    def __init__(self):
        self.docs, self.versions, self.before_commit = {}, {}, None

    def put(self, path, data):
        self.docs[path] = data
        self.versions[path] = self.versions.get(path, 0) + 1


class Ref:
    def __init__(self, store, path):
        self.store, self.path, self.id = store, path, path.split("/")[1]

    def get(self, transaction=None):
        if transaction is not None:
            transaction.reads[self.path] = self.store.versions.get(self.path, 0)
        return Snap(self.id, self.store.docs.get(self.path))

    def set(self, data, merge=False):
        self.store.put(self.path, {**(self.store.docs.get(self.path) or {}), **data} if merge else data)

    def delete(self):
        if self.store.docs.pop(self.path, None) is not None:
            self.store.versions[self.path] += 1

    def create(self, data):
        if self.path in self.store.docs:
            raise AlreadyExists("exists")
        self.store.put(self.path, data)

    def update(self, data):
        doc = dict(self.store.docs[self.path])
        for key, value in data.items():
            if "." in key:
                parts = key.split(".")
                target = doc
                for part in parts[:-1]:
                    nested = dict(target.get(part) or {})
                    target[part] = nested
                    target = nested
                target[parts[-1]] = value
            else:
                doc[key] = value
        self.store.put(self.path, doc)


class Query:
    def __init__(self, store, name, rows=None):
        self.store, self.name, self.rows = store, name, rows

    def _all(self):
        if self.rows is not None:
            return self.rows
        return [
            Snap(p.split("/")[1], d, reference=Ref(self.store, p))
            for p, d in self.store.docs.items()
            if p.startswith(self.name + "/")
        ]

    def where(self, filter):
        keep = {"==": lambda a, b: a == b, "in": lambda a, b: a in b}[filter.op_string]
        return Query(self.store, self.name, [s for s in self._all() if keep(s._data.get(filter.field_path), filter.value)])

    def limit(self, n):
        return self

    def stream(self):
        return iter(self._all())


class Collection(Query):
    def document(self, id=None):
        doc_id = id or f"auto-{len(self.store.docs) + 1}"
        return Ref(self.store, f"{self.name}/{doc_id}")


class Tx:
    def __init__(self, store):
        self.store, self.reads, self.writes = store, {}, []

    def set(self, ref, data, merge=False):
        self.writes.append((ref.path, data, merge))

    def update(self, ref, data):
        self.writes.append((ref.path, data, "update"))

    def delete(self, ref):
        self.writes.append((ref.path, None, "delete"))

    def commit(self):
        if self.store.before_commit:
            hook, self.store.before_commit = self.store.before_commit, None
            hook()  # another guest's booking lands while this one is still in flight
        if any(self.store.versions.get(p, 0) != v for p, v in self.reads.items()):
            raise Aborted("contention")
        for path, data, merge in self.writes:
            if merge == "delete":
                Ref(self.store, path).delete()
                continue
            current = dict(self.store.docs.get(path) or {})
            if merge == "update":
                data = {**current, **data}
            elif merge:
                days = {**current.get("days", {}), **data.get("days", {})}
                days = {k: v for k, v in days.items() if v is not firestore.DELETE_FIELD}
                data = {**current, **data, "days": days}
            self.store.put(path, data)


class Batch:
    def __init__(self, store):
        self.store, self.ops = store, []

    def create(self, ref, data):
        self.ops.append(("create", ref, data))

    def set(self, ref, data, merge=False):
        self.ops.append(("set", ref, data, merge))

    def update(self, ref, data):
        self.ops.append(("update", ref, data))

    def delete(self, ref):
        self.ops.append(("delete", ref))

    def commit(self):
        for op in self.ops:
            kind = op[0]
            if kind == "create":
                op[1].create(op[2])
            elif kind == "delete":
                op[1].delete()
            elif kind == "set":
                op[1].set(op[2], merge=op[3])
            elif kind == "update":
                ref, data = op[1], dict(op[2])
                current = dict(self.store.docs.get(ref.path) or {})
                for key, value in data.items():
                    if isinstance(value, firestore.Increment):
                        data[key] = (current.get(key) or 0) + value.value
                ref.update(data)


class Db:
    def __init__(self, store):
        self.store = store

    def collection(self, name):
        return Collection(self.store, name)

    def transaction(self):
        return Tx(self.store)

    def batch(self):
        return Batch(self.store)


def retrying(fn):
    """What firestore.transactional does: run again from the start if the commit is aborted."""
    def run(tx, *args):
        for _ in range(5):
            tx = Tx(tx.store)
            try:
                result = fn(tx, *args)
                tx.commit()
                return result
            except Aborted:
                continue
        raise Aborted("gave up")
    return run


