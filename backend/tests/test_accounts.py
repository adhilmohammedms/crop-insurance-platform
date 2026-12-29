import datetime as dt

import pytest
from app.models import LoginSession, User
from app.security import client_address
from conftest import HEADERS, PASSWORD, Farmer, Person, error, make_officer, register_form
from sqlalchemy import select, update


def test_register_creates_farmer_field_and_policy(farmer):
    home = farmer.get("/home")
    assert home["farmer"]["name"] == "Test Farmer"
    assert home["farmer"]["account_number"].startswith("••••")          # never the full number
    policy = home["policies"][0]
    assert policy["sum_insured"] == 60_000 * 100 * 2 == policy["remaining"]
    assert policy["plot"]["code"] == home["plots"][0]["code"]


@pytest.mark.parametrize("change, field", [
    ({"phone": "12345"}, "phone"), ({"password": "short"}, "password"), ({"account_number": "12"}, "account_number"),
    ({"bank_code": "XYZ"}, "bank_code"), ({"name": " "}, "name"), ({"state": "Atlantis"}, "state"), ({"product_code": "NOPE"}, "product_code"),
    ({"product_code": "FLOOD-SHIELD", "plot": {"name": "a", "survey_number": "1", "crop": "cotton", "area_hectares": 1}}, "product_code"),
    ({"plot": {"name": "a", "survey_number": "1", "crop": "paddy", "area_hectares": 0}}, "area_hectares"),
])
def test_register_explains_what_is_wrong(change, field):
    answer = Person("farmer").post("/register", 422, json=register_form(**change))
    assert error(answer)["field"] == field and len(error(answer)["message"]) > 10


def test_failed_registration_leaves_no_account():
    form = register_form(plot={"name": "a", "survey_number": "1", "crop": "cotton", "area_hectares": 1})
    Person("farmer").post("/register", 422, json=form)
    Person("farmer").post("/register", 201, json={**form, "product_code": "SEASON-COVER"})


def test_phone_number_is_unique_and_written_in_any_style(farmer):
    phone = farmer.form["phone"]
    assert error(Person("farmer").post("/register", 409, json=register_form(phone=f"+91 {phone[:5]} {phone[5:]}")))["code"] == "phone_taken"
    Person("farmer").post("/login", json={"phone": f"0{phone}", "password": PASSWORD})


def test_wrong_logins_look_the_same_and_are_limited(farmer):
    visitor = Person("farmer")
    phone = farmer.form["phone"]
    bad = PASSWORD + "x"
    wrong = visitor.post("/login", 401, json={"phone": phone, "password": bad})
    assert wrong == visitor.post("/login", 401, json={"phone": "5550000001", "password": bad})
    for _ in range(4):
        visitor.post("/login", 401, json={"phone": phone, "password": bad})
    visitor.post("/login", 429, json={"phone": phone, "password": PASSWORD})        # even the right one has to wait
    farmer.get("/me")                                                               # who is logged in stays logged in


def test_passwords_and_sessions_are_not_stored_readable(farmer, db):
    user = db.scalar(select(User).where(User.login == farmer.form["phone"]))
    assert user.password_hash.startswith("$argon2id$") and PASSWORD not in user.password_hash
    cookie = farmer.http.cookies["farmer_session"]
    assert db.scalar(select(LoginSession).where(LoginSession.token_hash == cookie)) is None


def test_cookie_is_protected():
    visitor = Person("farmer")
    form = register_form()
    visitor.post("/register", 201, json=form)
    header = visitor.call("POST", "/login", None, json={"phone": form["phone"], "password": PASSWORD}, headers={"x-forwarded-proto": "https"})
    raw = visitor.http.post("/api/farmer/login", json={"phone": form["phone"], "password": PASSWORD}, headers={"x-forwarded-proto": "https"}).headers["set-cookie"].lower()
    assert header and all(part in raw for part in ("httponly", "samesite=lax", "secure", "path=/api/farmer"))


def test_logout_and_expired_login(farmer, db):
    other = Person("farmer")
    other.post("/login", json={"phone": farmer.form["phone"], "password": PASSWORD})
    old_cookie = other.http.cookies["farmer_session"]
    other.post("/logout", 204)
    other.http.cookies.set("farmer_session", old_cookie)
    assert error(other.get("/me", 401))["code"] == "login_needed"                   # the old cookie is dead, not just forgotten
    db.execute(update(LoginSession).values(expires_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=1))
               .where(LoginSession.user_id == select(User.id).where(User.login == farmer.form["phone"]).scalar_subquery()))
    db.commit()
    assert error(farmer.get("/home", 401))["code"] == "login_needed"


def test_roles_are_checked_on_the_server(farmer, officer):
    farmer.area, officer.area = "officer", "farmer"
    for path in ("/me", "/overview", "/claims"):
        farmer.get(path, 401)
    officer.get("/home", 401)
    farmer.http.cookies.set("officer_session", farmer.http.cookies["farmer_session"])
    farmer.get("/me", 401)                                                          # a farmer's token is no officer's token


def test_officers_cannot_register_and_disabled_ones_cannot_enter(officer, db):
    officer.post("/register", 404, json={})
    db.execute(update(User).where(User.login == officer.login).values(active=False))
    db.commit()
    officer.get("/me", 401)
    officer.post("/login", 401, json={"officer_id": officer.login, "password": PASSWORD})


def test_requests_from_other_websites_are_refused(farmer):
    farmer.http.headers.pop("x-crop-app")
    assert farmer.post("/logout", 403)["error"]["code"] == "bad_request"
    farmer.http.headers.update(HEADERS)
    farmer.get("/me")


def test_more_fields_and_policies(farmer):
    plot = farmer.post("/plots", 201, json={"name": "Hill field", "survey_number": "9", "crop": "cotton", "area_hectares": 0.5})
    assert error(farmer.post("/policies", 422, json={"plot_id": plot["id"], "product_code": "FLOOD-SHIELD"}))["code"] == "crop_not_covered"
    policy = farmer.post("/policies", 201, json={"plot_id": plot["id"], "product_code": "SEASON-COVER"})
    assert policy["sum_insured"] == 45_000 * 100 // 2
    assert error(farmer.post("/policies", 409, json={"plot_id": plot["id"], "product_code": "SEASON-COVER"}))["code"] == "policy_exists"
    stranger = Farmer()
    stranger.post("/policies", 422, json={"plot_id": plot["id"], "product_code": "TOTAL-CARE"})


def test_address_comes_from_the_gateway_only():
    class Fake:
        headers, client = {"x-real-ip": "10.1.1.1", "x-forwarded-for": "6.6.6.6"}, None
    assert client_address(Fake()) == "10.1.1.1"


def test_two_officers_are_separate():
    a, b = make_officer("A"), make_officer("B")
    a.post("/logout", 204)
    b.get("/me")


def test_somebody_elses_wrong_passwords_do_not_lock_a_person_out(farmer, db):
    phone = farmer.form["phone"]
    farmer.post("/login", json={"phone": phone, "password": PASSWORD}, headers={"x-real-ip": "10.0.0.1"})
    for n in range(20):                                                             # an attacker with many addresses
        farmer.post("/login", 401, json={"phone": phone, "password": PASSWORD[::-1]}, headers={"x-real-ip": f"10.9.0.{n}"})
    farmer.post("/login", 429, json={"phone": phone, "password": PASSWORD}, headers={"x-real-ip": "10.9.1.1"})
    farmer.post("/login", json={"phone": phone, "password": PASSWORD}, headers={"x-real-ip": "10.0.0.1"})       # their own phone still works


def test_adding_the_same_field_twice_by_accident(farmer):
    form = {"name": "Hill field", "survey_number": "9", "crop": "cotton", "area_hectares": 0.5}
    first = farmer.post("/plots", 201, json=form)
    assert farmer.post("/plots", 201, json=form)["code"] == first["code"]
    assert farmer.post("/plots", 201, json={**form, "survey_number": "10"})["code"] != first["code"]
