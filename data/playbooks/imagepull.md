# ImagePullBackOff and ErrImagePull

Symptoms: pod stuck in ImagePullBackOff or ErrImagePull, container never starts.

Checks:
1. Read the event message: "not found" means a wrong image name or tag, "unauthorized" means missing registry credentials.
2. Confirm the tag exists in the registry.
3. For private registries confirm the pod uses an imagePullSecret and the secret is in the same namespace.

Fix: correct the image reference or tag, or create and attach the imagePullSecret to the pod or its ServiceAccount, then restart the rollout.
