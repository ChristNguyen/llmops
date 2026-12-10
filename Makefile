.PHONY: help doctor plan bootstrap render deploy status models native-up native-down smoke-test test lint stop destroy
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
smoke-test: ## end-to-end request through the gateway
	@.venv/bin/python -m pytest -q tests/smoke
stop: ## stop native servers and VM (keeps data)
	@scripts/stop.sh
destroy: ## delete cluster and VM (asks for confirmation)
	@scripts/destroy.sh
