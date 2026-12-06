def pytest_ignore_collect(collection_path, config):
    """Prevent pytest from collecting the non‑python file ``test_output.txt``.
    ``collection_path`` is a :class:`pathlib.Path`; we compare its name.
    """
    return collection_path.name == "test_output.txt"
