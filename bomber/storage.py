import json
import logging
import os
import tempfile

from .config import DATA_FILE, G, R, Y, C, W


def _default_data():
    return {"saved_numbers": {}, "settings": {"stealth_mode": False, "external_only": False}}


def _normalise_data(data):
    """Return a safe, schema-compatible data object."""
    if not isinstance(data, dict):
        raise ValueError("Stored data must be a JSON object")

    saved_numbers = data.get("saved_numbers", {})
    settings = data.get("settings", {})
    if not isinstance(saved_numbers, dict) or not isinstance(settings, dict):
        raise ValueError("Invalid saved_numbers/settings structure")

    clean_numbers = {
        str(name): str(number)
        for name, number in saved_numbers.items()
        if isinstance(name, str) and name.strip()
        and isinstance(number, (str, int))
    }
    clean_settings = {
        "stealth_mode": bool(settings.get("stealth_mode", False)),
        "external_only": bool(settings.get("external_only", False)),
    }
    return {"saved_numbers": clean_numbers, "settings": clean_settings}


def load_data():
    """Load persisted data; recover safely from missing or malformed JSON."""
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as file:
            return _normalise_data(json.load(file))
    except FileNotFoundError:
        return _default_data()
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
        logging.warning("Stored data is invalid; defaults will be used: %s", exc)
        return _default_data()
    except OSError:
        logging.exception("Could not read stored data")
        return _default_data()


def save_data(data):
    """Atomically save validated JSON so an interrupted write won't truncate it."""
    clean_data = _normalise_data(data)
    destination = os.path.abspath(DATA_FILE)
    directory = os.path.dirname(destination) or "."
    temp_path = None

    try:
        os.makedirs(directory, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=directory,
            prefix=".bomber-data-", suffix=".tmp", delete=False
        ) as file:
            temp_path = file.name
            json.dump(clean_data, file, indent=4, ensure_ascii=False)
            file.write("\\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_path, destination)
    except OSError:
        logging.exception("Could not save stored data")
        raise
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                logging.warning("Could not remove temporary data file: %s", temp_path)


def save_number(name, number):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Name must be a non-empty string")
    if not isinstance(number, (str, int)) or not str(number).strip():
        raise ValueError("Number must be a non-empty string or integer")

    data = load_data()
    data["saved_numbers"][name.strip()] = str(number).strip()
    save_data(data)
    logging.info("Saved number entry successfully")


def list_saved_numbers():
    data = load_data()
    numbers = data.get("saved_numbers", {})
    if not numbers:
        print(f"{R}[!] No saved numbers found.{W}")
        input(f"\\n{C}Press Enter to return...{W}")
        return None

    print(f"\\n{Y}--- Saved Numbers ---{W}")
    keys = list(numbers.keys())
    for i, name in enumerate(keys, 1):
        print(f"{C}[{i}] {name}: {numbers[name]}{W}")

    choice = input(f"\\n{Y}[?] Select a number (or 'b' to go back): {W}")
    if choice.lower() == 'b':
        return None

    try:
        idx = int(choice) - 1
    except (TypeError, ValueError):
        return None
    return numbers[keys[idx]] if 0 <= idx < len(keys) else None
