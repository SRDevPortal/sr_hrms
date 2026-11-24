"""Plain-text display labels for rich-text Holiday descriptions."""
from html.parser import HTMLParser


class _HolidayText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.hidden += 1
        elif tag in ('br', 'p', 'div', 'li') and not self.hidden:
            self.parts.append(' ')

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.hidden = max(0, self.hidden - 1)
        elif tag in ('p', 'div', 'li') and not self.hidden:
            self.parts.append(' ')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def holiday_label(value):
    parser = _HolidayText()
    parser.feed(str(value or ''))
    parser.close()
    # This is text, not trusted HTML. Consumers must still escape on rendering.
    return ' '.join(''.join(parser.parts).split())
