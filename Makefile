# SmartCity Accra: common tasks. Run `make help` for the list.
COMPOSE := docker compose
SENSORS ?= 2000

.PHONY: help up down reset logs ps data demo outage stress test train twin batch

help:  ## show this list
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-8s %s\n", $$1, $$2}'

up:  ## build and start the platform (storm-day demo from 12:00 at 60x)
	$(COMPOSE) up -d --build
	@echo "Started."
	@echo "  Dashboard:        http://localhost:5173"
	@echo "  Live simulation:  http://localhost:5173/#/live"
	@echo "  API docs:         http://localhost:8000/docs"

down:  ## stop everything (keeps the database)
	$(COMPOSE) down

reset:  ## stop everything and DELETE the database and broker data
	$(COMPOSE) down -v

logs:  ## follow simulator and ingest logs
	$(COMPOSE) logs -f simulator ingest ml-worker

ps:  ## list running services
	$(COMPOSE) ps

data:  ## generate a year of history (~2 min) and load it into the database
	$(COMPOSE) run --rm simulator sca-sim backfill --days 365 --out /data/history.csv.gz --truth /data/truth.csv.gz
	$(COMPOSE) run --rm ingest sca-backend load /data/history.csv.gz

demo:  ## replay the storm day from 14:00 to 19:00 at 60x (5 minutes)
	$(COMPOSE) run --rm simulator sca-sim run --scenario storm-day --from-hour 14 --hours 5 --speed 60 --mqtt-host mqtt

outage:  ## same, but cut Makola's internet 15:20-16:00 (store-and-forward + local alarm)
	$(COMPOSE) run --rm simulator sca-sim run --scenario storm-day --from-hour 14 --hours 5 --speed 60 \
		--outage GW-MK-01@15:20+40 --mqtt-host mqtt

stress:  ## load test: $(SENSORS) fake sensors x 1 reading/min for 2 min, then show throughput
	$(COMPOSE) run --rm ingest sca-backend stress-setup --sensors $(SENSORS)
	$(COMPOSE) run --rm simulator sca-sim stress --sensors $(SENSORS) --per-minute 1 --minutes 2 --mqtt-host mqtt
	@sleep 3
	$(COMPOSE) run --rm ingest sca-backend metrics --minutes 4
	$(COMPOSE) run --rm ingest sca-backend stress-setup --remove

train:  ## retrain every model on data/ (after make data) and publish the versions
	$(COMPOSE) run --rm ml-worker sh -c "sca-ml train --data /data && sca-ml publish"

twin:  ## digital twin: today's collection routine vs the AI plan, 60 days of rainy season
	$(COMPOSE) run --rm ml-worker sca-ml twin --days 60 --start 2026-05-01

batch:  ## MapReduce batch layer: export readings, run the jobs, load daily indicators for the open data API
	$(COMPOSE) run --rm ml-worker sh -c "sca-mr export --out /data/readings.csv.gz && \
		sca-mr pipeline --input /data/readings.csv.gz --out /data/mr-out && sca-mr load-db /data/mr-out"
	@echo "Report: data/mr-out/report.md   API: /api/v1/open/daily"

test:  ## run all automated tests (needs Python 3.11+; DB tests need TEST_DATABASE_URL)
	cd simulator && pip install -q -e ".[dev]" && pytest -q
	cd backend && pip install -q -e ".[dev]" && pytest -q
	cd ml && pip install -q -e ".[dev]" && pytest -q
	cd mapreduce && pip install -q -e ".[dev]" && pytest -q
