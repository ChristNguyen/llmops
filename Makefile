.PHONY: help doctor plan bootstrap render deploy status models native-up native-down tenants rotate-keys \
	smoke-test integration-test security-test benchmark resilience-test dashboards backup restore \
	validate-production test gitops screenshots eval cost rag-index rag-ask finetune feedback stop destroy \
	capacity capacity-bench capacity-estimate test-alerts
PROFILE ?= local-full

help: ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-18s %s\n", $$1, $$2}'
doctor: ## check tools, resources, cluster isolation
	@scripts/doctor.sh $(PROFILE)
plan: ## resource budget and pending changes
	@scripts/plan.sh $(PROFILE)
bootstrap: ## create VM, cluster and python env
	@scripts/bootstrap.sh $(PROFILE)
render: ## generate manifests from the model catalog
	@for p in local-minimal local-full; do .venv/bin/llmops render --profile $$p || exit 1; done
models: ## download, verify and list catalog models
	@scripts/models.sh download $(PROFILE) && scripts/models.sh list $(PROFILE)
native-up: ## start Metal inference servers on macOS
	@scripts/native.sh up $(PROFILE)
native-down: ## stop Metal inference servers
	@scripts/native.sh down
deploy: ## deploy PROFILE=local-minimal|local-full
	@scripts/deploy.sh $(PROFILE)
status: ## cluster and native server status
	@scripts/status.sh
test: ## unit tests, lint and type check
	@.venv/bin/python -m pytest -q && .venv/bin/ruff check src tests && .venv/bin/mypy
test-alerts: ## promtool unit tests of the SLO alerts (needs the cluster)
	@scripts/test-alerts.sh
tenants: ## create/update tenant teams and keys from platform/identity/tenants.yaml
	@scripts/tenants.sh
rotate-keys: ## replace the master key and every tenant key
	@scripts/rotate-keys.sh
smoke-test: ## end-to-end request through the gateway
	@.venv/bin/python -m pytest -q tests/smoke
integration-test: ## API behaviour through the gateway (local-full)
	@.venv/bin/python -m pytest -q tests/integration
security-test: ## access control, privacy and supply-chain checks
	@.venv/bin/python -m pytest -q tests/security && scripts/security-scan.sh
benchmark: ## latency and throughput; ARGS="--targets cpu --quick"
	@.venv/bin/python tests/performance/bench.py $(ARGS)
resilience-test: ## inject failures and write the recovery report; ARGS="scenario ..."
	@.venv/bin/python tests/resilience/run.py $(ARGS)
dashboards: ## check dashboards are loaded and print their URLs
	@scripts/dashboards.sh
backup: ## databases and secrets to ~/.llmops/backups
	@scripts/backup.sh
restore: ## restore the newest backup (asks for confirmation); ARGS=<dir>
	@scripts/restore.sh $(ARGS)
validate-production: ## schema-check the GPU profile (applies nothing)
	@scripts/validate-production.sh
gitops: ## hand PROFILE to Argo CD (needs .env)
	@scripts/gitops.sh $(PROFILE)
eval: ## release gate; MODEL=<alias> [SUITE=evals/release-gate.yaml]
	@.venv/bin/llmops eval --model $(MODEL) --suite $(or $(SUITE),evals/release-gate.yaml)
cost: ## cost per 1M tokens; PRICE=<per hour> [BUSY=0.3]
	@.venv/bin/llmops cost --hourly-price $(PRICE) --busy-share $(or $(BUSY),1)
capacity: ## replicas from usage and measurements, memory per replica; [TIER=demo|production]
	@.venv/bin/llmops capacity --tier $(or $(TIER),demo)
capacity-estimate: ## GPU pre-sizing from capacity/gpu-plan.yaml; [GPU= PRECISION= SCALE= COMPARE=1]
	@.venv/bin/llmops capacity-estimate $(if $(GPU),--gpu $(GPU)) $(if $(PRECISION),--precision $(PRECISION)) \
	  $(if $(SCALE),--scale $(SCALE)) $(if $(COMPARE),--compare)
capacity-bench: ## measure task-shaped load; ARGS="--tasks chat --models chat-pro --quick"
	@.venv/bin/python tests/performance/capacity_bench.py $(or $(ARGS),--quick)
rag-index: ## index docs/ into pgvector
	@scripts/rag.sh index
rag-ask: ## answer from the indexed docs; Q="..."
	@scripts/rag.sh ask "$(Q)"
finetune: ## LoRA fine-tune on the Apple GPU, gated by evaluation
	@scripts/finetune.sh
feedback: ## thumbs up/down per model from the chat UI
	@scripts/feedback.sh
screenshots: ## capture the web UIs into docs/screenshots; ARGS="chat grafana"
	@scripts/screenshots.sh $(ARGS)
stop: ## stop native servers and VM (keeps data)
	@scripts/stop.sh
destroy: ## delete cluster and VM (asks for confirmation)
	@scripts/destroy.sh
