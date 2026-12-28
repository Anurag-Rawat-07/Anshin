.PHONY: safety-train call-smoke replay up down logs ps seed lint format test test-services test-web clean engine-e2e chat migrate-check mock-smoke outbox-smoke whatsapp-smoke whatsapp-tunnel ladder-smoke pii-smoke clinic-smoke race-smoke llm-smoke stt-eval eval-conversations call-lab

up:            ## Build and start everything (no .env needed)
	docker compose up --build -d
	@echo "Dashboard: http://localhost:3000   API docs: http://localhost:8000/docs"

down:          ## Stop everything (keeps the database volume)
	docker compose down

clean:         ## Stop everything and drop the database volume
	docker compose down -v

logs:          ## Follow logs of all services
	docker compose logs -f --tail=100

ps:
	docker compose ps

seed:          ## Re-run the idempotent seed
	docker compose exec api python -m app.db.seed

lint:          ## ruff + black --check for Python, eslint + prettier --check for web
	docker run --rm --user "$$(id -u):$$(id -g)" -e HOME=/tmp -v "$(CURDIR):/src" -w /src python:3.11-slim sh -c "pip install -q --user ruff black && PATH=/tmp/.local/bin:\$$PATH && ruff check --no-cache . && black --check ."
	cd apps/web && npm run lint && npm run format:check

format:
	docker run --rm --user "$$(id -u):$$(id -g)" -e HOME=/tmp -v "$(CURDIR):/src" -w /src python:3.11-slim sh -c "pip install -q --user ruff black && PATH=/tmp/.local/bin:\$$PATH && ruff check --no-cache --fix . && black ."
	cd apps/web && npm run format

test-services: ## agent and api tests with fakes (no keys, no stack)
	docker run --rm -v "$(CURDIR):/src:ro" -e DATA_DIR=/tmp/data python:3.11-slim \
		sh -c "cp -r /src/packages /src/services /src/data /tmp/ && cd /tmp/services && pip install -q --root-user-action=ignore '/tmp/packages/anshin_core[dev]' && python -c \"import tomllib;[print(d) for s in ('agent','api') for d in tomllib.load(open(s+'/pyproject.toml','rb'))['project']['dependencies']]\" > /tmp/req.txt && pip install -q --root-user-action=ignore -r /tmp/req.txt && cd /tmp/services/agent && python -m pytest -q -p no:cacheprovider && cd /tmp/services/api && python -m pytest -q -p no:cacheprovider tests"

test:          ## anshin_core unit tests in a clean Python 3.11 container
	docker run --rm -v "$(CURDIR):/src:ro" -e DATA_DIR=/src/data python:3.11-slim \
		sh -c "cp -r /src/packages/anshin_core /tmp/ac && cd /tmp/ac && pip install -q --root-user-action=ignore '.[dev]' && pytest -q -p no:cacheprovider"

engine-e2e:    ## A1.2-A1.4 live: tools on real mocks + a WhatsApp booking with the real LLM, on a throwaway DB (E2E_LANG=kn|hi|en)
	bash services/api/scripts/engine_e2e.sh $(or $(E2E_LANG),kn)

chat:          ## Terminal WhatsApp-simulator client: make chat ARGS="--phone 9845045567 --lang kn"
	docker compose exec api python scripts/chat.py $(or $(ARGS),--help)

migrate-check: ## J1.2: Alembic upgrade/check/downgrade/upgrade on a throwaway DB (stack up)
	bash services/api/scripts/migration_check.sh

mock-smoke:    ## J1.1: curl every /mock endpoint + check /docs descriptions (stack up)
	bash services/api/scripts/mock_smoke.sh

outbox-smoke:  ## J4.2: WhatsApp toggle off/on -> one SMS fallback, no duplicates (stack up)
	docker compose exec -T api python - < services/api/scripts/outbox_smoke.py

whatsapp-smoke: ## B-04, B-05: real WhatsApp messages against a fake Meta, throwaway database (stack up)
	bash services/api/scripts/whatsapp_smoke.sh

whatsapp-tunnel: ## Real WhatsApp on this computer: a public address for Meta's webhook only (ngrok; Ctrl+C closes it)
	ngrok http 8000 --traffic-policy-file infra/ngrok-webhook-only.yml --inspect=false

clinic-smoke:  ## Clinic setup: upload a list of doctors, book with them, go back; throwaway database (stack up)
	bash services/api/scripts/clinic_smoke.sh

race-smoke:    ## 40 callers want one slot at the same moment: one visit; throwaway database (stack up)
	bash services/api/scripts/race_smoke.sh

pii-smoke:     ## Patient data is encrypted in the database, and ABHA plugs in; throwaway database (stack up)
	bash services/api/scripts/pii_smoke.sh

ladder-smoke:  ## B-07: the handoff ladder with real participants in local LiveKit calls, throwaway database (stack up)
	bash services/api/scripts/ladder_smoke.sh

llm-smoke:     ## A0.1: stream one reply + one tool call, or print "Key not set: LLM" (stack up)
	docker compose exec -T api python -m anshin_core.llm

stt-eval:      ## Sarvam STT CER/WER + seconds per clip on data/eval_audio/{kn,hi,en} (stack up, SARVAM_API_KEY)
	@# Compare: make stt-eval MODELS="saaras:v4 saaras:v3" MODES="transcribe codemix" LANGS=kn VERBOSE=1
	docker compose exec -T -e MODELS="$(MODELS)" -e MODES="$(MODES)" -e LANGS="$(LANGS)" -e VERBOSE="$(VERBOSE)" \
		api python - < services/agent/eval/stt_eval.py

eval-conversations: ## C-01: the 10 test conversations on a throwaway DB -> evals/results/ (stack up, GEMINI_API_KEY)
	@# Some cases: make eval-conversations CASES="06 07". On AWS: COMPOSE_FILE=docker-compose.prod.yml EVAL_SERVER=AWS
	CASES="$(CASES)" EVAL_SERVER="$(EVAL_SERVER)" TURN_GAP_S="$(TURN_GAP_S)" \
		COMPOSE_FILE="$(or $(COMPOSE_FILE),docker-compose.yml)" bash evals/run_conversations.sh

call-lab: ## C-09: 60 simulated callers, graded by code -> evals/results/call-lab-<date>.html (stack up, GEMINI_API_KEY)
	@# Goes on where it stopped. BATCH=1/4, CASES="red-flag bk-03", MAX_REQUESTS=150, AUDIO=1 (16 calls with sound), TEST=1
	CASES="$(CASES)" BATCH="$(BATCH)" AUDIO="$(AUDIO)" REPORT="$(REPORT)" AGAIN="$(AGAIN)" TEST="$(TEST)" \
		LLM_RPM="$(LLM_RPM)" MAX_REQUESTS="$(MAX_REQUESTS)" JUDGE="$(or $(JUDGE),1)" EVAL_SERVER="$(EVAL_SERVER)" \
		COMPOSE_FILE="$(or $(COMPOSE_FILE),docker-compose.yml)" bash evals/call_lab/run.sh

replay:        ## J0.2 dev: replay the seeded demo events over /ws/dashboard (SPEED=4)
	curl -s -X POST localhost:8000/api/dev/replay -H 'Content-Type: application/json' -d '{"speed": $(or $(SPEED),4)}'; echo

call-smoke:    ## A2.x: scripted phone call (stack up): CLIPS="kn/demo_01_book_bp|tts:en:Hello" CALLER=pat_ravi LANG_KEY=1
	docker compose run --rm --no-deps -T -e CLIPS="$(or $(CLIPS),kn/demo_01_book_bp)" -e LANG_KEY="$(LANG_KEY)" -e CALLER="$(CALLER)" \
		-e WAIT_S="$(or $(WAIT_S),20)" -e BARGE_IN_S="$(BARGE_IN_S)" -e STAFF_JOIN="$(STAFF_JOIN)" -e BARGE_IN_LAST="$(BARGE_IN_LAST)" \
		-e CHAOS="$(CHAOS)" -e CHAOS_AT="$(CHAOS_AT)" -e QUIET_S="$(QUIET_S)" \
		-v "$(CURDIR)/services/agent/scripts:/scripts:ro" --entrypoint python agent /scripts/call_smoke.py

safety-train:  ## A3.2: train the safety classifier head (e5-small + softmax) -> data/safety/classifier_head.npz
	docker compose run --rm --no-deps -T -v "$(CURDIR)/data/safety:/out" safety sh -c \
		"python -m safety.train --data /data/safety/classifier_seed.jsonl --out /out && \
		 chown $$(id -u):$$(id -g) /out/classifier_head.npz /out/classifier_eval.json"
