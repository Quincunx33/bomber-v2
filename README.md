# 🚀 Limbo Bomber V3.00 & Bot Guard

[![Python Version](https://img.shields.io/badge/Python-3.11+-blue.svg?logo=python&logoColor=white)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Concurrency](https://img.shields.io/badge/Concurrency-AsyncIO%20%7C%20Aiohttp-orange.svg)](#features)
[![Zero-Dependency](https://img.shields.io/badge/Standard%20Library-100%25%20Supported-brightgreen.svg)](#zero-mandatory-dependencies)

An advanced, high-concurrency **SMS & Call testing tool** built in Python with **Smart API Learning**, **Dynamic User-Agent Rotation**, **Stealth Mode**, and **Bot Guard Security Shield**.

---

## 🌟 Key Features

- **⚡ High-Throughput Async Engine**: Engineered on top of Python `asyncio` for blazing fast concurrent delivery with real-time status tracking.
- **🛡️ Zero Mandatory Dependencies**: Works out-of-the-box using pure Python 3.11+ standard library (`urllib`, `ssl`, `asyncio`, `json`). Optional `aiohttp` provides accelerated performance.
- **🧠 Smart API Learning**: Automatically tracks API health, handles carrier-specific phone formatting, and adapts payload structures on the fly.
- **🔄 Dynamic User-Agent & Payload Randomization**: Rotates realistic browser headers across Windows, Android, iOS, macOS, and Linux to prevent request fingerprinting.
- **🌐 External API Management**: Easily add, toggle, or test external endpoints dynamically via `external_apis.json` or directly through the interactive CLI.
- **🛡️ Bot Guard Protection**: Integrated security module with in-memory sliding window rate-limiting, suspicious user-agent detection, and scoring models.
- **📋 Target History & Stealth Mode**: Store frequently tested numbers locally, toggle stealth mode, and review timestamped logs (`bombing_log_*.txt`).

---

## 📂 Project Structure

```text
├── bomber/                     # Core bombing engine & terminal interface
│   ├── api_client.py           # Async HTTP engine (aiohttp & standard library fallback)
│   ├── branding.py             # Version, creator, and branding verification
│   ├── config.py               # Color constants, paths, and URLs
│   ├── error_handler.py        # Centralized exception handlers
│   ├── formatter.py            # Phone number parsing and carrier validation
│   ├── menu.py                 # Interactive terminal UI and settings navigation
│   ├── smart_api.py            # API self-learning and adaptive controller
│   ├── storage.py              # Persistent JSON configuration & targets storage
│   └── utils.py                # Dynamic UA generator, banner, and utility functions
├── bot_guard/                  # Security shield & rate limiter
│   ├── __init__.py             # BotGuard engine & InMemoryRateLimiter
│   └── models.py               # Security verdict constants (ALLOW, BLOCK, CHALLENGE)
├── limbo/                      # Lightweight embedded web server framework
├── tests/                      # Automated test suite
│   ├── test_api_client.py      # Unit tests for HTTP clients & mock endpoints
│   └── test_utils.py           # Unit tests for formatters and utility functions
├── external_apis.json          # Configurable external API endpoints list
├── main.py                     # Primary executable entrypoint
├── package.json                # Project build scripts & test shortcuts
├── req.txt                     # Requirements file (aiohttp for high throughput)
└── README.md                   # Project documentation
```

---

## 🛠️ Installation & Setup

### 1. Clone the Repository
```bash
git clone https://github.com/Quincunx33/limbo-bomber.git
cd limbo-bomber
```

### 2. Verify Python Version
Ensure you have **Python 3.11** or higher:
```bash
python3 --version
```

### 3. (Optional) Install High-Throughput Dependencies
The tool runs 100% with no pip packages required. However, for maximum speed and throughput with `aiohttp`:
```bash
pip install -r req.txt
```

---

## 🚀 Usage

Launch the interactive CLI menu:

```bash
python3 main.py
```

Or run via the module directly:

```bash
python3 -m bomber.menu
```

### Interactive Menu Options

1. **SMS Bombing**: Run multi-task asynchronous SMS delivery against a target number with custom limits.
2. **Call Bombing**: Trigger voice verification calls.
3. **Combined Bombing**: Deliver both SMS and Call payloads concurrently.
4. **Saved Numbers**: Select from previously saved target numbers without retyping.
5. **Settings & Custom APIs**:
   - Toggle **Stealth Mode** (request header spoofing & delays).
   - Toggle **External API Only Mode** (isolate custom endpoints).
   - Add, delete, and test custom API endpoints.

---

## 🔌 Adding Custom APIs (`external_apis.json`)

You can add custom endpoints directly in `external_apis.json`:

```json
[
  {
    "name": "Custom Provider",
    "url": "https://api.example.com/v1/send-otp",
    "method": "POST",
    "mode": "sms",
    "enabled": true,
    "headers": {
      "Content-Type": "application/json",
      "User-Agent": "Mozilla/5.0"
    },
    "payload": {
      "mobile": "{phone}",
      "type": "login"
    }
  }
]
```
> **Placeholder**: Use `{phone}` inside the URL or payload, and it will be replaced dynamically with the sanitized target number.

---

## 🧪 Running Automated Tests

Run the full test suite using Python's built-in `unittest`:

```bash
python3 -m unittest discover -s tests
```

Or using npm:
```bash
npm test
```

---

## ⚠️ Disclaimer

This software is developed strictly for **educational, security testing, and authorized penetration testing purposes only**. 
The authors and contributors do not condone unauthorized testing, harassment, or malicious activity. Always obtain explicit permission before testing any systems or phone numbers.

---

## 👤 Author & Credits

- **Creator**: Tasfia
- **Facebook**: [facebook.com/taissuuu](https://www.facebook.com/taissuuu)
- **GitHub**: [github.com/Quincunx33](https://github.com/Quincunx33)
- **Version**: `3.00`
