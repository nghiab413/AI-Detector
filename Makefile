.PHONY: up down test lint migrate seed-dev certs secrets check-nginx gitleaks

up:
	docker compose up -d --build

down:
	docker compose down

certs:
	bash scripts/gen-dev-certs.sh

secrets:
	bash scripts/init-dev-secrets.sh

test:
	docker compose exec -T -e COVERAGE_FILE=/tmp/.coverage -e RUN_DB_INTEGRATION=1 backend pytest -o cache_dir=/tmp/.pytest_cache --cov-fail-under=85
	docker run --rm -v "$(CURDIR)/frontend:/app" -v aidetector_fe_node_modules:/app/node_modules -w /app node:22-alpine sh -c "npm ci --no-audit --no-fund && npm run test && npm run build && npm run check:bundle"

lint:
	docker compose exec -T -e RUFF_CACHE_DIR=/tmp/.ruff_cache backend ruff check app tests alembic
	docker compose exec -T -e RUFF_CACHE_DIR=/tmp/.ruff_cache backend ruff format --check app tests alembic
	docker compose exec -T backend mypy --strict --cache-dir=/dev/null app tests
	docker compose exec -T backend bandit -r app -ll
	docker run --rm -v "$(CURDIR)/frontend:/app" -v aidetector_fe_node_modules:/app/node_modules -w /app node:22-alpine sh -c "npm ci --no-audit --no-fund && npm run lint && npm run typecheck"

check-nginx:
	bash scripts/check-nginx.sh

gitleaks:
	docker run --rm -v "$(CURDIR):/repo" zricethezav/gitleaks:latest detect --source=/repo --config=/repo/.gitleaks.toml --no-git --verbose

migrate:
	docker compose exec -T backend alembic upgrade head

seed-dev:
	@echo "Dev seed script will be enabled in Phase 3."
