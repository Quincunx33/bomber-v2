import os
import json
import logging
from .config import DATA_FILE, G, R, Y, C, W

def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r") as f:
            return json.load(f)
    return {"saved_numbers": {}, "settings": {"stealth_mode": False, "external_only": False}}

def save_data(data):
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=4)

def save_number(name, number):
    data = load_data()
    data["saved_numbers"][name] = number
    save_data(data)
    logging.info(f"{G}[✓] Number saved successfully!{W}")

def list_saved_numbers():
    data = load_data()
    numbers = data.get("saved_numbers", {})
    if not numbers:
        print(f"{R}[!] No saved numbers found.{W}")
        input(f"\n{C}Press Enter to return...{W}")
        return None
    
    print(f"\n{Y}--- Saved Numbers ---{W}")
    keys = list(numbers.keys())
    for i, name in enumerate(keys, 1):
        print(f"{C}[{i}] {name}: {numbers[name]}{W}")
    
    choice = input(f"\n{Y}[?] Select a number (or 'b' to go back): {W}")
    if choice.lower() == 'b':
        return None
    
    try:
        idx = int(choice) - 1
        if 0 <= idx < len(keys):
            return numbers[keys[idx]]
    except:
        pass
    return None
