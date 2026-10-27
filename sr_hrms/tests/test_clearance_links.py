import unittest
from urllib.parse import parse_qs, urlsplit
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request, Response
from sr_hrms.services.clearance_links import preserve_login_destination


class ClearanceLinkTests(unittest.TestCase):
    def test_existing_email_keeps_case_through_login(self):
        request = Request(EnvironBuilder(path='/app/exit-clearance', query_string={'case':'test-case'}).get_environ())
        response = Response(status=301, headers={'Location':'/login?redirect-to=%2Fapp%2Fexit-clearance'})
        preserve_login_destination(request, response)
        target = parse_qs(urlsplit(response.headers['Location']).query)['redirect-to'][0]
        self.assertEqual(target, '/app/exit-clearance?case=test-case')

    def test_unrelated_and_authenticated_responses_unchanged(self):
        for path, status, location in [('/app/other',301,'/login'),('/app/exit-clearance',200,''),('/app/exit-clearance',302,'https://example.invalid/login')]:
            request = Request(EnvironBuilder(path=path, query_string={'case':'test-case'}).get_environ())
            response = Response(status=status, headers={'Location':location})
            preserve_login_destination(request,response)
            self.assertEqual(response.headers['Location'],location)
