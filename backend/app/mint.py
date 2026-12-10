"""Mint another sign-in token, for when the first is lost: docker exec prherd python -m app.mint"""

from app import auth, db

if __name__ == "__main__":
    with db.session() as s:
        print(auth.mint(s, "recovery"))
