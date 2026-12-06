# CrashLoopBackOff

Symptoms: pod status CrashLoopBackOff, restartCount climbing, container exits shortly after start.

Checks:
1. Read the previous container logs (`kubectl logs <pod> --previous`) for the exit reason: a stack trace, missing env var, bad config path or failed dependency connection.
2. Check the exit code in the pod status: 1 is an app error, 137 is SIGKILL (often OOM), 139 is a segfault.
3. Check events for failed probes or config mount errors.

Common root causes: missing ConfigMap or Secret key, wrong command or args, database host unreachable at startup, application crash on bad config.

Fix: correct the config or secret reference, fix the startup dependency, then roll out the Deployment again and watch restartCount stop increasing.
