# NVMe Health Check

A minimal Python health-check tool for NVMe SSD validation. It reads NVMe SMART telemetry with `nvme-cli`, scans kernel logs for storage errors when `dmesg` is available, classifies the result, and writes a Markdown report.

The project is intentionally small enough to explain in an interview while still showing the validation workflow used for enterprise SSDs: collect device health, check OS-visible errors, classify risk, and keep a report.

## Features

- Reads `nvme smart-log <device> -o json` on Linux systems with `nvme-cli`.
- Falls back to clearly labeled simulated SMART data when NVMe hardware or `nvme-cli` is unavailable.
- Checks important SMART fields: critical warnings, temperature, available spare, percent used, media errors, and error log entries.
- Parses `dmesg` for NVMe timeouts, aborts, resets, controller disable events, and I/O errors.
- Generates a concise Markdown report in `reports/latest_health_report.md`.
- Includes a small validation test suite.

## Requirements

- Python 3.9+
- No third-party Python packages
- Optional on Linux with real hardware: `nvme-cli`

Install `nvme-cli` on Ubuntu:

```bash
sudo apt install nvme-cli
```

## Run

From this project directory:

```powershell
python nvme_health_check.py
```

To check a specific Linux NVMe device:

```bash
python nvme_health_check.py --device /dev/nvme0n1 --report reports/nvme0n1.md
```

On systems without `nvme-cli`, the tool still runs with simulated data and prints `Source: simulated`.

## Expected Output

```text
NVMe Health Check
Device: /dev/nvme0n1
Source: simulated
Status: HEALTHY
Temperature: 38 C
Percent used: 7%
Media errors: 0
Issues: 1
Report: reports/latest_health_report.md
```

The one issue in simulated mode is informational. It tells the reviewer that real NVMe telemetry was not available.

## Run Validation Tests

```powershell
python -m unittest discover -s tests
```

Expected result:

```text
Ran 3 tests

OK
```

## Project Layout

```text
nvme_health_check.py              Tool, parser, classifier, report generator, and CLI
tests/test_nvme_health_check.py   Minimal validation tests
README.md                        GitHub documentation
INTERVIEW_GUIDE.md               What to say in interviews
BREAK_RUN_ARCHITECTURE.md        How to run, break, and understand the code
```

## Why This Matters

In SSD validation, performance numbers alone are not enough. A benchmark can slow down because of thermal throttling, media errors, controller resets, or firmware timeouts. SMART shows the device's self-reported health, while `dmesg` shows what the Linux kernel observed. Looking at both gives a better triage signal.
