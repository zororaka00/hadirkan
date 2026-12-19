.PHONY: up migrate-up migrate-down seed test
up:
	docker compose up -d --build
migrate-up:
	docker compose exec app python scripts/migrate.py up
migrate-down:
	docker compose exec app python scripts/migrate.py down
seed:
	docker compose exec app python scripts/seed.py
test:
	cd app && uv run pytest && uv run ruff check . && node --test tests/camera.test.mjs
