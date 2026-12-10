# llmops

Local self-hosted LLM platform (kind on Colima, plus Metal/MLX on macOS).

## Rules
- The default kube context on this machine may be a real cloud cluster. Use
  `source scripts/lib/env.sh` and `kc` / `hm`; never plain `kubectl` or `helm`.
- Do not edit a script while it is running.
- `models/catalog/catalog.yaml` is the source of truth. After editing it, run
  `make render` and commit the generated files.
- Never put a secret in a URL, a process argument or a log query.
- `environments/production-gpu` is CONFIGURED only. Do not describe it as tested.

## Checks
`make test` (unit, ruff, mypy). Live suites need a deployed local-full:
`make integration-test security-test`.

## Layout
`platform/` manifests and Helm values, `environments/` per profile overlays,
`src/llmops/` catalog and renderer, `scripts/` operations, `tests/`, `docs/`.
