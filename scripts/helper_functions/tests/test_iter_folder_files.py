import unittest
from unittest.mock import patch

from helper_functions import helper_functions as hf


class FakePage(list):
    """List of items with a .total, like a sevenbridges collection page."""

    def __init__(self, items, total):
        super().__init__(items)
        self.total = total


class FakeFile:
    """Minimal stand-in for a sevenbridges file or folder object."""

    def __init__(self, name, children=None):
        self.name = name
        self.id = f"id-{name}"
        self.children = children
        self.calls = 0

    def is_folder(self):
        return self.children is not None

    def list_files(self, limit, offset=0):
        self.calls += 1
        return FakePage(self.children[offset : offset + limit], len(self.children))


def paths(folder, folder_path=None):
    return sorted(path for _, path in hf.iter_folder_files(folder, folder_path))


class TestIterFolderFiles(unittest.TestCase):
    def test_flat_folder(self):
        """Files directly in the folder get '<folder>/<file>' paths"""
        folder = FakeFile("top", [FakeFile("a.txt"), FakeFile("b.txt")])

        self.assertEqual(paths(folder), ["top/a.txt", "top/b.txt"])

    def test_nested_folders(self):
        """Files at any depth are found; folders themselves are not yielded"""
        folder = FakeFile(
            "top",
            [
                FakeFile("a.txt"),
                FakeFile("sub", [FakeFile("b.txt"), FakeFile("deep", [FakeFile("c.txt")])]),
                FakeFile("empty", []),
            ],
        )

        self.assertEqual(
            paths(folder), ["top/a.txt", "top/sub/b.txt", "top/sub/deep/c.txt"]
        )

    def test_paging(self):
        """All pages are read when a folder has more items than LIMIT"""
        folder = FakeFile("top", [FakeFile(f"f{i}.txt") for i in range(5)])

        with patch.object(hf, "LIMIT", 2):
            result = paths(folder)

        self.assertEqual(result, [f"top/f{i}.txt" for i in range(5)])
        # 3 pages of 2, 2 and 1 items; stops on page.total, no extra request
        self.assertEqual(folder.calls, 3)

    def test_empty_folder(self):
        """An empty folder yields nothing"""
        folder = FakeFile("top", [])

        self.assertEqual(paths(folder), [])

    def test_custom_folder_path(self):
        """folder_path replaces the folder's own name at the start of paths"""
        folder = FakeFile("top", [FakeFile("sub", [FakeFile("a.txt")])])

        self.assertEqual(paths(folder, "project/top"), ["project/top/sub/a.txt"])

    def test_names_unchanged(self):
        """File objects keep their own names; the path is returned separately"""
        folder = FakeFile("top", [FakeFile("sub", [FakeFile("a.txt")])])

        for file_obj, path in hf.iter_folder_files(folder):
            self.assertEqual(file_obj.name, "a.txt")
            self.assertEqual(path, "top/sub/a.txt")

    def test_not_a_folder(self):
        """Passing a regular file raises ValueError"""
        with self.assertRaises(ValueError):
            next(hf.iter_folder_files(FakeFile("a.txt")))


if __name__ == "__main__":
    unittest.main()
