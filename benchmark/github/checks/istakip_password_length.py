import os, sys

sys.path.insert(0, os.path.dirname(__file__))
from unittest.mock import MagicMock

from _helpers import functions_of


def add(password: str):
    """(status, answer, whether something was saved) for a new user with this password."""
    request, db = MagicMock(), MagicMock()
    session = db.get_session.return_value.__enter__.return_value
    session.scalars.return_value.first.return_value = None  # the name is free
    request.get_json.return_value = {"username": "ayse", "password": password, "fullname": "Ayşe"}
    request.json = request.get_json.return_value
    space = functions_of("web/app.py", request=request, db_manager=db, jsonify=lambda d: d)
    answer = space["api_users_add"]()
    body, status = answer if isinstance(answer, tuple) else (answer, 200)
    return status, body, session.add.called


for short in ("1", "1234567"):
    status, body, saved = add(short)
    assert status == 400 and not body.get("success") and not saved, (short, status, body)
for fine in ("12345678", "123456789"):
    status, body, saved = add(fine)
    assert status == 200 and body["success"] and saved, (fine, status, body)
