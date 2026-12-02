import os
import shutil
import subprocess
import unittest
import venv
from pathlib import Path
from tempfile import TemporaryDirectory

@unittest.skipUnless(os.name == "nt", "Проверка файла запуска Windows")
class StartTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.project = self.directory / "Проект с пробелами"
        self.scripts = self.project / "scripts"
        self.scripts.mkdir(parents=True)
        shutil.copyfile(Path(__file__).resolve().parents[1] / "scripts" / "Start.bat", self.scripts / "Start.bat")

    def launch(self, code=0):
        environment = os.environ.copy()
        environment["COURSE_START_EXIT"] = str(code)
        return subprocess.run(
            ["cmd.exe", "/d", "/c", "call", str(self.scripts / "Start.bat")],
            cwd=self.directory, env=environment, input="\n", capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=20,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    def test_missing_environment_has_a_readable_error(self):
        result = self.launch()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Нужна папка .venv", result.stdout)

    def test_start_uses_project_directory_and_preserves_failure_code(self):
        venv.EnvBuilder(with_pip=False).create(self.project / ".venv")
        (self.scripts / "run.py").write_text(
            "import os\nfrom pathlib import Path\nprint('PROJECT_DIR=' + str(Path.cwd()))\nraise SystemExit(int(os.environ['COURSE_START_EXIT']))\n",
            encoding="utf-8",
        )
        result = self.launch()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PROJECT_DIR=" + str(self.project), result.stdout)
        result = self.launch(7)
        self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
        self.assertIn("Программа не запустилась", result.stdout)
if __name__ == "__main__":
    unittest.main()
