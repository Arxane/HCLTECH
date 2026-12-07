"""Test package. Environment is set here, before `app` is imported anywhere:
- a throwaway DATA_DIR, so tests never touch data/procurehub.db
- LLM switched off, so AI modules use their deterministic fallbacks
"""
import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="procurehub_test_")
os.environ["LLM_BASE_URL"] = ""
os.environ["AGENT_SCHEDULE_MINUTES"] = "0"
