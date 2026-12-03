import pytest

from app import create_app


@pytest.fixture
def app(tmp_path):
    from app import wikidata
    wikidata._cache._data.clear()  # module-wide cache: start each test empty
    app = create_app("testing", instance_path=str(tmp_path))
    app.config["WIKIMEDIA_OAUTH"] = {**app.config["WIKIMEDIA_OAUTH"],
                                     "client_id": "cid", "client_secret": "csecret",
                                     "callback_url": "http://localhost/oauth_callback"}
    return app


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def login_as(app, client):
    """login_as("Name", admin=False) -> User: a logged-in session for a user."""
    from app.extensions import db
    from app.models import User

    def login(username="Tester", admin=False):
        with app.app_context():
            user = User.query.filter_by(username=username).first() or User(username=username)
            user.is_admin = admin
            db.session.add(user)
            db.session.commit()
            user_id = user.id
        with client.session_transaction() as s:
            s["wm_token"] = {"access_token": "AT", "refresh_token": "RT", "expires_at": 9e12}
            s["user_id"] = user_id
        return user_id
    return login


PD_PHOTO = {
    "unique_id": "021018179726", "identifier": "JvmKDAM00787", "owner": "S-JVM",
    "type": "Photograph", "title": 'Bogserbåten "Simson".', "producer": None,
    "description": None, "motif": {"description": None},
    "history": {"description": None, "events": [
        {"eventType": "Fotografering", "relatedPersons": [],
         "relatedPlaces": [], "timespan": {"fromYear": 1966, "toYear": 1966}}]},
    "images": [{"mediaId": "0231yxCPjBKh", "photographer": None, "licenses": []}],
    "licenses": [{"code": "pdm", "system": "CC"}],
    "partOfCollection": {"owner": {"identifier": "S-JVM", "name": "Järnvägsmuseet"},
                         "name": "Järnvägsmuseets foton"},
}

NC_THING = {
    "unique_id": "011023290718", "identifier": "NFL.25695", "owner": "XYZ",
    "type": "Thing", "title": "Limklemme | test", "producer": "Hansen, Ola",
    "images": [{"mediaId": "03VUqymD2h", "photographer": "Harriss, Haakon Michael",
                "licenses": []},
               {"mediaId": "03VUqymD2i", "photographer": None, "licenses": []}],
    "licenses": [{"code": "by-nc", "system": "CC"}],
    "partOfCollection": {"owner": {"identifier": "XYZ", "name": "Some Museum"}, "name": "XYZ"},
}
