.PHONY: up down test lint migrate seed-dev certs secrets check-nginx gitleaks backup-restore e2e release-check

up:
	docker compose up -d --build

down:
	docker compose down

certs:
	bash scripts/gen-dev-certs.sh

secrets:
	bash scripts/init-dev-secrets.sh

test:
	docker compose exec -T -e COVERAGE_FILE=/tmp/.coverage -e RUN_DB_INTEGRATION=1 -e EDGE_HTTPS_URL=https://nginx:8443 -e EDGE_HTTP_URL=http://nginx:8080 backend pytest -o cache_dir=/tmp/.pytest_cache --cov-fail-under=85
	docker run --rm -v "$(CURDIR)/frontend:/app" -v aidetector_fe_node_modules:/app/node_modules -w /app node:22-alpine sh -c "npm ci --no-audit --no-fund && npm run test && npm run build && npm run check:bundle"

lint:
	docker compose exec -T -e RUFF_CACHE_DIR=/tmp/.ruff_cache backend ruff check app tests alembic
	docker compose exec -T -e RUFF_CACHE_DIR=/tmp/.ruff_cache backend ruff format --check app tests alembic
	docker compose exec -T backend mypy --strict --cache-dir=/dev/null app tests
	docker compose exec -T backend lint-imports --cache-dir=/tmp/.import_linter_cache
	docker compose exec -T backend pytest -o cache_dir=/tmp/.pytest_cache --no-cov tests/architecture
	docker compose exec -T backend bandit -r app -ll
	docker run --rm -v "$(CURDIR)/frontend:/app" -v aidetector_fe_node_modules:/app/node_modules -w /app node:22-alpine sh -c "npm ci --no-audit --no-fund && npm run lint && npm run typecheck && npm run i18n:check"

check-nginx:
	bash scripts/check-nginx.sh

gitleaks:
	docker run --rm -v "$(CURDIR):/repo" zricethezav/gitleaks:latest detect --source=/repo --config=/repo/.gitleaks.toml

backup-restore:
	bash scripts/backup-restore.sh

e2e:
	docker run --rm --ipc=host --network aidetector_edge -v "$(CURDIR)/frontend:/app" -v aidetector_fe_node_modules:/app/node_modules -w /app mcr.microsoft.com/playwright:v1.65.1-noble node scripts/run-e2e-docker.mjs

release-check: lint test gitleaks check-nginx backup-restore e2e
	docker run --rm -v "$(CURDIR)/frontend:/app" -v aidetector_fe_node_modules:/app/node_modules -w /app node:22-alpine sh -c "npm audit --omit=dev --audit-level=high"
	@echo "[OK] Full AIDetector release-check passed!"

migrate:
	docker compose exec -T backend alembic upgrade head

seed-dev:
	@echo "Use POST /api/v1/auth/register in dev to create local test accounts safely."
