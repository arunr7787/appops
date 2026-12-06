# OOMKilled

Symptoms: container last state terminated with reason OOMKilled, exit code 137, restarts under load.

Checks:
1. Compare the container memory limit with real usage. A limit far below working set causes repeat kills.
2. Check whether restarts follow traffic spikes or batch jobs.
3. Look for memory leaks: usage that climbs steadily until the kill.

Fix: raise the memory limit and request to match measured usage, set runtime heap limits (for example JVM -Xmx below the container limit), and fix leaks in the application.
