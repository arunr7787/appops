"""Offline tests for scripts/k8s_state.py (no cluster needed)."""
import contextlib
import importlib.util
import io
import json
import pathlib
import tempfile
import unittest
from unittest import mock

PATH = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "k8s_state.py"
spec = importlib.util.spec_from_file_location("k8s_state", PATH)
state = importlib.util.module_from_spec(spec)
spec.loader.exec_module(state)


def obj(kind, name, **extra):
    meta = {"name": name, "namespace": "default", **extra.pop("metadata", {})}
    return {"apiVersion": "v1", "kind": kind, "metadata": meta, **extra}


class CleanTests(unittest.TestCase):
    def test_pod_loses_what_belongs_to_the_old_cluster(self):
        pod = obj("Pod", "p", metadata={"uid": "1", "resourceVersion": "5"}, status={"phase": "Failed"},
                  spec={"nodeName": "lab", "priority": 0,
                        "volumes": [{"name": "kube-api-access-x"}, {"name": "data"}],
                        "containers": [{"name": "c", "volumeMounts": [{"name": "kube-api-access-x"}]}]})
        out = state.clean(pod)
        self.assertEqual(out["metadata"], {"name": "p", "namespace": "default"})
        self.assertNotIn("status", out)
        self.assertEqual(out["spec"], {"volumes": [{"name": "data"}],
                                       "containers": [{"name": "c", "volumeMounts": []}]})

    def test_owned_objects_are_left_to_their_owner(self):
        deploy = obj("Deployment", "d", metadata={"uid": "d1"})
        replicas = obj("ReplicaSet", "r", metadata={"uid": "r1", "ownerReferences": [{"uid": "d1"}]})
        orphan = obj("Pod", "o", metadata={"uid": "o1", "ownerReferences": [{"uid": "elsewhere"}]})
        self.assertEqual(state.without_owned([deploy, replicas, orphan]), [deploy, orphan])

    def test_built_in_objects_are_skipped_unless_changed(self):
        self.assertTrue(state.built_in(obj("ConfigMap", "kube-root-ca.crt")))
        self.assertTrue(state.built_in(obj("ServiceAccount", "default")))
        self.assertFalse(state.built_in(obj("ServiceAccount", "default", imagePullSecrets=[{"name": "s"}])))
        self.assertFalse(state.built_in(obj("ConfigMap", "mine")))


class SaveRestoreTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.object(state, "STATE_DIR", pathlib.Path(folder.name))
        self.dir = patch.start()
        self.addCleanup(patch.stop)
        self.quiet = contextlib.redirect_stdout(io.StringIO())

    def save(self, objects, *flags):
        with mock.patch.object(state, "collect", return_value=(objects, [])), self.quiet:
            state.save("lab", "--force" in flags)

    def test_unreadable_cluster_fails_and_keeps_the_last_save(self):
        self.save([obj("Pod", "p")])
        with mock.patch.object(state, "collect", side_effect=RuntimeError("no cluster")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(state.main(["save", "lab"]), 1)
        self.assertEqual(len(json.loads((self.dir / "lab.json").read_text())["items"]), 1)

    def test_empty_cluster_does_not_replace_a_save_without_force(self):
        self.save([obj("Pod", "p")])
        with self.assertRaises(RuntimeError):
            self.save([])
        self.save([], "--force")
        self.assertEqual(len(list(self.dir.glob("lab-2*.json"))), 1)

    def test_failed_restore_blocks_the_next_save(self):
        self.save([obj("Pod", "p"), obj("Namespace", "n")])
        order = []

        def apply(cluster, *args, stdin=None):
            kind = json.loads(stdin)["kind"]
            order.append(kind)
            return mock.Mock(returncode=1 if kind == "Pod" else 0, stderr="boom")

        with mock.patch.object(state, "kubectl", apply), mock.patch.object(state.time, "sleep"), \
                self.quiet, self.assertRaises(RuntimeError):
            state.restore("lab")
        self.assertEqual(order[:2], ["Namespace", "Pod"])
        with self.assertRaises(RuntimeError):
            self.save([obj("Namespace", "n")])


if __name__ == "__main__":
    unittest.main()
