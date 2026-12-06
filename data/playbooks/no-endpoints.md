# Service With No Endpoints

Symptoms: Service exists but clients get connection refused or timeouts, and the Endpoints object is empty.

Checks:
1. Compare the Service selector with the pod labels. A typo means zero matching pods.
2. Check the pods are Ready. Not-Ready pods are excluded from endpoints.
3. Check the Service targetPort matches the container port.

Fix: correct the selector or pod labels, fix the readiness failure, and align targetPort, then confirm the Endpoints list shows pod IPs.
