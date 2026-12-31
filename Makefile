PY := ./.venv/bin/python
E2E := docker compose -p golaiet-e2e -f docker-compose.yml -f docker-compose.e2e.yml
E2E_PASSWORD := a-test-value-of-the-e2e-stack

.PHONY: up stack stack-without-scheduler deploy logs down migrate run door scheduler dashboard-dev check test test-dashboard smoke e2e superuser shell

up:            ## Postgres only (host dev: make run / make scheduler)
	docker compose up -d db

stack:         ## the whole stack in compose (db + scheduler + web + dashboard on 8003)
	docker compose up -d --build

stack-without-scheduler:  ## the stack on a database that is a copy (pull_db): everything but the scheduler, which refuses a copy, and the agents' door, which needs one
	docker compose up -d --build db web dashboard
	docker compose rm --stop --force scheduler

deploy:        ## bring the host to origin/main, from this Mac (./deploy.sh <commit> goes back; see the script's first lines)
	PY=$(PY) ./deploy.sh

logs:
	docker compose logs -f scheduler web door dashboard

down:
	docker compose down

migrate:
	$(PY) manage.py migrate

run:           ## Django admin + API on 8003 (host dev; the dashboard is make dashboard-dev)
	$(PY) manage.py runserver 127.0.0.1:8003

door:          ## the way in for other agents, MCP over HTTP on 8004 (host dev)
	$(PY) manage.py agent_door

scheduler:     ## the job loop + Telegram poller (the only APScheduler registrar)
	$(PY) manage.py run_scheduler

dashboard-dev: ## Vite dev server on 5174 with /api proxied to 8003 (host dev)
	cd dashboard && npm install && npm run dev

check: test test-dashboard   ## what CI runs on every push: unit tests, migrations current, dashboard typecheck + tests

test:          ## pytest against the Postgres on 5435, then: every model change has its migration
	$(PY) -m pytest
	$(PY) manage.py makemigrations --check --dry-run

test-dashboard:
	npm --prefix dashboard ci --no-audit --no-fund
	npm --prefix dashboard run typecheck
	npm --prefix dashboard test

smoke:         ## the compose stack answers: run after make stack (SMOKE_URL overrides the port)
	docker compose ps --status running --services | grep -qx scheduler
	docker compose logs scheduler | grep -q "scheduler starting"
	$(PY) -m pytest -m smoke tests/smoke

e2e:           ## the real chain with Claude and Telegram faked: a fresh stack on 8013, Playwright at the screen
	$(E2E) down -v --remove-orphans
	$(E2E) up -d --build --wait
	$(E2E) exec -T scheduler python -m tests.e2e.stack_check
	$(E2E) run --rm migrate python manage.py seed_jobs
	$(E2E) exec -T scheduler python -m tests.e2e.mcp_agents_check
	$(E2E) run --rm -e DJANGO_SUPERUSER_PASSWORD=$(E2E_PASSWORD) migrate python manage.py createsuperuser --noinput --username viewer --email ""
	cd dashboard && E2E_PASSWORD=$(E2E_PASSWORD) npx playwright test; status=$$?; cd ..; \
	  if [ $$status -ne 0 ]; then $(E2E) logs scheduler telegram; fi; \
	  $(E2E) down -v; exit $$status

superuser:
	$(PY) manage.py createsuperuser

shell:
	$(PY) manage.py shell
