.PHONY: dev-backend dev-frontend build test lock docker

# The web version's backend, reloading on change (http://127.0.0.1:8080).
dev-backend:
	cd backend && uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8080

# The SvelteKit dev server (http://localhost:5173), which sends /api to :8080.
dev-frontend:
	cd frontend && npm run dev

# Build the SPA into frontend/build, which the backend serves.
build:
	cd frontend && npm ci && npm run build

# Every test: the desktop app's, the backend's and the frontend's.
test:
	python3 -m unittest -q test_prherd
	cd backend && uv run pytest -q
	cd frontend && npm test

# Refresh the backend's lockfile.
lock:
	cd backend && uv lock

# Build and run the web version in Docker.
docker:
	docker compose up --build
