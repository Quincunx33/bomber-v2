import os
import json
import asyncio
import logging
from .config import G, R, Y, B, C, W, EXTERNAL_APIS_FILE
from .utils import clear, banner
from .storage import load_data, save_data, save_number, list_saved_numbers
from .api_client import AsyncBomber, aiohttp, _StdlibClientSession
from .error_handler import setup_global_exception_handler


async def settings_menu():
    while True:
        clear()
        banner()
        data = load_data()
        settings = data.get("settings", {})

        stealth_status = f"{G}ON{W}" if settings.get("stealth_mode") else f"{R}OFF{W}"
        external_only_status = f"{G}ON{W}" if settings.get("external_only") else f"{R}OFF{W}"

        print(f"{Y}--- Settings ---{W}")
        print(f"{C}[1] Stealth Mode: {stealth_status}")
        print(f"{C}[2] External API Only: {external_only_status} {Y}(Disable Internal APIs){W}")
        print(f"{C}[3] Clear Saved Numbers")
        print(f"{C}[4] Manage External APIs")
        print(f"{C}[B] Back to Main Menu")

        choice = input(f"\n{Y}[?] Select Option: {W}").lower()

        if choice == '1':
            settings["stealth_mode"] = not settings.get("stealth_mode")
        elif choice == '2':
            settings["external_only"] = not settings.get("external_only")
        elif choice == '3':
            confirm = input(f"{R}[!] Are you sure you want to clear all saved numbers? (y/n): {W}").lower()
            if confirm == 'y':
                data["saved_numbers"] = {}
                logging.info(f"{G}[✓] All numbers cleared!{W}")
                await asyncio.sleep(1)
        elif choice == '4':
            await manage_external_apis()
        elif choice == 'b':
            break

        data["settings"] = settings
        save_data(data)


async def manage_external_apis():
    file_path = EXTERNAL_APIS_FILE
    while True:
        clear()
        banner()
        if os.path.exists(file_path):
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    apis = json.load(f)
            except Exception:
                apis = []
        else:
            apis = []

        print(f"{Y}--- External API Management ---{W}")
        if not apis:
            print(f"{R}[!] No external APIs configured.{W}")
        else:
            for i, api in enumerate(apis, 1):
                status = f"{G}[Connected]{W}" if api.get("enabled", True) else f"{R}[Disconnected]{W}"
                print(f"{C}[{i}] {api.get('name')} {status}")
                print(f"    {W}URL: {api.get('url')}")
                print(f"    {W}Method: {api.get('method')} | Mode: {api.get('mode', 'sms')}")
                if api.get("payload"):
                    print(f"    {W}Payload: {json.dumps(api.get('payload'))}")
                print("-" * 40)

        print(f"{G}[A] Add New API")
        print(f"{R}[D] Delete API")
        print(f"{Y}[T] Toggle Connect/Disconnect")
        print(f"{B}[B] Back")

        choice = input(f"{Y}[?] Select Option: {W}").lower()

        if choice == 'a':
            name = input(f"{C}[?] API Name: {W}")
            url = input(f"{C}[?] API URL (use {{phone}} for target): {W}")
            method = input(f"{C}[?] Method (GET/POST, default POST): {W}").upper() or "POST"
            mode = input(f"{C}[?] Mode (sms/call, default sms): {W}").lower() or "sms"

            payload = {}
            if method == "POST":
                print(f"{Y}[*] Enter JSON payload (e.g. {{\"phone\": \"{{phone}}\"}}). Leave empty for none.{W}")
                p_input = input(f"{C}[?] Payload: {W}")
                if p_input:
                    try:
                        payload = json.loads(p_input)
                    except Exception:
                        print(f"{R}[!] Invalid JSON. Using empty payload.{W}")

            apis.append({
                "name": name,
                "url": url,
                "method": method,
                "mode": mode,
                "payload": payload,
                "enabled": True,
            })
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(apis, f, indent=4)
            print(f"{G}[✓] API Added!{W}")
            await asyncio.sleep(1)

        elif choice == 'd':
            if not apis:
                continue
            idx = input(f"{R}[?] Enter API number to delete: {W}")
            try:
                idx = int(idx) - 1
                if 0 <= idx < len(apis):
                    del apis[idx]
                    with open(file_path, "w", encoding="utf-8") as f:
                        json.dump(apis, f, indent=4)
                    print(f"{G}[✓] API Deleted!{W}")
                else:
                    print(f"{R}[!] Invalid number.{W}")
            except Exception:
                pass
            await asyncio.sleep(1)

        elif choice == 't':
            if not apis:
                continue
            idx = input(f"{Y}[?] Enter API number to toggle: {W}")
            try:
                idx = int(idx) - 1
                if 0 <= idx < len(apis):
                    apis[idx]["enabled"] = not apis[idx].get("enabled", True)
                    with open(file_path, "w", encoding="utf-8") as f:
                        json.dump(apis, f, indent=4)
                    status = "Connected" if apis[idx]["enabled"] else "Disconnected"
                    print(f"{G}[✓] API {status}!{W}")
                else:
                    print(f"{R}[!] Invalid number.{W}")
            except Exception:
                pass
            await asyncio.sleep(1)

        elif choice == 'b':
            break


async def main():
    while True:
        clear()
        banner()

        print(f"{Y}[!] For optimal performance and to avoid IP bans, it is highly recommended to use a VPN service.")
        print(f"{Y}[!] Please connect your VPN to a stable location before starting.\n{W}")

        try:
            print(f"{C}[1] SMS Bombing")
            print(f"{C}[2] Call Bombing")
            print(f"{C}[3] Email Bombing")
            print(f"{C}[4] Saved Numbers")
            print(f"{C}[5] Settings & AI Control")
            print(f"{C}[E] Exit Project")
            choice = input(f"\n{Y}[?] Select Mode: {W}").lower()

            if choice == 'e':
                logging.info(f"{G}[✓] Thank you for using SMS Bomber!{W}")
                break

            if choice == '1' or choice == '2':
                mode = 'sms' if choice == '1' else 'call'
                target = input(f"{C}[?] Enter Target Number (e.g. 017xxxxxxxx): {W}")
                if len(target) != 11 or not target.isdigit():
                    logging.error(f"{R}[!] Invalid Number Format!{W}")
                    await asyncio.sleep(2)
                    continue
                save_choice = input(f"{C}[?] Save this number? (y/n): {W}").lower()
                if save_choice == 'y':
                    name = input(f"{C}[?] Enter Name for this number: {W}")
                    save_number(name, target)
            elif choice == '3':
                mode = 'email'
                target = input(f"{C}[?] Enter Target Email: {W}")
                if "@" not in target:
                    logging.error(f"{R}[!] Invalid Email Format!{W}")
                    await asyncio.sleep(2)
                    continue
            elif choice == '4':
                target = list_saved_numbers()
                if not target:
                    continue
                mode_choice = input(f"{C}[?] Select Mode (1: SMS, 2: Call): {W}")
                mode = 'sms' if mode_choice == '1' else 'call'
            elif choice == '5':
                await settings_menu()
                continue
            else:
                logging.error(f"{R}[!] Invalid Choice!{W}")
                await asyncio.sleep(2)
                continue

            limit_input = input(f"{C}[?] Enter Bombing Limit (0 for Unlimited): {W}")
            limit = int(limit_input) if limit_input.isdigit() else 0

            tasks_count_input = input(f"{C}[?] Enter Concurrency Level (Default: 50): {W}")
            tasks_count = int(tasks_count_input) if tasks_count_input.isdigit() else 50

            logging.info(f"\n{Y}[*] Starting {mode.upper()} Bombing on {target} with {tasks_count} concurrent tasks...{W}")
            logging.info(f"{Y}[*] Press Enter to stop and return to menu.\n{W}")

            stop_event = asyncio.Event()
            async with AsyncBomber(target, limit, mode, stop_event, concurrency=tasks_count) as bomber:
                bombing_tasks = [asyncio.create_task(bomber.bomb_task()) for _ in range(tasks_count)]
                input_task = asyncio.create_task(asyncio.to_thread(input, ""))

                bombing_group = asyncio.gather(*bombing_tasks, return_exceptions=True)
                done, pending = await asyncio.wait([bombing_group, input_task], return_when=asyncio.FIRST_COMPLETED)

                bomber.running = False
                stop_event.set()

                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)

                if not input_task.done():
                    input_task.cancel()
                try:
                    await input_task
                except asyncio.CancelledError:
                    pass

            logging.info(f"\n\n{G}[✓] Bombing Stopped!{W}")
            logging.info(f"{G}[+] Total Sent: {bomber.sent}{W}")
            logging.info(f"{R}[-] Total Failed: {bomber.failed}{W}")
            logging.info(f"{Y}[*] Detailed log saved to: {bomber.log_file}{W}")
            print(f"\n{C}Press Enter to return to main menu...{W}")
            input()

        except KeyboardInterrupt:
            logging.info(f"\n\n{R}[!] Use 'Enter' to stop bombing. Press 'Enter' again to exit project.{W}")
            try:
                input()
                break
            except Exception:
                break
        except Exception as e:
            logging.error(f"\n{R}[!] Error: {e}{W}")
            await asyncio.sleep(3)


def main_entry():
    """Entry point for the console script."""
    try:
        setup_global_exception_handler()
        asyncio.run(main())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main_entry()
