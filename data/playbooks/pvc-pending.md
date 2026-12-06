# PVC Pending

Symptoms: PersistentVolumeClaim stays Pending and the pod using it stays Pending with "unbound immediate PersistentVolumeClaims".

Checks:
1. Read the PVC events: "storageclass not found" or "no persistent volumes available".
2. Confirm the storageClassName exists and a default class is set if none is named.
3. Confirm requested size and access mode can be satisfied, and that WaitForFirstConsumer binding has a schedulable pod.

Fix: set a valid storageClassName on the claim, or provision a matching PersistentVolume, then recreate the claim and confirm it becomes Bound.
