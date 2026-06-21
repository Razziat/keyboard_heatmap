from __future__ import annotations

import subprocess
from pathlib import Path


def is_wsl() -> bool:
    try:
        release = Path("/proc/sys/kernel/osrelease").read_text(encoding="utf-8")
    except OSError:
        return False
    return "microsoft" in release.lower() or "wsl" in release.lower()


def launch_windows_collector(
    endpoint: str,
    project_root: Path,
    log_path: Path,
) -> subprocess.Popen | None:
    if not is_wsl():
        return None

    collector_path = project_root / "collectors" / "windows_collector.py"
    if not collector_path.exists():
        return None
    try:
        collector_arg = str(collector_path.relative_to(project_root))
    except ValueError:
        collector_arg = str(collector_path)

    health_endpoint = endpoint.replace("/api/events", "/api/health")
    system_info_endpoint = endpoint.replace("/api/events", "/api/system-info")
    candidates = (["python.exe"], ["py.exe", "-3"])
    log_path.parent.mkdir(parents=True, exist_ok=True)
    for candidate in candidates:
        command = [
            *candidate,
            collector_arg,
            "--endpoint",
            endpoint,
            "--health-endpoint",
            health_endpoint,
            "--system-info-endpoint",
            system_info_endpoint,
        ]
        log_file = log_path.open("a", encoding="utf-8")
        log_file.write(f"\n--- starting collector: {' '.join(command)} ---\n")
        log_file.flush()
        try:
            process = subprocess.Popen(
                command,
                cwd=str(project_root),
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
            log_file.close()
            return process
        except OSError:
            log_file.write("failed to start this candidate\n")
            log_file.close()
            continue
    return None


def stop_process(process: subprocess.Popen | None) -> None:
    if process and process.poll() is None:
        process.terminate()
