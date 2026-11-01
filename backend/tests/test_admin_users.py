
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import dependencies
from app.database import get_db
from app.main import app


class FakeDB:
    """In-memory database substitute for endpoint tests."""

    def __init__(self, users):
        self.users = {user.id: user for user in users}
        self.committed = False

    def get(self, model, user_id):
        return self.users.get(user_id)

    def scalars(self, query):
        hr_users = [
            user for user in self.users.values()
            if user.role == "hr"
        ]
        hr_users.sort(
            key=lambda user: user.created_at,
            reverse=True,
        )
        return SimpleNamespace(all=lambda: hr_users)

    def commit(self):
        self.committed = True

    def refresh(self, user):
        pass


def make_user(
    user_id,
    email,
    role="hr",
    is_active=False,
):
    from datetime import datetime, timezone

    return SimpleNamespace(
        id=user_id,
        firebase_uid=f"test-uid-{user_id}",
        email=email,
        full_name=f"Test User {user_id}",
        role=role,
        is_active=is_active,
        created_at=datetime.now(timezone.utc),
    )


@pytest.fixture
def setup_api():
    admin = make_user(
        1, "admin@example.com", "admin", True
    )
    pending_hr = make_user(
        2, "pending@example.com", "hr", False
    )
    active_hr = make_user(
        3, "active@example.com", "hr", True
    )

    db = FakeDB([admin, pending_hr, active_hr])
    client = TestClient(app)

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db

    def set_current_user(user):
        def override_current_user():
            if isinstance(user, Exception):
                raise user
            return user

        app.dependency_overrides[
            dependencies.get_current_user
        ] = override_current_user

    yield client, db, admin, pending_hr, active_hr, set_current_user

    app.dependency_overrides.clear()


def test_admin_routes_reject_unauthenticated_requests(setup_api):
    client, _, _, _, _, set_user = setup_api

    set_user(
        HTTPException(
            status_code=401,
            detail="Authentication required",
        )
    )

    response = client.get("/api/v1/admin/users")

    assert response.status_code == 401


def test_hr_user_cannot_access_admin_routes(setup_api):
    client, _, _, _, active_hr, set_user = setup_api
    set_user(active_hr)

    response = client.get("/api/v1/admin/users")

    assert response.status_code == 403


def test_admin_can_list_hr_users(setup_api):
    client, _, admin, _, _, set_user = setup_api
    set_user(admin)

    response = client.get("/api/v1/admin/users")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    assert all(user["role"] == "hr" for user in data)
    assert all("firebase_uid" not in user for user in data)


def test_admin_can_approve_pending_hr_user(setup_api):
    client, db, admin, pending_hr, _, set_user = setup_api
    set_user(admin)

    response = client.patch(
        f"/api/v1/admin/users/{pending_hr.id}/approve"
    )

    assert response.status_code == 200
    assert pending_hr.is_active is True
    assert db.committed is True


def test_admin_can_deactivate_hr_user(setup_api):
    client, db, admin, _, active_hr, set_user = setup_api
    set_user(admin)

    response = client.patch(
        f"/api/v1/admin/users/{active_hr.id}/deactivate"
    )

    assert response.status_code == 200
    assert active_hr.is_active is False
    assert db.committed is True


@pytest.mark.parametrize(
    "action",
    ["approve", "deactivate"],
)
def test_missing_user_returns_404(setup_api, action):
    client, _, admin, _, _, set_user = setup_api
    set_user(admin)

    response = client.patch(
        f"/api/v1/admin/users/999/{action}"
    )

    assert response.status_code == 404


@pytest.mark.parametrize(
    "action",
    ["approve", "deactivate"],
)
def test_admin_account_cannot_be_changed_by_hr_routes(
    setup_api, action
):
    client, db, admin, _, _, set_user = setup_api
    set_user(admin)

    response = client.patch(
        f"/api/v1/admin/users/{admin.id}/{action}"
    )

    assert response.status_code == 409
    assert admin.role == "admin"
    assert admin.is_active is True
    assert db.committed is False


def test_admin_cannot_deactivate_themselves(setup_api):
    client, db, admin, _, _, set_user = setup_api
    set_user(admin)

    response = client.patch(
        f"/api/v1/admin/users/{admin.id}/deactivate"
    )

    assert response.status_code == 409
    assert admin.is_active is True
    assert db.committed is False
