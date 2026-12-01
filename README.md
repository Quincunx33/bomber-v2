# LIMBO BOMBER V2

<p align="center">
  <strong>Async API Client · Smart API Controller · Bot Guard</strong>
</p>

<p align="center">
  A Python command-line project with asynchronous request handling and configurable API management components.
</p>

---

## Overview

Limbo Bomber V2 is a Python CLI project. It contains an asynchronous API client, API configuration and health-management utilities, local storage helpers, and a Bot Guard component for request-risk checks.

## Components

- **Async API Client:** asyncio-based request execution, optional aiohttp support, standard-library fallback, and concurrency controls.
- **Smart API Controller:** API selection, configuration, cooldown tracking, and failure handling.
- **Bot Guard:** suspicious User-Agent checks, risk scoring, allow/block/challenge verdicts, and in-memory rate limiting.
- **CLI:** interactive terminal interface and local configuration utilities.

## Technology

| Technology | Role |
|---|---|
| Python 3.11+ | Runtime |
| AsyncIO | Asynchronous execution |
| aiohttp | Optional asynchronous HTTP client |
| urllib | Standard-library HTTP fallback |
| JSON | Configuration and local data |

## Project Structure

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
├── bot_guard/
│   ├── __init__.py
│   └── models.py
├── tests/
│   ├── test_api_client.py
│   └── test_utils.py
├── external_apis.json
├── main.py
├── package.json
└── requirements.txt
```

## Installation

```bash
git clone https://github.com/Quincunx33/bomber-v2.git
cd bomber-v2
python3 --version
pip install -r requirements.txt
```

## Run

Start the interactive command-line interface:

```bash
python3 main.py
```

Or use the npm shortcut:

```bash
npm start
```

## Tests

```bash
python3 -m unittest discover -s tests
```

Or:

```bash
npm test
```

Compile-check the main Python modules:

```bash
npm run build
```

## Responsible Use

Use this project only with systems, APIs, and test data you own or are explicitly authorized to assess. Do not use it to send unsolicited messages, trigger unwanted calls, harass people, or disrupt third-party services.

## Project

- **GitHub:** [Quincunx33/bomber-v2](https://github.com/Quincunx33/bomber-v2)
- **Creator:** Tasfia
- **Version:** 3.00
