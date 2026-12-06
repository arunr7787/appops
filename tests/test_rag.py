import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import rag


def test_chunk_splits_long_text():
    text = "\n\n".join(["word " * 50] * 4)
    assert len(rag.chunk(text, size=90)) >= 2


def test_index_covers_all_playbooks():
    stats = rag.build_index()
    assert stats["docs"] == 7
    chunks = rag.load_index()
    assert all(c["id"] and c["title"] and c["text"] for c in chunks)
    assert {"crashloop", "oomkilled", "imagepull", "probes", "pvc-pending",
            "statefulset-volume", "no-endpoints"} == {c["doc"] for c in chunks}


def test_retrieve_cites_right_playbook():
    rag.build_index()
    top = rag.retrieve("pod OOMKilled exit code 137 memory limit")[0]
    assert top["cite"].startswith("oomkilled#")
    assert rag.retrieve("service has no endpoints selector labels")[0]["cite"].startswith("no-endpoints#")
    assert rag.retrieve("zzzz qqqq") == []


if __name__ == "__main__":
    test_chunk_splits_long_text()
    test_index_covers_all_playbooks()
    test_retrieve_cites_right_playbook()
    print("rag ok")
