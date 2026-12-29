"""Unit tests for separated roles/permissions, admin staff invites, and user access management."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import flask
import pytest
from werkzeug.test import EnvironBuilder

import main
from admin import access
from core.enums import Collection, Permission, UserRole, is_staff_claims
from core.errors import AdminError, SignupError
from users import staff_invites
from utils.datetime_utils import utc_now


class _FakeSnap:
    def __init__(self, data: dict | None):
        self._data = data
        self.exists = data is not None

    def to_dict(self):
        return dict(self._data) if self._data is not None else None


class _FakeDocRef:
    def __init__(self, store: dict[str, dict], path: str):
        self._store = store
        self._path = path

    def get(self):
        return _FakeSnap(self._store.get(self._path))

    def set(self, data: dict, merge: bool = False):
        if merge and self._path in self._store:
            self._store[self._path] = {**self._store[self._path], **data}
        else:
            self._store[self._path] = dict(data)

    def update(self, data: dict):
        if self._path not in self._store:
            raise KeyError(self._path)
        self._store[self._path].update(data)


class _FakeCollection:
    def __init__(self, store: dict[str, dict], name: str):
        self._store = store
        self._name = name

    def document(self, doc_id: str):
        return _FakeDocRef(self._store, f"{self._name}/{doc_id}")


class FakeFirestore:
    def __init__(self):
        self.docs: dict[str, dict] = {}

    def collection(self, name: str):
        return _FakeCollection(self.docs, name)


class _FakeAuthUser:
    def __init__(self, uid: str, email: str, display_name: str = "", custom_claims: dict | None = None):
        self.uid = uid
        self.email = email
        self.display_name = display_name
        self.custom_claims = custom_claims or {}
        self.disabled = False
        self.user_metadata = SimpleNamespace(creation_timestamp=1700000000000)


class _EmailExistsError(Exception):
    pass


class _UserNotFoundError(Exception):
    pass


def test_is_staff_claims_accepts_roles_or_granular_permissions():
    assert is_staff_claims(None) is False
    assert is_staff_claims({}) is False
    assert is_staff_claims({"admin": True}) is True
    assert is_staff_claims({"roomService": True}) is True
    assert is_staff_claims({"permissions": [Permission.BOOKINGS_MANAGE.value]}) is True
    assert is_staff_claims({"permissions": []}) is False


def test_issue_and_redeem_staff_invite_sets_role_and_permissions_separately(monkeypatch):
    db = FakeFirestore()
    monkeypatch.setattr(staff_invites.auth, "UserNotFoundError", _UserNotFoundError, raising=False)
    monkeypatch.setattr(staff_invites.auth, "EmailAlreadyExistsError", _EmailExistsError, raising=False)
    monkeypatch.setattr(staff_invites.auth, "get_user_by_email", lambda _e: (_ for _ in ()).throw(_UserNotFoundError()))

    created_users = {}
    claims_set = {}

    def fake_create_user(email: str, password: str, display_name: str):
        u = _FakeAuthUser("uid-rms-1", email, display_name)
        created_users[u.uid] = u
        return u

    def fake_set_claims(uid: str, claims: dict | None):
        claims_set[uid] = claims

    monkeypatch.setattr(staff_invites.auth, "create_user", fake_create_user)
    monkeypatch.setattr(staff_invites.auth, "set_custom_user_claims", fake_set_claims)
    monkeypatch.setattr(staff_invites, "_send_invite_email", lambda *_a, **_kw: True)

    res = staff_invites.issue_staff_invite(
        db,
        email="NewStaff@ThambiliBay.example",
        roles=[UserRole.ROOM_SERVICE.value],
        permissions=[Permission.DINING_MANAGE.value],
        actor_uid="admin-1",
        actor_email="admin@thambilibay.example",
    )

    assert res["email"] == "newstaff@thambilibay.example"
    assert res["roles"] == ["roomService"]
    assert res["permissions"] == ["dining.manage"]
    assert res["emailSent"] is True
    assert "?staffInvite=" in res["inviteUrl"]

    token = res["inviteUrl"].split("staffInvite=")[1].split("&")[0]

    # Wrong email is rejected
    with pytest.raises(SignupError) as wrong_email:
        staff_invites.redeem_staff_invite(
            db,
            token,
            {"name": "Nimal", "phone": "", "email": "other@thambilibay.example", "password": "Password123"},
        )
    assert wrong_email.value.status == 400
    # Whoever holds only the token must not learn which address it was issued for.
    assert "newstaff@thambilibay.example" not in wrong_email.value.message

    # Valid email redeems and sets separate role + permission claims
    redeemed = staff_invites.redeem_staff_invite(
        db,
        token,
        {"name": "Nimal Perera", "phone": "", "email": "newstaff@thambilibay.example", "password": "Password123"},
    )
    assert redeemed == {"uid": "uid-rms-1", "roles": ["roomService"], "permissions": ["dining.manage"]}
    assert claims_set["uid-rms-1"] == {"roomService": True, "permissions": ["dining.manage"]}
    assert db.docs[f"{Collection.USERS}/uid-rms-1"]["roles"] == ["roomService"]
    assert db.docs[f"{Collection.USERS}/uid-rms-1"]["permissions"] == ["dining.manage"]

    # Re-using the same token is rejected
    with pytest.raises(SignupError) as reused:
        staff_invites.redeem_staff_invite(
            db,
            token,
            {"name": "Nimal Perera", "phone": "", "email": "newstaff@thambilibay.example", "password": "Password123"},
        )
    assert reused.value.status == 410


def test_revoked_and_expired_staff_invites_cannot_be_redeemed(monkeypatch):
    db = FakeFirestore()
    monkeypatch.setattr(staff_invites.auth, "UserNotFoundError", _UserNotFoundError, raising=False)
    monkeypatch.setattr(staff_invites.auth, "get_user_by_email", lambda _e: (_ for _ in ()).throw(_UserNotFoundError()))
    monkeypatch.setattr(staff_invites, "_send_invite_email", lambda *_a, **_kw: False)

    res = staff_invites.issue_staff_invite(
        db,
        email="kitchen@thambilibay.example",
        roles=[UserRole.RESTAURANT.value],
        permissions=[],
        actor_uid="admin-1",
    )
    token = res["inviteUrl"].split("staffInvite=")[1].split("&")[0]
    access.revoke_invite(db, {"inviteId": res["inviteId"]})

    with pytest.raises(SignupError) as revoked:
        staff_invites.redeem_staff_invite(
            db,
            token,
            {"name": "Chef", "phone": "", "email": "kitchen@thambilibay.example", "password": "Password123"},
        )
    assert revoked.value.status == 410

    # Expired check
    res2 = staff_invites.issue_staff_invite(
        db,
        email="expired@thambilibay.example",
        roles=[UserRole.ADMIN.value],
        permissions=[],
        actor_uid="admin-1",
    )
    db.docs[f"{Collection.STAFF_INVITES}/{res2['inviteId']}"]["expireAt"] = utc_now() - timedelta(minutes=1)
    token2 = res2["inviteUrl"].split("staffInvite=")[1].split("&")[0]
    with pytest.raises(SignupError) as expired:
        staff_invites.redeem_staff_invite(
            db,
            token2,
            {"name": "Late", "phone": "", "email": "expired@thambilibay.example", "password": "Password123"},
        )
    assert expired.value.status == 410


def test_update_user_access_separates_roles_and_permissions_and_blocks_self_lockout(monkeypatch):
    db = FakeFirestore()
    users_by_uid = {
        "admin-1": _FakeAuthUser("admin-1", "admin@thambilibay.example", "Admin", {"admin": True}),
        "staff-2": _FakeAuthUser("staff-2", "staff2@thambilibay.example", "Staff Two", {"roomService": True}),
    }
    revoked_uids = []

    monkeypatch.setattr(access.auth, "UserNotFoundError", _UserNotFoundError, raising=False)
    monkeypatch.setattr(access.auth, "get_user", lambda uid: users_by_uid[uid])
    monkeypatch.setattr(
        access.auth,
        "set_custom_user_claims",
        lambda uid, claims: setattr(users_by_uid[uid], "custom_claims", claims or {}),
    )
    monkeypatch.setattr(access.auth, "revoke_refresh_tokens", lambda uid: revoked_uids.append(uid))

    # Self-lockout guard
    with pytest.raises(AdminError) as self_err:
        access.update_user_access(db, {"uid": "admin-1", "roles": [], "permissions": []}, actor_uid="admin-1", actor_is_admin=True)
    assert self_err.value.status == 400

    # Granting separate permissions without changing role
    updated = access.update_user_access(
        db,
        {
            "uid": "staff-2",
            "roles": [UserRole.ROOM_SERVICE.value],
            "permissions": [Permission.BOOKINGS_MANAGE.value, Permission.ROOMS_MANAGE.value],
        },
        actor_uid="admin-1",
        actor_is_admin=True,
    )
    assert updated["roles"] == ["roomService"]
    assert updated["permissions"] == ["bookings.manage", "rooms.manage"]
    assert users_by_uid["staff-2"].custom_claims == {
        "roomService": True,
        "permissions": ["bookings.manage", "rooms.manage"],
    }
    assert "staff-2" in revoked_uids
    assert db.docs[f"{Collection.USERS}/staff-2"]["permissions"] == ["bookings.manage", "rooms.manage"]


ADMIN = {"uid": "admin-1", "admin": True}
ACCESS_MANAGER = {"uid": "manager-1", "permissions": ["access.manage"]}


@pytest.fixture
def access_api(monkeypatch):
    """Calls the real access endpoints as a given signed-in user, with Firebase Auth and Firestore faked."""
    db = FakeFirestore()
    users = {
        "admin-1": _FakeAuthUser("admin-1", "admin@thambilibay.example", custom_claims={"admin": True}),
        "admin-2": _FakeAuthUser("admin-2", "admin2@thambilibay.example", custom_claims={"admin": True}),
        "manager-1": _FakeAuthUser("manager-1", "manager@thambilibay.example", custom_claims={"permissions": ["access.manage"]}),
        "staff-2": _FakeAuthUser("staff-2", "staff2@thambilibay.example", custom_claims={"roomService": True}),
    }

    def no_such_email(_email):
        raise _UserNotFoundError()

    monkeypatch.setattr(access.auth, "UserNotFoundError", _UserNotFoundError, raising=False)
    monkeypatch.setattr(access.auth, "get_user", lambda uid: users[uid])
    monkeypatch.setattr(access.auth, "get_user_by_email", no_such_email)
    monkeypatch.setattr(access.auth, "set_custom_user_claims", lambda uid, claims: setattr(users[uid], "custom_claims", claims or {}))
    monkeypatch.setattr(access.auth, "revoke_refresh_tokens", lambda _uid: None)
    monkeypatch.setattr(staff_invites, "_send_invite_email", lambda *_a, **_kw: True)

    def call(name: str, actor: dict, body: dict) -> int:
        environ = EnvironBuilder(method="POST", json=body, headers={"Authorization": "Bearer good"}).get_environ()
        with (
            patch("core.http.auth.verify_id_token", return_value=actor),
            patch("admin.endpoints.firestore.client", return_value=db),
            flask.Flask(__name__).request_context(environ),
        ):
            return getattr(main, name)(flask.request).status_code

    return SimpleNamespace(call=call, claims=lambda uid: users[uid].custom_claims, docs=db.docs)


@pytest.mark.parametrize("target", ["manager-1", "staff-2"])
def test_access_manager_cannot_grant_the_admin_role(access_api, target):
    before = access_api.claims(target)
    body = {"uid": target, "roles": ["admin"], "permissions": ["access.manage"]}
    assert access_api.call("admin_update_user_access", ACCESS_MANAGER, body) == 403
    assert access_api.claims(target) == before
    assert access_api.docs == {}


def test_access_manager_cannot_remove_the_admin_role(access_api):
    body = {"uid": "admin-2", "roles": [], "permissions": []}
    assert access_api.call("admin_update_user_access", ACCESS_MANAGER, body) == 403
    assert access_api.claims("admin-2") == {"admin": True}


def test_access_manager_cannot_invite_an_admin(access_api):
    body = {"email": "new@thambilibay.example", "roles": ["admin"], "permissions": []}
    assert access_api.call("admin_invite_staff", ACCESS_MANAGER, body) == 403
    assert access_api.docs == {}


def test_access_manager_can_still_manage_other_staff(access_api):
    body = {"uid": "staff-2", "roles": ["restaurant"], "permissions": []}
    assert access_api.call("admin_update_user_access", ACCESS_MANAGER, body) == 200
    assert access_api.claims("staff-2") == {"restaurant": True}
    invite = {"email": "new@thambilibay.example", "roles": ["restaurant"], "permissions": []}
    assert access_api.call("admin_invite_staff", ACCESS_MANAGER, invite) == 200


def test_admin_can_grant_remove_and_invite_admins(access_api):
    grant = {"uid": "staff-2", "roles": ["admin"], "permissions": []}
    assert access_api.call("admin_update_user_access", ADMIN, grant) == 200
    assert access_api.claims("staff-2") == {"admin": True}
    assert access_api.call("admin_update_user_access", ADMIN, {**grant, "uid": "admin-2", "roles": []}) == 200
    assert access_api.claims("admin-2") == {}
    invite = {"email": "new@thambilibay.example", "roles": ["admin"], "permissions": []}
    assert access_api.call("admin_invite_staff", ADMIN, invite) == 200


def test_staff_are_listed_even_behind_hundreds_of_guest_accounts(monkeypatch):
    guests = [_FakeAuthUser(f"g{n}", f"guest{n:03}@example.com") for n in range(300)]
    cleaner = _FakeAuthUser("s1", "zoe@example.com", custom_claims={"roomService": True})
    everyone = guests + [cleaner]
    page = SimpleNamespace(users=everyone[:200], iterate_all=lambda: iter(everyone))
    monkeypatch.setattr(access.auth, "list_users", lambda **_kwargs: page)
    listed = access.list_access(MagicMock())["users"]
    assert listed[0]["uid"] == "s1"
    assert len(listed) == access.MAX_USERS_LIST
