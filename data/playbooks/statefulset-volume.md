# StatefulSet Volume Problems

Symptoms: a StatefulSet pod such as db-0 is Pending or ContainerCreating, other ordinals do not start because ordering waits on it.

Checks:
1. Check the volumeClaimTemplates PVC for the pod (named <template>-<sts>-<ordinal>) is Bound.
2. Check events for Multi-Attach errors: a ReadWriteOnce volume still attached to another node.
3. StatefulSet ordered startup blocks later pods until earlier ones are Ready.

Fix: resolve the PVC binding or detach the stale volume, then delete the stuck pod so the StatefulSet recreates it. Do not delete the PVC; that discards data.
