# Bomber V2

<p align="center">
  <strong>Python CLI · Async Request Engine · API Configuration</strong>
</p>

<p align="center">
  A command-line Python project for studying asynchronous HTTP workflows, API configuration, and request-handling behavior in controlled test environments.
</p>

---

## Overview

Bomber V2 is a Python-based command-line project built around an asynchronous request layer and configurable API definitions. The repository includes terminal utilities, local JSON storage, API-format learning logic, and automated tests.

**Important:** The codebase includes functionality capable of initiating SMS, call, and email-related requests. Use it only with mock services, systems you own, or endpoints for which you have explicit written authorization. Do not use it to generate unsolicited messages or calls, trigger OTPs for other people, harass recipients, or overload third-party services.

## Components

- **Async request layer** — asynchronous HTTP handling with an optional `aiohttp` client and a standard-library fallback.
- **API configuration** — JSON-based definitions and local configuration management.
- **Smart API controller** — tracks request-format preferences and temporary cooldown state.
- **Terminal interface** — interactive CLI menus and local settings.
- **Local utilities** — formatting, validation, logging, and saved test data.
- **Tests** — unit tests for selected client and utility behavior.

## Technology

| Technology | Purpose |
|---|---|
| Python 3.11+ | Runtime |
| asyncio | Asynchronous task coordination |
| aiohttp | Optional asynchronous HTTP transport |
| urllib | Standard-library HTTP fallback |
| JSON | Local configuration and state |
| unittest | Automated tests |

## Repository Structure

```text
bomber-v2/
├── bomber/
│   ├── api_client.py
│   ├── branding.py
│   ├── config.py
│   ├── error_handler.py
│   ├── formatter.py
│   ├── menu.py
│   ├── smart_api.py
│   ├── storage.py
│   └── utils.py
├── tests/
│   ├── test_api_client.py
│   └── test_utils.py
├── external_apis.json
├── main.py
├── metadata.json
├── package.json
└── requirements.txt
```

## Requirements

- Python 3.11 or newer
- pip
- Dependencies listed in `requirements.txt`

## Setup

Clone the repository and install its Python dependencies:

```bash
git clone https://github.com/Quincunx33/bomber-v2.git
cd bomber-v2
python3 -m pip install -r requirements.txt
```

## Run the Test Suite

Run the included unit tests:

```bash
python3 -m unittest discover -s tests -v
```

The repository also defines npm shortcuts in `package.json`; Python remains the application runtime.

## Configuration & Data

The project uses JSON files for API definitions and local application state. Treat configuration files as executable operational inputs:

- Review every configured endpoint before any testing.
- Prefer local mock endpoints and synthetic test data.
- Keep credentials, tokens, and private values out of committed files.
- Do not add third-party services or real recipient information without explicit authorization.

## Responsible Use

This project is intended for controlled development and authorized testing only. Respect service terms, rate limits, privacy, and applicable laws. Never target people or services without consent. If you are evaluating an integration, use a local mock server or a dedicated sandbox environment.

## Project

- **Repository:** [Quincunx33/bomber-v2](https://github.com/Quincunx33/bomber-v2)
- **Version:** 3.00
- **Maintainer:** Tasfia
