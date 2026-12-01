class NumberFormatter:
    @staticmethod
    def format(number, format_type):
        if not number:
            return ""
        s = str(number).strip()
        fmt = str(format_type or "AS_IS").strip().upper()
        if s.startswith("+880") and len(s) == 14 and s[4:].isdigit():
            s = "0" + s[4:]
        elif s.startswith("880") and len(s) == 13 and s[3:].isdigit():
            s = "0" + s[3:]
        if len(s) == 11 and s.startswith('0'):
            if fmt in ['NO_ZERO', 'REMOVE_LEADING_ZERO', 'REMOVE_LEADING_ZERO_AND_880']:
                return s[1:]
            if fmt in ['880', 'WITH_880']:
                return '88' + s
            if fmt in ['+880', 'WITH_PLUS_88', 'WITH_PLUS_880']:
                return '+88' + s
            if fmt in ['RAW', 'AS_IS']:
                return s
        return s


