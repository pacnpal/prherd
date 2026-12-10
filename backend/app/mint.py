"""Mint another sign-in token, for when the first is lost: docker exec -u 10001 prherd python -m app.mint

Run it as the user that owns /data (10001, or your PUID), so SQLite never makes a file the server can't write."""

from app import auth, db

if __name__ == "__main__":
    with db.session() as s:
        print(auth.mint(s, "recovery"))
