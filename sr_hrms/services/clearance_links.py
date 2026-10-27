"""Preserve the case in previously issued clearance links across sign-in."""
from urllib.parse import urlencode, urlsplit


def preserve_login_destination(request, response):
    if (request.method not in ('GET', 'HEAD') or request.path != '/app/exit-clearance'
            or response.status_code not in (301, 302, 303, 307, 308)):
        return
    location = urlsplit(response.headers.get('Location', ''))
    case = request.args.get('case')
    if location.netloc or location.path != '/login' or not case or len(case) > 140:
        return
    target = '/app/exit-clearance?' + urlencode({'case': case})
    response.headers['Location'] = '/login?' + urlencode({'redirect-to': target})
    response.headers['Cache-Control'] = 'no-store'
