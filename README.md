<!--
  Bomber V2 — Project README
  Keep this documentation focused on controlled development and authorized testing.
-->

<div align="center">

# ⚡ BOMBER V2

### ASYNC PYTHON CLI · REQUEST WORKFLOWS · API CONFIGURATION

**A terminal-based Python project for exploring asynchronous HTTP workflows in controlled environments.**

<br/>

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![AsyncIO](https://img.shields.io/badge/Async-asyncio-6B8E23?style=for-the-badge)
![CLI](https://img.shields.io/badge/Interface-CLI-222222?style=for-the-badge&logo=windowsterminal&logoColor=white)
![License](https://img.shields.io/badge/Use-Authorized%20Testing-orange?style=for-the-badge)

<br/>

[**Repository**](https://github.com/Quincunx33/bomber-v2) · [**Report an Issue**](https://github.com/Quincunx33/bomber-v2/issues)

</div>

---

## ◈ About

**Bomber V2** is a Python command-line application built around asynchronous HTTP request handling, configurable API definitions, and local terminal utilities.

The project brings together an interactive CLI, an async transport layer, configuration management, local state storage, and a small test suite in one repository.

> **Responsible-use notice**
>
> This codebase contains functionality that can initiate SMS-, call-, or email-related requests. Use it only with local mocks, sandbox services, or systems and endpoints you are explicitly authorized to test. Never use it to send unsolicited communications, trigger OTPs for other people, harass recipients, or disrupt third-party services.

## ◈ Highlights

<table>
<tr>
<td width="50%" valign="top">

### ⚙️ Async Request Layer
Asynchronous request handling with optional `aiohttp` support and a standard-library transport fallback.

</td>
<td width="50%" valign="top">

### 🧩 API Configuration
JSON-based API definitions and local configuration management for controlled test setups.

</td>
</tr>
<tr>
<td width="50%" valign="top">

### 🧠 Smart API Controller
Tracks request-format preferences and temporary cooldown state.

</td>
<td width="50%" valign="top">

### 🖥️ Interactive CLI
Terminal menus, settings, local utilities, and a simple command-line entry point.

</td>
</tr>
<tr>
<td width="50%" valign="top">

### 💾 Local Storage
JSON-backed application state and saved local test data.

</td>
<td width="50%" valign="top">

### 🧪 Unit Tests
A test suite covering selected API-client and utility behavior.

</td>
</tr>
</table>

## ◈ Built With

| Technology | Role |
|:--|:--|
| **Python 3.11+** | Main runtime |
| **asyncio** | Asynchronous task coordination |
| **aiohttp** | Optional asynchronous HTTP transport |
| **urllib** | Standard-library HTTP fallback |
| **JSON** | API definitions and local state |
| **unittest** | Automated tests |

## ◈ Project Layout

```text
bomber-v2/
│
├── bomber/
│   ├── api_client.py       # Async request layer
│   ├── branding.py         # CLI branding
│   ├── config.py           # Application configuration
│   ├── error_handler.py    # Error handling
│   ├── formatter.py        # Input formatting
│   ├── menu.py             # Interactive terminal menus
│   ├── smart_api.py        # API state and format controller
│   ├── storage.py          # Local JSON storage
│   └── utils.py            # Shared utilities
│
├── tests/
│   ├── test_api_client.py
│   └── test_utils.py
│
├── external_apis.json      # API definitions; review before use
├── main.py                 # CLI entry point
├── metadata.json
├── package.json
└── requirements.txt
```

## ◈ Getting Started

### 1. Requirements

- Python **3.11 or newer**
- pip
- Git

### 2. Clone

```bash
git clone https://github.com/Quincunx33/bomber-v2.git
cd bomber-v2
```

### 3. Install dependencies

```bash
python3 -m pip install -r requirements.txt
```

### 4. Run the tests

```bash
python3 -m unittest discover -s tests -v
```

Python is the application runtime. The npm scripts in `package.json` are optional convenience shortcuts.

## ◈ Configuration & Safety

Before running any integration test:

- Inspect the API definitions in `external_apis.json`.
- Replace external endpoints with local mock or authorized sandbox endpoints.
- Use synthetic test data and recipient values.
- Keep credentials and private tokens out of source control.
- Respect service terms, privacy, rate limits, and applicable laws.

For safe development, a local mock server is the preferred environment for validating request formatting and response handling.

## ◈ Roadmap

- [ ] Expand unit-test coverage
- [ ] Add isolated mock-server integration tests
- [ ] Improve configuration validation and error messages
- [ ] Document each module and its public interfaces

## ◈ Contributing

Suggestions and bug reports are welcome through [GitHub Issues](https://github.com/Quincunx33/bomber-v2/issues).

When contributing, keep changes focused, add tests where practical, and do not add credentials or unauthorized third-party endpoints.

---

<div align="center">

### Built with Python. Designed for the terminal.

**BOMBER V2** · Version 3.00

Maintained by **Tasfia**

[GitHub Repository](https://github.com/Quincunx33/bomber-v2)

</div>
