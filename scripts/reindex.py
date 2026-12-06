import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import rag

print(rag.build_index())
