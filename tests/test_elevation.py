from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import i18n  # noqa: E402

i18n.set_language("ru")

import psutil

from elevation import (
    ElevationResult,
    FailedProcess,
    ProcessIdentity,
    build_request,
    cleanup_stale_files,
    close_elevated,
    elevated_close_main,
    helper_command,
    identity_matches,
    is_elevated,
    read_request,
    result_from_dict,
    terminate_processes,
    write_result,
)

MODULE = "elevation"

IDENTITY = ProcessIdentity(
    pid=12596,
    create_time=1765000000.123,
    name="RevoUnin.exe",
    app_name="Revo Uninstaller",
)


def make_process(
    pid: int = 12596,
    create_time: float = 1765000000.123,
    name: str = "RevoUnin.exe",
    *,
    terminate_error: Exception | None = None,
    kill_error: Exception | None = None,
) -> mock.Mock:
    process = mock.Mock()
    process.pid = pid
    process.create_time.return_value = create_time
    process.name.return_value = name
    if terminate_error is not None:
        process.terminate.side_effect = terminate_error
    if kill_error is not None:
        process.kill.side_effect = kill_error
    return process


class SerializationTest(unittest.TestCase):
    def test_request_roundtrip(self) -> None:
        request = build_request([IDENTITY])
        self.assertEqual(request["processes"][0]["pid"], 12596)
        self.assertEqual(request["processes"][0]["name"], "RevoUnin.exe")

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "close.json"
            path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(read_request(path), [IDENTITY])

    def test_identity_from_dict_rejects_broken_entries(self) -> None:
        self.assertIsNone(ProcessIdentity.from_dict([]))
        self.assertIsNone(ProcessIdentity.from_dict({"pid": 1}))
        self.assertIsNone(ProcessIdentity.from_dict({"pid": 0, "create_time": 1.0, "name": "a.exe"}))
        self.assertIsNone(
            ProcessIdentity.from_dict({"pid": 1, "create_time": "soon", "name": "a.exe"})
        )
        self.assertIsNone(
            ProcessIdentity.from_dict({"pid": 1, "create_time": 1.0, "name": "  "})
        )

    def test_identity_from_dict_keeps_app_name(self) -> None:
        identity = ProcessIdentity.from_dict(
            {
                "pid": 5,
                "create_time": 1.5,
                "name": "a.exe",
                "app_name": "Приложение",
            }
        )
        self.assertIsNotNone(identity)
        assert identity is not None
        self.assertEqual(identity.app_name, "Приложение")

    def test_result_roundtrip(self) -> None:
        result = ElevationResult(
            closed=[1, 2],
            failed=[FailedProcess(3, "нет прав", "Revo")],
            errors=["что-то пошло не так"],
        )
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            write_result(path, result)

            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(raw["failed"][0]["app_name"], "Revo")
            parsed = result_from_dict(raw)

        self.assertEqual(parsed.closed, [1, 2])
        self.assertEqual(len(parsed.failed), 1)
        self.assertEqual(parsed.failed[0].message, "Revo: нет прав")
        self.assertEqual(parsed.errors, ["что-то пошло не так"])

    def test_broken_result_is_reported(self) -> None:
        parsed = result_from_dict("not a dict")
        self.assertEqual(parsed.closed, [])
        self.assertTrue(parsed.errors)

    def test_failed_message_falls_back_to_pid(self) -> None:
        self.assertEqual(FailedProcess(7, "нет прав").message, "процесс 7: нет прав")


class IdentityTest(unittest.TestCase):
    def test_matching_process_passes(self) -> None:
        self.assertTrue(identity_matches(IDENTITY, make_process()))

    def test_name_comparison_is_case_insensitive(self) -> None:
        self.assertTrue(identity_matches(IDENTITY, make_process(name="revoUNIN.exe")))

    def test_reused_pid_is_detected_by_create_time(self) -> None:
        process = make_process(create_time=IDENTITY.create_time + 5.0)
        self.assertFalse(identity_matches(IDENTITY, process))

    def test_other_name_is_detected(self) -> None:
        self.assertFalse(identity_matches(IDENTITY, make_process(name="other.exe")))

    def test_unreadable_process_is_not_matched(self) -> None:
        process = make_process()
        process.create_time.side_effect = psutil.AccessDenied(pid=process.pid)
        self.assertFalse(identity_matches(IDENTITY, process))


class TerminateProcessesTest(unittest.TestCase):
    def test_verified_process_is_terminated(self) -> None:
        process = make_process()
        with mock.patch(f"{MODULE}.psutil.Process", return_value=process), mock.patch(
            f"{MODULE}.psutil.wait_procs", return_value=([], [])
        ):
            result = terminate_processes([IDENTITY])

        self.assertEqual(result.closed, [IDENTITY.pid])
        self.assertEqual(result.failed, [])
        process.terminate.assert_called_once()

    def test_reused_pid_is_not_touched(self) -> None:
        process = make_process(create_time=IDENTITY.create_time + 5.0)
        with mock.patch(f"{MODULE}.psutil.Process", return_value=process):
            result = terminate_processes([IDENTITY])

        process.terminate.assert_not_called()
        self.assertEqual(result.closed, [])
        self.assertIn("PID переиспользован", result.failed[0].error)

    def test_access_denied_is_reported_with_app_name(self) -> None:
        process = make_process(terminate_error=psutil.AccessDenied(pid=IDENTITY.pid))
        with mock.patch(f"{MODULE}.psutil.Process", return_value=process):
            result = terminate_processes([IDENTITY])

        self.assertEqual(result.closed, [])
        self.assertEqual(result.failed[0].pid, IDENTITY.pid)
        self.assertIn("Revo Uninstaller", result.failed[0].message)

    def test_surviving_process_is_killed(self) -> None:
        process = make_process()
        with mock.patch(f"{MODULE}.psutil.Process", return_value=process), mock.patch(
            f"{MODULE}.psutil.wait_procs", return_value=([], [process])
        ):
            result = terminate_processes([IDENTITY])

        process.kill.assert_called_once()
        self.assertEqual(result.closed, [IDENTITY.pid])

    def test_kill_access_denied_is_reported(self) -> None:
        process = make_process(kill_error=psutil.AccessDenied(pid=IDENTITY.pid))
        with mock.patch(f"{MODULE}.psutil.Process", return_value=process), mock.patch(
            f"{MODULE}.psutil.wait_procs", return_value=([], [process])
        ):
            result = terminate_processes([IDENTITY])

        self.assertEqual(result.closed, [])
        self.assertIn("завершить процесс", result.failed[0].error)

    def test_already_gone_process_counts_as_closed(self) -> None:
        with mock.patch(
            f"{MODULE}.psutil.Process",
            side_effect=psutil.NoSuchProcess(pid=IDENTITY.pid),
        ):
            result = terminate_processes([IDENTITY])

        self.assertEqual(result.closed, [IDENTITY.pid])

    def test_wait_procs_error_falls_back_to_is_running(self) -> None:
        process = make_process()
        process.is_running.return_value = True
        with mock.patch(f"{MODULE}.psutil.Process", return_value=process), mock.patch(
            f"{MODULE}.psutil.wait_procs", side_effect=psutil.Error("boom")
        ):
            result = terminate_processes([IDENTITY])

        process.kill.assert_called_once()
        self.assertEqual(result.closed, [IDENTITY.pid])


class StaleFilesTest(unittest.TestCase):
    def test_old_exchange_files_are_removed(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            old = directory / "close-old.json"
            young = directory / "result-young.json"
            foreign = directory / "keep-me.txt"
            for path in (old, young, foreign):
                path.write_text("{}", encoding="utf-8")

            past = time.time() - 7200
            os.utime(old, (past, past))

            cleanup_stale_files(directory)

            self.assertFalse(old.exists())
            self.assertTrue(young.exists())
            self.assertTrue(foreign.exists())


class CloseElevatedTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def test_empty_request_does_nothing(self) -> None:
        with mock.patch(f"{MODULE}._shell_execute") as shell:
            result = close_elevated([])

        self.assertEqual(result.closed, [])
        shell.assert_not_called()

    def test_already_elevated_closes_directly(self) -> None:
        expected = ElevationResult(closed=[IDENTITY.pid])
        with mock.patch(f"{MODULE}.is_elevated", return_value=True), mock.patch(
            f"{MODULE}.terminate_processes", return_value=expected
        ) as terminate, mock.patch(f"{MODULE}._shell_execute") as shell:
            result = close_elevated([IDENTITY])

        self.assertIs(result, expected)
        terminate.assert_called_once()
        shell.assert_not_called()

    def test_cancelled_uac_is_reported(self) -> None:
        with mock.patch(f"{MODULE}.is_elevated", return_value=False), mock.patch(
            f"{MODULE}.helper_directory", return_value=self.dir
        ), mock.patch(f"{MODULE}._shell_execute", return_value=1223):
            result = close_elevated([IDENTITY])

        self.assertTrue(result.cancelled)
        self.assertTrue(result.errors)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_shell_error_5_is_treated_as_cancel(self) -> None:
        with mock.patch(f"{MODULE}.is_elevated", return_value=False), mock.patch(
            f"{MODULE}.helper_directory", return_value=self.dir
        ), mock.patch(f"{MODULE}._shell_execute", return_value=5):
            result = close_elevated([IDENTITY])

        self.assertTrue(result.cancelled)
        self.assertTrue(result.errors)

    def test_timeout_is_reported(self) -> None:
        with mock.patch(f"{MODULE}.is_elevated", return_value=False), mock.patch(
            f"{MODULE}.helper_directory", return_value=self.dir
        ), mock.patch(f"{MODULE}._shell_execute", return_value=33):
            result = close_elevated([IDENTITY], timeout=0.01)

        self.assertTrue(result.timed_out)
        self.assertIn("не ответил", result.errors[0])
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_successful_helper_result_is_read(self) -> None:
        captured: dict[str, list[ProcessIdentity]] = {}

        def fake_shell(request_path: Path, result_path: Path) -> int:
            captured["request"] = read_request(request_path)
            write_result(result_path, ElevationResult(closed=[IDENTITY.pid]))
            return 33

        with mock.patch(f"{MODULE}.is_elevated", return_value=False), mock.patch(
            f"{MODULE}.helper_directory", return_value=self.dir
        ), mock.patch(f"{MODULE}._shell_execute", side_effect=fake_shell):
            result = close_elevated([IDENTITY])

        self.assertEqual(captured["request"], [IDENTITY])
        self.assertEqual(result.closed, [IDENTITY.pid])
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_request_is_cleaned_up_when_shell_fails(self) -> None:
        with mock.patch(f"{MODULE}.is_elevated", return_value=False), mock.patch(
            f"{MODULE}.helper_directory", return_value=self.dir
        ), mock.patch(f"{MODULE}._shell_execute", return_value=31):
            close_elevated([IDENTITY])

        self.assertEqual(list(self.dir.iterdir()), [])


class HelperCommandTest(unittest.TestCase):
    def test_source_run_passes_main_script(self) -> None:
        executable, parameters = helper_command(Path("C:/tmp/req.json"), Path("C:/tmp/res.json"))

        self.assertIn(Path(executable).stem, {"python", "pythonw"})
        self.assertIn("main.py", parameters)
        self.assertIn("--elevated-close", parameters)
        self.assertIn("req.json", parameters)
        self.assertIn("res.json", parameters)

    def test_frozen_run_uses_single_exe(self) -> None:
        with mock.patch(f"{MODULE}.sys.frozen", True, create=True):
            executable, parameters = helper_command(
                Path("C:/tmp/req.json"), Path("C:/tmp/res.json")
            )

        self.assertEqual(executable, sys.executable)
        self.assertNotIn("main.py", parameters)
        self.assertIn("--elevated-close", parameters)

    def test_is_elevated_returns_bool(self) -> None:
        self.assertIsInstance(is_elevated(), bool)


class ElevatedCloseMainTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.request_path = self.dir / "request.json"
        self.result_path = self.dir / "result.json"

    def write_request(self) -> None:
        self.request_path.write_text(
            json.dumps(build_request([IDENTITY]), ensure_ascii=False),
            encoding="utf-8",
        )

    def test_bad_arguments_return_2(self) -> None:
        self.assertEqual(elevated_close_main(["--elevated-close"]), 2)
        self.assertEqual(elevated_close_main([]), 2)

    def test_without_admin_rights_writes_error(self) -> None:
        self.write_request()
        with mock.patch(f"{MODULE}.is_elevated", return_value=False):
            code = elevated_close_main(
                ["--elevated-close", str(self.request_path), str(self.result_path)]
            )

        self.assertEqual(code, 1)
        raw = json.loads(self.result_path.read_text(encoding="utf-8"))
        self.assertIn("нет прав администратора", raw["errors"])

    def test_broken_request_writes_error(self) -> None:
        self.request_path.write_text("{oops", encoding="utf-8")
        with mock.patch(f"{MODULE}.is_elevated", return_value=True):
            code = elevated_close_main(
                ["--elevated-close", str(self.request_path), str(self.result_path)]
            )

        self.assertEqual(code, 1)
        raw = json.loads(self.result_path.read_text(encoding="utf-8"))
        self.assertIn("не удалось прочитать запрос", raw["errors"][0])

    def test_successful_run_writes_result(self) -> None:
        self.write_request()
        with mock.patch(f"{MODULE}.is_elevated", return_value=True), mock.patch(
            f"{MODULE}.terminate_processes",
            return_value=ElevationResult(closed=[IDENTITY.pid]),
        ) as terminate:
            code = elevated_close_main(
                ["--elevated-close", str(self.request_path), str(self.result_path)]
            )

        self.assertEqual(code, 0)
        terminate.assert_called_once()
        raw = json.loads(self.result_path.read_text(encoding="utf-8"))
        self.assertEqual(raw["closed"], [IDENTITY.pid])


if __name__ == "__main__":
    unittest.main()
