class NumberFormatter:
    @staticmethod
    def format(number, format_type):
        if len(number) == 11 and number.startswith('0'):
            if format_type == 'no_zero': return number[1:]
            if format_type == '880': return '88' + number
            if format_type == '+880': return '+88' + number
        return number
