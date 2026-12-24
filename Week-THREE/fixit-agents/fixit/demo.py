"""A private copy of the fictional shop for one Streamlit session."""
from contextlib import contextmanager
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from weakref import finalize

from fixit import graph, store


def _cleanup(connection, directory):
    connection.close()
    directory.cleanup()


class DemoSession:
    def __init__(self):
        directory = TemporaryDirectory(prefix="fixit-app-", ignore_cleanup_errors=True)
        self.path = Path(directory.name)
        for file in ("slots.json", "bookings.json"):
            copyfile(store.DEFAULT_DIR / file, self.path / file)
        self.graph = graph.build_graph(checkpoint_path=self.path / "checkpoints.sqlite")
        self.close = finalize(self, _cleanup, self.graph.checkpointer.conn, directory)

    @contextmanager
    def activate(self, *, simulate_timeout=False):
        with store.demo_data(self.path, simulate_timeout=simulate_timeout), graph.use_graph(self.graph):
            yield
