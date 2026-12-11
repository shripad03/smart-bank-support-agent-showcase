"""A PostgreSQL for the persistence tests: TEST_DATABASE_URL if set (CI uses a service container), else an embedded server
from the pgserver package (a dev dependency, see requirements-dev.txt), else None and the tests are skipped."""
import atexit
import os
import tempfile

_server = None


def dsn() -> str | None:
    global _server
    if os.getenv("TEST_DATABASE_URL"):
        return os.environ["TEST_DATABASE_URL"]
    if _server is None:
        try:
            import pgserver
        except ImportError:
            return None
        _server = pgserver.get_server(tempfile.mkdtemp(prefix="agent-test-pg-"), cleanup_mode="stop")
        atexit.register(_server.cleanup)
    return _server.get_uri()
