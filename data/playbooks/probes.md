# Failing Readiness and Liveness Probes

Symptoms: pod Running but not Ready, or restarted repeatedly with events "Liveness probe failed" or "Readiness probe failed".

Checks:
1. Compare probe path and port with what the application really serves.
2. Check initialDelaySeconds against real startup time. Slow starts get killed by an aggressive liveness probe.
3. A failing readiness probe removes the pod from Service endpoints.

Fix: correct the path and port, raise initialDelaySeconds or add a startupProbe, and keep liveness checks cheap and independent of downstream dependencies.
