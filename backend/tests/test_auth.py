from app import auth
from app.config import Settings


def allowed(host, peer, origin=None, **settings):
    s = Settings(**settings)
    ok = auth.host_allowed(auth.hostname(host), auth.ip_or_none(peer), s)
    if origin is not None:
        ok = ok and auth.host_allowed(auth.hostname(origin.split("://", 1)[-1]), auth.ip_or_none(peer), s)
    return ok


def test_loopback_names_only_from_loopback_peers():
    assert allowed("localhost:8080", "127.0.0.1")
    assert allowed("[::1]:8080", "::1")
    assert not allowed("localhost:8080", "192.168.1.5")  # an off-host peer can't claim to be local
    assert allowed("localhost:8080", "172.20.0.1", trusted_proxies="172.20.0.1/32")  # the Docker gateway
    assert not allowed("localhost:8080", "172.20.0.2", trusted_proxies="172.20.0.1/32")


def test_dns_rebinding_name_refused():
    assert not allowed("evil.example:8080", "127.0.0.1")
    assert allowed("prherd.example.com", "203.0.113.9", allowed_hosts="prherd.example.com")


def test_private_lan_needs_the_switch_and_a_private_peer():
    assert not allowed("192.168.1.20:8080", "192.168.1.5")
    assert allowed("192.168.1.20:8080", "192.168.1.5", allow_private_lan=True)
    assert not allowed("192.168.1.20:8080", "8.8.4.4", allow_private_lan=True)
    assert not allowed("8.8.8.8", "192.168.1.5", allow_private_lan=True)


def test_enforcement():
    assert not auth.enforced(Settings())
    assert auth.enforced(Settings(allow_private_lan=True))
    assert auth.enforced(Settings(allowed_hosts="x.example"))
    assert auth.enforced(Settings(auth="always"))
    assert not auth.enforced(Settings(auth="off", allow_private_lan=True))


def test_host_guard_and_frame_headers(make_client):
    with make_client() as c:
        r = c.get("/api/health")
        assert r.status_code == 200 and r.headers["x-frame-options"] == "DENY"
        assert c.get("/api/health", headers={"host": "evil.example"}).status_code == 403
        assert c.get("/api/health", headers={"origin": "https://evil.example"}).status_code == 403
        assert c.get("/api/health", headers={"origin": "null"}).status_code == 403
        assert c.get("/api/health", headers={"origin": "http://127.0.0.1:8080"}).status_code == 200


def test_token_minted_once_printed_and_required(make_client, capsys):
    with make_client(auth="always") as c:
        token = capsys.readouterr().out.split("shown this once: ")[1].split()[0]
        assert c.get("/api/auth/status").json() == {"required": True, "ok": False}
        assert c.get("/api/state").status_code == 401
        assert c.post("/api/poll").status_code == 401
        good = {"authorization": f"Bearer {token}"}
        assert c.get("/api/auth/status", headers=good).json()["ok"]
        assert c.get("/api/state", headers=good).status_code == 200
        assert c.get("/api/state", headers={"authorization": "Bearer prh_wrong"}).status_code == 401
    with make_client(auth="always"):  # a restart doesn't mint or print another
        assert "shown this once" not in capsys.readouterr().out


def test_break_glass_token(make_client, capsys):
    with make_client(auth="always", admin_token="s3cret") as c:
        assert "shown this once" not in capsys.readouterr().out
        assert c.get("/api/state", headers={"authorization": "Bearer s3cret"}).status_code == 200
