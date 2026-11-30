import os
import json
import asyncio
from contextvars import ContextVar
from .config import API_DATA_FILE

current_api_fmt = ContextVar("current_api_fmt", default=None)

class SmartAPIController:
    def __init__(self, mode='sms'):
        self.mode = mode.lower()
        if self.mode in ['sms', 'call', 'email']:
            self.api_data_file = f"api_learning_data_{self.mode}.json"
        else:
            self.api_data_file = API_DATA_FILE
        self.learning_data = self.load_learning_data()
        self.formats = ['raw', '880', '+880']
        self.exploring = {}
        self.format_queue = {}
        self.cooldowns = {}

    def load_learning_data(self):
        if os.path.exists(self.api_data_file):
            try:
                with open(self.api_data_file, "r") as f:
                    return json.load(f)
            except:
                pass
        return {}

    def save_learning_data(self):
        with open(self.api_data_file, "w") as f:
            json.dump(self.learning_data, f, indent=4)

    def get_format(self, api_name):
        if api_name in self.cooldowns:
            if asyncio.get_event_loop().time() < self.cooldowns[api_name]:
                return None
            else:
                del self.cooldowns[api_name]

        if api_name in self.learning_data:
            return self.learning_data[api_name]['best_format']

        if api_name not in self.exploring:
            import random
            f_list = self.formats.copy()
            random.shuffle(f_list)
            self.format_queue[api_name] = f_list
            self.exploring[api_name] = True

        if api_name in self.format_queue and self.format_queue[api_name]:
            return self.format_queue[api_name].pop(0)
        else:
            return 'raw'

    def report_result(self, api_name, format_used, success, status_code):
        if success and status_code in [200, 201]:
            self.learning_data[api_name] = {'best_format': format_used}
            self.save_learning_data()
            self.exploring.pop(api_name, None)
            self.format_queue.pop(api_name, None)
        elif status_code == 429:
            self.cooldowns[api_name] = asyncio.get_event_loop().time() + 300
            self.exploring.pop(api_name, None)
            self.format_queue.pop(api_name, None)

    def is_blocked(self, api_name):
        if api_name in self.cooldowns:
            if asyncio.get_event_loop().time() < self.cooldowns[api_name]:
                return True
            else:
                del self.cooldowns[api_name]
        return False

def smart_api(func):
    async def wrapper(self, *args, **kwargs):
        parts = func.__name__.split('___')
        if len(parts) > 1:
            api_id = parts[0].replace('api_', '').upper()
            api_name_part = parts[1].replace('_', ' ').title()
            display_name = f'{api_id} - {api_name_part}'
        else:
            display_name = func.__name__

        if self.smart.is_blocked(display_name):
            return False
            
        fmt = self.smart.get_format(display_name)
        original_target = self.target
        from .formatter import NumberFormatter
        self.target = NumberFormatter.format(original_target, fmt)
        
        token = current_api_fmt.set(fmt)
        try:
            result = await func(self, *args, **kwargs)
            return result
        finally:
            self.target = original_target
            current_api_fmt.reset(token)
    return wrapper
