import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from scripts import run
from scripts.run_logs import close_logger, hide_secrets, make_logger

class LogTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))

    def test_log_rotation_limits_files(self):
        logger = make_logger(self.directory, "test")
        try:
            logger.handlers[0].maxBytes = 160
            for number in range(30):
                logger.info("%s %s", number, "x" * 60)
        finally:
            close_logger(logger)
        self.assertEqual(len(list(self.directory.glob("test.log*"))), 4)
        self.assertIn("29", (self.directory / "test.log").read_text(encoding="utf-8"))

    def test_child_output_traceback_and_token_are_recorded_safely(self):
        token = "123456789:" + "LOCAL_TEST_" * 4
        (self.directory / "child.py").write_text(
            "import sys\nprint('Пример вывода', flush=True)\nprint('https://api.telegram.org/bot" + token + "/sendMessage', file=sys.stderr)\nraise ValueError('Проверка ошибки')\n",
            encoding="utf-8",
        )
        output = StringIO()
        with patch("scripts.run.PROJECT", self.directory), patch("scripts.run.get_bot_token", return_value=token), redirect_stdout(output):
            process = run.start_process("child")
            try:
                process.wait(timeout=10)
            finally:
                run.stop_processes([("Тест", process)])
        log = (self.directory / "logs" / "child.log").read_text(encoding="utf-8")
        self.assertIn("Пример вывода", log)
        self.assertIn("ValueError: Проверка ошибки", log)
        self.assertIn("[токен скрыт]", log)
        self.assertNotIn(token, log + output.getvalue())
        self.assertFalse(process.output_thread.is_alive())

    def test_token_pattern_is_hidden_without_configuration(self):
        token = "123456789:" + "A" * 35
        self.assertNotIn(token, hide_secrets("bot" + token + "/getUpdates"))
if __name__ == "__main__":
    unittest.main()
