from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CollectorLaunch:
    process: subprocess.Popen | None
    runtime: str
    collector: str


def is_wsl() -> bool:
    try:
        release = Path("/proc/sys/kernel/osrelease").read_text(encoding="utf-8")
    except OSError:
        return False
    return "microsoft" in release.lower() or "wsl" in release.lower()


def detect_runtime() -> str:
    if os.name == "nt":
        return "windows"
    if sys.platform.startswith("linux"):
        return "wsl" if is_wsl() else "linux"
    return sys.platform


def launch_collector(
    endpoint: str,
    project_root: Path,
    log_path: Path,
) -> CollectorLaunch:
    runtime = detect_runtime()
    common_args = [
        "--endpoint",
        endpoint,
        "--health-endpoint",
        endpoint.replace("/api/events", "/api/health"),
        "--system-info-endpoint",
        endpoint.replace("/api/events", "/api/system-info"),
    ]

    if runtime == "wsl":
        collector = "windows"
        script = project_root / "collectors" / "windows_collector.py"
        candidates = (["python.exe"], ["py.exe", "-3"])
    elif runtime == "windows":
        collector = "windows"
        script = project_root / "collectors" / "windows_collector.py"
        candidates = ([sys.executable],)
    elif runtime == "linux":
        collector = "linux"
        script = project_root / "collectors" / "linux_collector.py"
        candidates = ([sys.executable],)
    else:
        return CollectorLaunch(process=None, runtime=runtime, collector="unsupported")

    if not script.exists():
        return CollectorLaunch(process=None, runtime=runtime, collector=collector)
    try:
        script_arg = str(script.relative_to(project_root))
    except ValueError:
        script_arg = str(script)

    log_path.parent.mkdir(parents=True, exist_ok=True)
    for candidate in candidates:
        command = [*candidate, script_arg, *common_args]
        log_file = log_path.open("a", encoding="utf-8")
        log_file.write(
            f"\n--- starting {collector} collector ({runtime}): {' '.join(command)} ---\n"
        )
        log_file.flush()
        try:
            process = subprocess.Popen(
                command,
                cwd=str(project_root),
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
        except OSError:
            log_file.write("failed to start this candidate\n")
            log_file.close()
            continue
        log_file.close()
        return CollectorLaunch(process=process, runtime=runtime, collector=collector)
    return CollectorLaunch(process=None, runtime=runtime, collector=collector)


def stop_process(process: subprocess.Popen | None) -> None:
    if process and process.poll() is None:
        process.terminate()
