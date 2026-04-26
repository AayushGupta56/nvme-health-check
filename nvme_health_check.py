#!/usr/bin/env python3
"""
Minimal NVMe health check and log triage tool.

The tool prefers real Linux telemetry from nvme-cli and dmesg. When those tools
are not available, it uses clearly marked simulated SMART data so the project
can still be demonstrated and tested on a laptop without an NVMe test bench.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Optional


WARNING_BITS = {
    0: "Available spare is below threshold",
    1: "Temperature threshold exceeded",
    2: "NVM subsystem reliability degraded",
    3: "Media is in read-only mode",
    4: "Volatile memory backup failed",
    5: "Persistent memory region is unreliable",
}

DMESG_PATTERNS = [
    (r"nvme.*timeout", "NVME_TIMEOUT", "CRITICAL"),
    (r"nvme.*abort", "NVME_ABORT", "HIGH"),
    (r"nvme.*reset", "NVME_RESET", "HIGH"),
    (r"nvme.*disable controller", "CONTROLLER_DISABLED", "CRITICAL"),
    (r"I/O error|blk_update_request|medium error", "IO_ERROR", "CRITICAL"),
]


def run_command(command: list[str], timeout: int = 10) -> tuple[int, str, str]:
    """Run an external command and return return-code, stdout, and stderr."""
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return result.returncode, result.stdout, result.stderr
    except FileNotFoundError:
        return 127, "", f"Command not found: {command[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"Command timed out after {timeout}s: {' '.join(command)}"


def to_int(value: Any, default: int = 0) -> int:
    """Convert nvme-cli values such as '1,024' or integers into int."""
    if value is None:
        return default
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    text = str(value).strip().replace(",", "")
    match = re.search(r"-?\d+", text)
    return int(match.group(0)) if match else default


def normalize_temperature(value: Any) -> int:
    """Return Celsius. Older tools can report Kelvin, newer nvme-cli uses C."""
    temperature = to_int(value, 0)
    return temperature - 273 if temperature > 200 else temperature


def load_smart_data(device: str) -> dict[str, Any]:
    """Collect SMART data from nvme-cli, or return simulated data if unavailable."""
    if shutil.which("nvme") is None:
        return simulated_smart(device, "nvme-cli is not installed on this system")

    rc, stdout, stderr = run_command(["nvme", "smart-log", device, "-o", "json"])
    if rc != 0:
        reason = stderr.strip() or f"nvme smart-log exited with code {rc}"
        return simulated_smart(device, reason)

    try:
        return parse_smart_json(json.loads(stdout), device, source="nvme-cli")
    except json.JSONDecodeError as exc:
        return simulated_smart(device, f"Could not parse nvme-cli JSON: {exc}")


def parse_smart_json(raw: dict[str, Any], device: str, source: str = "test") -> dict[str, Any]:
    """Turn raw NVMe SMART JSON into a small validation-friendly health report."""
    critical_warning = to_int(raw.get("critical_warning"))
    warnings = [
        description
        for bit, description in WARNING_BITS.items()
        if critical_warning & (1 << bit)
    ]

    temperature = normalize_temperature(raw.get("temperature"))
    available_spare = to_int(raw.get("avail_spare"), 100)
    spare_threshold = to_int(raw.get("spare_thresh"), 10)
    percent_used = to_int(raw.get("percent_used"))
    media_errors = to_int(raw.get("media_errors"))
    error_log_entries = to_int(raw.get("num_err_log_entries"))

    status = "HEALTHY"
    if warnings or available_spare <= spare_threshold or temperature >= 70 or percent_used >= 85:
        status = "WARNING"
    if media_errors > 0 or error_log_entries > 0 or temperature >= 85:
        status = "CRITICAL"
    if percent_used >= 100:
        status = "END_OF_LIFE"

    return {
        "device": device,
        "source": source,
        "simulated": False,
        "status": status,
        "warnings": warnings,
        "temperature_c": temperature,
        "temperature_status": "CRITICAL" if temperature >= 85 else "HIGH" if temperature >= 70 else "NORMAL",
        "available_spare_pct": available_spare,
        "spare_threshold_pct": spare_threshold,
        "spare_status": "LOW" if available_spare <= spare_threshold else "OK",
        "percent_used": percent_used,
        "endurance_status": "END_OF_LIFE" if percent_used >= 100 else "WARNING" if percent_used >= 85 else "OK",
        "media_errors": media_errors,
        "error_log_entries": error_log_entries,
        "power_on_hours": to_int(raw.get("power_on_hours")),
        "unsafe_shutdowns": to_int(raw.get("unsafe_shutdowns")),
    }


def simulated_smart(device: str, reason: str) -> dict[str, Any]:
    """Return healthy sample data for demos on systems without NVMe hardware."""
    report = parse_smart_json(
        {
            "critical_warning": 0,
            "temperature": 38,
            "avail_spare": 96,
            "spare_thresh": 10,
            "percent_used": 7,
            "media_errors": 0,
            "num_err_log_entries": 0,
            "power_on_hours": 120,
            "unsafe_shutdowns": 1,
        },
        device,
        source="simulated",
    )
    report["simulated"] = True
    report["note"] = reason
    return report


def collect_dmesg_events() -> list[dict[str, str]]:
    """Collect storage-related kernel messages when dmesg exists."""
    if platform.system().lower() == "windows" or shutil.which("dmesg") is None:
        return []

    rc, stdout, _stderr = run_command(["dmesg"], timeout=10)
    if rc != 0:
        return []
    return parse_dmesg(stdout)


def parse_dmesg(text: str) -> list[dict[str, str]]:
    """Find important NVMe/storage error signals in dmesg text."""
    events: list[dict[str, str]] = []
    for line in text.splitlines():
        lower_line = line.lower()
        for pattern, category, severity in DMESG_PATTERNS:
            if re.search(pattern, lower_line, flags=re.IGNORECASE):
                events.append(
                    {
                        "severity": severity,
                        "category": category,
                        "message": line.strip(),
                    }
                )
                break
    return events


def classify(smart: dict[str, Any], dmesg_events: list[dict[str, str]]) -> list[dict[str, str]]:
    """Convert health signals into concise validation issues."""
    issues: list[dict[str, str]] = []

    if smart["simulated"]:
        issues.append(
            {
                "severity": "INFO",
                "title": "Simulated SMART data",
                "detail": smart.get("note", "Real nvme-cli data was not available."),
            }
        )
    if smart["warnings"]:
        issues.append(
            {
                "severity": "HIGH",
                "title": "NVMe critical warning bit set",
                "detail": "; ".join(smart["warnings"]),
            }
        )
    if smart["temperature_status"] != "NORMAL":
        issues.append(
            {
                "severity": "CRITICAL" if smart["temperature_status"] == "CRITICAL" else "MEDIUM",
                "title": "Temperature is elevated",
                "detail": f"{smart['temperature_c']} C reported by SMART.",
            }
        )
    if smart["spare_status"] == "LOW":
        issues.append(
            {
                "severity": "HIGH",
                "title": "Available spare is below threshold",
                "detail": f"{smart['available_spare_pct']}% spare, threshold {smart['spare_threshold_pct']}%.",
            }
        )
    if smart["endurance_status"] != "OK":
        issues.append(
            {
                "severity": "HIGH" if smart["endurance_status"] == "WARNING" else "CRITICAL",
                "title": "Endurance is near or past rated life",
                "detail": f"{smart['percent_used']}% used.",
            }
        )
    if smart["media_errors"] > 0 or smart["error_log_entries"] > 0:
        issues.append(
            {
                "severity": "CRITICAL",
                "title": "Device reported media or error log entries",
                "detail": f"media_errors={smart['media_errors']}, error_log_entries={smart['error_log_entries']}.",
            }
        )

    for event in dmesg_events:
        issues.append(
            {
                "severity": event["severity"],
                "title": f"Kernel log event: {event['category']}",
                "detail": event["message"],
            }
        )

    return issues


def render_report(smart: dict[str, Any], dmesg_events: list[dict[str, str]], issues: list[dict[str, str]]) -> str:
    """Create a compact Markdown report that is easy to paste into GitHub."""
    lines = [
        "# NVMe Health Report",
        "",
        f"- Generated: {datetime.now().isoformat(timespec='seconds')}",
        f"- Device: `{smart['device']}`",
        f"- Data source: {smart['source']}",
        f"- Overall status: **{smart['status']}**",
        "",
        "## SMART Summary",
        "",
        f"- Temperature: {smart['temperature_c']} C ({smart['temperature_status']})",
        f"- Available spare: {smart['available_spare_pct']}% (threshold {smart['spare_threshold_pct']}%)",
        f"- Percent used: {smart['percent_used']}% ({smart['endurance_status']})",
        f"- Media errors: {smart['media_errors']}",
        f"- Error log entries: {smart['error_log_entries']}",
        f"- Unsafe shutdowns: {smart['unsafe_shutdowns']}",
        "",
        "## Kernel Log Summary",
        "",
        f"- Storage events found: {len(dmesg_events)}",
        "",
        "## Issues",
        "",
    ]

    if issues:
        for issue in issues:
            lines.append(f"- **{issue['severity']}**: {issue['title']} - {issue['detail']}")
    else:
        lines.append("- No issues found.")

    return "\n".join(lines) + "\n"


def run_health_check(device: str, report_path: Optional[str] = None) -> tuple[dict[str, Any], list[dict[str, str]], str]:
    """Run the full health check and optionally write a Markdown report."""
    smart = load_smart_data(device)
    dmesg_events = collect_dmesg_events()
    issues = classify(smart, dmesg_events)
    report = render_report(smart, dmesg_events, issues)

    if report_path:
        path = Path(report_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(report, encoding="utf-8")

    return smart, issues, report


def main() -> int:
    parser = argparse.ArgumentParser(description="Minimal NVMe health check and log triage")
    parser.add_argument("--device", default="/dev/nvme0n1", help="Device path to inspect")
    parser.add_argument("--report", default="reports/latest_health_report.md", help="Markdown report path")
    args = parser.parse_args()

    smart, issues, _report = run_health_check(args.device, args.report)

    print("NVMe Health Check")
    print(f"Device: {smart['device']}")
    print(f"Source: {smart['source']}")
    print(f"Status: {smart['status']}")
    print(f"Temperature: {smart['temperature_c']} C")
    print(f"Percent used: {smart['percent_used']}%")
    print(f"Media errors: {smart['media_errors']}")
    print(f"Issues: {len(issues)}")
    print(f"Report: {args.report}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
