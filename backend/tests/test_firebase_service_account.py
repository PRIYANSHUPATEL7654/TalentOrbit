import json

import pytest

from app.firebase_auth import parse_service_account_json

KEY = {"type": "service_account", "project_id": "demo", "client_email": "x@demo.iam.gserviceaccount.com"}
RAW = json.dumps(KEY, indent=2)


@pytest.mark.parametrize("pasted", [
    RAW,
    "  \n" + RAW + "\n  ",
    "\ufeff" + RAW,
    '"' + RAW + '"',
    "'" + RAW + "'",
    "FIREBASE_SERVICE_ACCOUNT_JSON=" + RAW,
])
def test_common_paste_variants_are_accepted(pasted):
    assert parse_service_account_json(pasted)["project_id"] == "demo"


@pytest.mark.parametrize("pasted, hint", [
    (r"C:\keys\firebase.json", "file path"),
    ("backend/secrets/key.json", "letter or digit"),
    ("{not json", "starting with '{'"),
])
def test_bad_values_are_described_without_their_contents(pasted, hint):
    with pytest.raises(RuntimeError) as error:
        parse_service_account_json(pasted)
    assert hint in str(error.value)
    assert "secrets" not in str(error.value) and "keys" not in str(error.value)


def test_json_that_is_not_a_service_account_is_rejected():
    with pytest.raises(RuntimeError, match="not a service-account key"):
        parse_service_account_json('{"type": "authorized_user"}')
