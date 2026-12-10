# Failure recovery report

**Partial run (2026-12-11).** Only the scenarios below completed. The run was stopped
during `hung_backend`, so gateway restart, stream interruption, overload, bad deployment,
cache and database outage, promotion/rollback and restore have no measured result.
`hung_backend` sends four requests one after another and the client waits up to 290 s
for each; it was interrupted after about 16 minutes, before finishing. `NativeBackendDown`
and `ModelFallbackActive` fired meanwhile (Prometheus `ALERTS`). The GPU aliases now time out after 60 s
per attempt, a change that has not been re-measured.

Pod and process level faults on one machine. These results say nothing about
node, zone or hardware failure: all nodes share one laptop.

## delete_one_of_two_replicas

chat-small has two replicas: losing one should be invisible to callers.

| measure | value |
|---|---|
| recovery_s | 11.0 |
| requests | 24 |
| failed | 0 |
| availability | 1.0 |
| statuses | {'200': 24} |
| served_by | {'chat-small::chat-small-v1': 24} |
| latency_max_s | 0.44 |
| latency_p50_s | 0.06 |
| alerts_fired | [] |

## delete_single_replica

chat-default-v1 has one replica: requests must move to v2 or the fallback.

| measure | value |
|---|---|
| recovery_s | 15.6 |
| requests | 6 |
| failed | 0 |
| availability | 1.0 |
| statuses | {'200': 6} |
| served_by | {'chat-default::chat-default-v2': 1, 'chat-default::chat-default-v1': 5} |
| latency_max_s | 20.03 |
| latency_p50_s | 0.66 |
| alerts_fired | [] |

## crash_native_backend

SIGKILL the Metal server: launchd must restart it.

| measure | value |
|---|---|
| recovery_s | 2.4 |
| requests | 8 |
| failed | 0 |
| availability | 1.0 |
| statuses | {'200': 8} |
| served_by | {'chat-default-metal::chat-default-metal-v1': 8} |
| latency_max_s | 1.32 |
| latency_p50_s | 0.07 |
| alerts_fired | [] |

## stop_native_endpoint

The MLX server disappears: chat-pro must fall back to the Metal model.

| measure | value |
|---|---|
| recovery_after_restart_s | 3.3 |
| requests | 8 |
| failed | 0 |
| availability | 1.0 |
| statuses | {'200': 8} |
| served_by | {'chat-pro::chat-pro-v1': 4, 'chat-default-metal::chat-default-metal-v1': 4} |
| latency_max_s | 5.01 |
| latency_p50_s | 4.55 |
| alerts_fired | [] |
