import io
import zipfile

import pytest
from PIL import Image
from starlette.applications import Starlette
from starlette.testclient import TestClient

from drive import api
from drive.core import config, db
from drive.guard import HomeOnly, is_home_address, is_home_host

app = HomeOnly(Starlette(routes=api.routes))
HOME = "http://192.168.1.20:8080"


def client(ip="192.168.1.50", base=HOME):
    return TestClient(app, base_url=base, client=(ip, 5000), follow_redirects=False)


@pytest.fixture
def phone(mom):
    c = client()
    reply = c.post("/api/login", data={"name": "mom", "password": "mompassword"})
    assert reply.status_code == 303 and reply.headers["location"] == "/"
    cookie = reply.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    return c


@pytest.mark.parametrize("ip", ["8.8.8.8", "100.64.0.1", "2607:f8b0::1", "172.32.0.1", "", "junk"])
def test_outside_addresses_are_refused(ip):
    assert not is_home_address(ip)
    assert client(ip).get("/api/logo").status_code == 403


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.2", "192.168.1.2", "::ffff:192.168.1.2", "fe80::1%eth0"])
def test_home_addresses_are_allowed(ip):
    assert is_home_address(ip)


def test_only_home_names_in_the_address_bar():
    for good in ("192.168.1.20:8080", "localhost:8080", "nas:8080", "nas.local", "[::1]:8080"):
        assert is_home_host(good)
    for bad in ("evil.com", "203.0.113.7:8080", "", "192.168.1.20.evil.com", "[2607:f8b0::1]:80", "3.4"):
        assert not is_home_host(bad)
    assert client(base="http://evil.com").get("/api/logo").status_code == 403


def test_other_sites_cannot_send_requests(phone):
    for origin in ("http://evil.com", "null", "http://192.168.1.20:9999"):
        reply = phone.post("/api/logout", headers={"origin": origin})
        assert reply.status_code == 403
    assert phone.post("/api/logout", headers={"origin": HOME}).status_code == 303


def test_everything_needs_a_sign_in(mom):
    c = client()
    for path in ("/api/file?path=Mom/one.txt", "/api/thumb?path=x", "/api/zip?path=Mom"):
        assert c.get(path).status_code == 401
    assert c.post("/api/uploads", json={}).status_code == 401
    assert c.post("/api/brand", data={"name": "x"}).status_code == 401


def test_setup_needs_the_code_from_another_device(drive):
    form = {"name": "Me", "password": "password123", "again": "password123"}
    assert client().post("/api/setup", data=form).headers["location"] == "/setup"
    assert client().post("/api/setup", data={**form, "code": api.setup_code()}).headers["location"] == "/"
    local = client("127.0.0.1", "http://localhost:8080")
    assert local.post("/api/setup", data=form).headers["location"] == "/setup"
    assert len(db.query("SELECT * FROM users")) == 1


def test_files_over_the_web(phone):
    assert phone.get("/api/file?path=Mom/one.txt").text == "Mom"
    part = phone.get("/api/file?path=Mom/one.txt", headers={"range": "bytes=1-1"})
    assert part.status_code == 206 and part.text == "o"
    assert phone.get("/api/file?path=Dad/one.txt").status_code == 404
    assert phone.get("/api/file?path=Inbox/one.txt").status_code == 403
    assert phone.get("/api/file?path=../drive.db").status_code == 404
    archive = zipfile.ZipFile(io.BytesIO(phone.get("/api/zip?path=Mom").content))
    assert archive.testzip() is None
    assert sorted(archive.namelist()) == ["Mom/one.txt", "Mom/sub/two.txt"]


@pytest.mark.parametrize("name", ["page.html", "drawing.svg", "script.js", "x.xhtml", "noext"])
def test_risky_files_only_download(phone, name):
    (config.FILES / "Mom" / name).write_text("<script>alert(1)</script>")
    reply = phone.get(f"/api/file?path=Mom/{name}")
    assert reply.headers["content-disposition"].startswith("attachment")
    assert reply.headers["x-content-type-options"] == "nosniff"


def test_upload_over_the_web(phone):
    body = {"folder": "Mom", "name": "a.bin", "size": 6, "modified": 1.5}
    job = phone.post("/api/uploads", json=body).json()
    url = f"/api/uploads/{job['id']}"
    assert phone.patch(f"{url}?offset=0", content=b"abc").json() == {"received": 3}
    wrong = phone.patch(f"{url}?offset=0", content=b"abc")
    assert wrong.status_code == 409 and wrong.json()["received"] == 3
    assert phone.get(url).json()["received"] == 3
    phone.patch(f"{url}?offset=3", content=b"def")
    assert phone.post(f"{url}/finish").status_code == 200
    assert (config.FILES / "Mom/a.bin").read_bytes() == b"abcdef"
    assert phone.post("/api/uploads", json={**body, "folder": "Christmas"}).status_code == 403
    assert phone.post("/api/uploads", json={"folder": "Mom"}).status_code == 400


def test_pictures(phone):
    Image.new("RGBA", (900, 600), (200, 30, 30, 120)).save(config.FILES / "Mom/pic.png")
    (config.FILES / "Mom/broken.jpg").write_text("not a picture")
    small = phone.get("/api/thumb?path=Mom/pic.png")
    assert max(Image.open(io.BytesIO(small.content)).size) == 480
    assert phone.get("/api/thumb?path=Mom/broken.jpg").status_code == 404


def test_branding_is_for_admins(phone, mom):
    phone.post("/api/brand", data={"name": "Hacked", "accent": "pine"})
    assert db.get_setting("name") == ""
    boss = client()
    boss.post("/api/login", data={"name": "Sam", "password": "correct horse"})
    logo = io.BytesIO()
    Image.new("RGB", (1200, 300), "navy").save(logo, "PNG")
    boss.post(
        "/api/brand",
        data={"name": "The Vault", "accent": "ink"},
        files={"logo": ("l.png", logo.getvalue(), "image/png")},
    )
    assert db.get_setting("name") == "The Vault"
    assert client().get("/api/logo").headers["content-type"] == "image/png"
    boss.post("/api/brand", data={"name": "X", "accent": "ink"}, files={"logo": ("l.png", b"junk")})
    assert db.get_setting("name") == "The Vault"
