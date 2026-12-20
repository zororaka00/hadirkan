.PHONY: up setup migrate-up migrate-down seed test
up:
	docker compose up -d --build
setup: up
	$(MAKE) migrate-up
	@echo "Open the configured PUBLIC_ORIGIN in your browser to finish setup."
migrate-up:
	docker compose exec app python scripts/migrate.py up
migrate-down:
	docker compose exec app python scripts/migrate.py down
seed:
	docker compose exec app python scripts/seed.py
test:
	cd app && uv run pytest && uv run ruff check . && node --test tests/camera.test.mjs tests/auth.test.mjs tests/ui.test.mjs
