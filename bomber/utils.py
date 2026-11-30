import os
import random
import string
import re
from .config import R, G, Y, B, P, C, W, github
from .branding import VERSION, CREATOR, FACEBOOK, verify_branding

def clear():
    os.system('cls' if os.name == 'nt' else 'clear')

def banner():
    verify_branding()
    placeholders = [R, G, C, Y, P, B]
    sc = random.choice(placeholders)
    logo = rf'''{sc}                                                    
                     _.:._
                   ."\ | /".
{R}.,__              "=.\:/.="              {R}__,.
 {R}"=.`"=._{G}            /^\            {R}_.="`.="
   ".'.'."{B}=.=.=.=.-,/   \,-{B}.=.=.=.=".{sc}'.'."
     `~.`.{P}`.`.`.`.`.     .'.'.'.'.'.'{sc}.~`
         `~.`` {P}` `{sc}.`.\   /.'{P}.' ' ''{sc}.~`
             `=.-~~-._ ) ( _.-~~-.=`
                     `\ /`
                      ( )
                       Y

{R}SMS/Call{W} {G}Bombing{W}, and {G}Smart Learning{W}, and {G}Dynamic Payload{W} with {G}Stealth Mode{W}.
'''
    print(logo)
    
    print(f'{G}[+] {C}Version     : {W}{VERSION}')
    print(f'{G}[+] {C}Created By  : {W}{CREATOR}')
    print(f'{G}[+] {C}Facebook    : {W}{FACEBOOK}')
    print(f'{G}[+] {C}Github      : {W}{github}')
    print(f'____________________________________________________________________________\n')
    print(f'{B}[~] {R}Note :{G} Smart Learning system enabled. API formats will be learned automatically.{W}\n')

def generate_dynamic_ua():
    platforms = ['Windows', 'Android', 'iOS', 'macOS', 'Linux']
    platform = random.choice(platforms)
    chrome_v = f"{random.randint(130, 135)}.0.{random.randint(6000, 7000)}.{random.randint(10, 150)}"
    webkit_v = "537.36"
    
    import re
    if platform == 'Windows':
        win_v = random.choice(['10.0', '11.0'])
        arch = random.choice(['Win64; x64', 'WOW64'])
        return f"Mozilla/5.0 (Windows NT {win_v}; {arch}) AppleWebKit/{webkit_v} (KHTML, like Gecko) Chrome/{chrome_v} Safari/{webkit_v}"
    elif platform == 'Android':
        android_v = random.randint(11, 15)
        model = random.choice(['SM-S928B', 'SM-G991B', 'Pixel 8 Pro', 'Pixel 9 Pro XL', 'Xiaomi 14 Ultra', 'CPH2451', 'M2101K6G'])
        return f"Mozilla/5.0 (Linux; Android {android_v}; {model}) AppleWebKit/{webkit_v} (KHTML, like Gecko) Chrome/{chrome_v} Mobile Safari/{webkit_v}"
    elif platform == 'iOS':
        ios_v = random.choice(['16_6', '17_4_1', '17_5', '18_0', '18_1'])
        device = random.choice(['iPhone', 'iPad'])
        return f"Mozilla/5.0 ({device}; CPU iPhone OS {ios_v} like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/{ios_v.split('_')[0]}.0 Mobile/15E148 Safari/604.1"
    elif platform == 'macOS':
        mac_v = random.choice(['10_15_7', '11_6', '12_5', '13_4', '14_1'])
        return f"Mozilla/5.0 (Macintosh; Intel Mac OS X {mac_v}) AppleWebKit/{webkit_v} (KHTML, like Gecko) Chrome/{chrome_v} Safari/{webkit_v}"
    else:
        return f"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/{webkit_v} (KHTML, like Gecko) Chrome/{chrome_v} Safari/{webkit_v}"

def get_random_name():
    return ''.join(random.choices(string.ascii_letters, k=8))

def get_random_email():
    return f"{get_random_name()}@gmail.com"

def get_random_phone():
    return "01" + "".join(random.choices(string.digits, k=9))

def validate_phone_number(phone: str) -> bool:
    """Validates phone number format (e.g. Bangladeshi 11-digit numbers starting with 01 or international)."""
    if not phone or not isinstance(phone, str):
        return False
    cleaned = re.sub(r'\D', '', phone)
    # Bangladeshi numbers typically 11 digits starting with 01, or 13 digits with 880
    if len(cleaned) == 11 and cleaned.startswith('01'):
        return True
    if len(cleaned) == 13 and cleaned.startswith('8801'):
        return True
    if len(cleaned) >= 10:
        return True
    return False

def sanitize_input(input_str: str) -> str:
    """Sanitizes user input by removing potentially dangerous characters."""
    if not isinstance(input_str, str):
        return ""
    # Strip non-alphanumeric and standard punctuation needed for numbers/targets
    return re.sub(r'[^\w\+\-\.\@]', '', input_str.strip())

