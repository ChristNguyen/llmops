# Licensing records

Model licences are recorded per artifact in `models/catalog/catalog.yaml`
(repository, revision, licence, base model, approval). All approved artifacts
are Apache-2.0; the catalog rejects licences outside its allowlist.

Software that needs attention before wider use:

| Component | Licence | Note |
|---|---|---|
| Open WebUI | Open WebUI License (BSD-3 with a branding clause) | Branding must stay unless the deployment has 50 or fewer users in 30 days, or an enterprise licence |
| Grafana, Loki, Tempo | AGPL-3.0 | Used unmodified as services; review before modifying or redistributing |
| LiteLLM | MIT outside `enterprise/` | No licence key; Enterprise features are not enabled |
