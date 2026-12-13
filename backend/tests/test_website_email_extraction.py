import unittest
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import urlparse

import requests

from scraper import contact_extractor, website_analyzer


class WebsiteEmailExtractionTests(unittest.TestCase):
    def test_extracts_visible_encoded_mailto_and_obfuscated_addresses(self):
        page = """<html><body>
        <a href="mailto:">empty</a>
        <a href="mailto:?subject=hello">empty query</a>
        <p>logo@2x.png real@firm.com</p>
        <p>sales [at] examplebiz [dot] com</p>
        <a href="mailto:info%40otherbiz.com?subject=hello">Contact</a>
        <script type="application/ld+json">{"email":"team@jsonbiz.com"}</script>
        </body></html>"""
        emails = website_analyzer.clean_emails(contact_extractor.extract(page)["emails"])
        self.assertEqual(emails, ["info@otherbiz.com", "real@firm.com", "sales@examplebiz.com", "team@jsonbiz.com"])

    def test_fetch_sites_collects_each_concurrent_result_and_callback(self):
        sites = [
            {"url": "https://one.example", "reachable": True, "emails": ["a@one.example"]},
            {"url": "https://two.example", "reachable": True, "emails": ["b@two.example"]},
            {"url": "https://three.example", "reachable": False, "error": "timeout"},
        ]
        # Keyed by URL: worker threads call fetch_site in any order, so a list
        # side_effect handed results to the wrong URL about half the time.
        by_url = {site["url"]: site for site in sites}
        with patch.object(website_analyzer, "fetch_site", side_effect=lambda url: by_url[url]):
            progress = []
            results = website_analyzer.fetch_sites([site["url"] for site in sites], progress=lambda *args: progress.append(args))
        self.assertEqual([site["url"] for site in results], [site["url"] for site in sites])
        self.assertEqual(len(progress), 3)
        self.assertEqual(progress[-1][1], 3)

    def test_static_crawl_keeps_source_pages_categories_and_deduplicates(self):
        pages = {
            "/": """<html><body><h1>Example Business</h1><p>info@samplebiz.test</p>
                <a href='/contact'>Contact</a></body></html>""",
            "/contact": """<html><body><a href='mailto:sales@samplebiz.test'>Sales</a>
                <p>info@samplebiz.test</p><p>jane.doe [at] samplebiz [dot] test</p></body></html>""",
        }

        class Response:
            status_code = 200
            headers = {"content-type": "text/html; charset=utf-8"}

            def __init__(self, url, body):
                self.url, self.text = url, body

        class Session:
            headers = {}

            def get(self, url, **_kwargs):
                path = urlparse(url).path.rstrip("/") or "/"
                if path == "/robots.txt":
                    response = Response(url, "User-agent: *\nAllow: /")
                    response.status_code = 200
                    response.headers = {"content-type": "text/plain"}
                    return response
                if path not in pages:
                    response = Response(url, "")
                    response.status_code = 404
                    return response
                return Response(url, pages[path])

        with patch.object(website_analyzer, "ALLOW_PRIVATE_HOSTS", True), patch.object(website_analyzer, "_ROBOTS_CACHE", {}):
            result = website_analyzer.fetch_site("https://samplebiz.test", session=Session())

        self.assertTrue(result["reachable"], result)
        candidates = {item["email"]: item for item in result["email_candidates"]}
        self.assertEqual(set(candidates), {"info@samplebiz.test", "sales@samplebiz.test", "jane.doe@samplebiz.test"})
        self.assertEqual(candidates["sales@samplebiz.test"]["category"], "sales")
        self.assertEqual(candidates["jane.doe@samplebiz.test"]["category"], "named_contact")
        self.assertEqual(candidates["info@samplebiz.test"]["source_urls"], [
            "https://samplebiz.test", "https://samplebiz.test/contact",
        ])
        self.assertTrue(all(item["syntax_valid"] for item in candidates.values()))
        self.assertTrue(all(item["verification_status"] == "not_independently_verified" for item in candidates.values()))
        self.assertEqual(set(result["emails"]), set(candidates))

    def test_javascript_fallback_is_only_used_for_app_shells_and_returns_source(self):
        class Response:
            status_code = 200
            headers = {"content-type": "text/html; charset=utf-8"}

            def __init__(self, url, body):
                self.url, self.text = url, body

        class Session:
            headers = {}

            def get(self, url, **_kwargs):
                if urlparse(url).path == "/robots.txt":
                    response = Response(url, "User-agent: *\nAllow: /")
                    response.status_code = 200
                    response.headers = {"content-type": "text/plain"}
                    return response
                response = Response(url, "")
                response.status_code = 404
                return response

        rendered_html = "<html><body><main><a href='mailto:hello@rendered.test'>Email</a></main></body></html>"
        render_call = []

        def render(urls, base_url, limit, _session):
            render_call.append((urls, limit))
            return [website_analyzer._page(urls[0], rendered_html)], ""

        with patch.object(website_analyzer, "ALLOW_PRIVATE_HOSTS", True), patch.object(website_analyzer, "_ROBOTS_CACHE", {}), patch.object(website_analyzer, "_render_dynamic_pages", side_effect=render):
            shell = Session()
            # The homepage looks like a bundled single-page application.
            original_get = shell.get

            def get_shell(url, **kwargs):
                if urlparse(url).path in {"", "/"}:
                    return Response(url, '<html><main id="app"></main><script type="module" src="/assets/main.js"></script></html>')
                return original_get(url, **kwargs)

            shell.get = get_shell
            result = website_analyzer.fetch_site("https://rendered.test", session=shell)

        self.assertTrue(render_call)
        self.assertTrue(result["javascript_rendered"])
        self.assertEqual(result["emails"], ["hello@rendered.test"])
        self.assertEqual(result["email_candidates"][0]["source_url"], "https://rendered.test")

    def test_real_playwright_renders_an_email_inserted_by_javascript(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                if self.path.split("?", 1)[0] != "/":
                    self.send_response(404)
                    self.end_headers()
                    return
                body = b"""<!doctype html><html><body><main id='app'>Loading</main>
                    <script>const address = 'hello' + '@' + 'js-rendered.test'; document.querySelector('#app').textContent = 'Reach us at ' + address;</script>
                    </body></html>"""
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/"
        try:
            browser_path = os.path.join(os.path.expanduser("~"), "AppData", "Local", "ms-playwright")
            with patch.dict(os.environ, {"PLAYWRIGHT_BROWSERS_PATH": browser_path}), patch.object(website_analyzer, "ALLOW_PRIVATE_HOSTS", True), patch.object(website_analyzer, "_ROBOTS_CACHE", {}), patch.object(website_analyzer, "_robots_allowed", return_value=True):
                result = website_analyzer.fetch_site(url)
        finally:
            server.shutdown()
            server.server_close()

        self.assertTrue(result["reachable"], result)
        self.assertTrue(result["javascript_rendered"], result)
        self.assertIn("hello@js-rendered.test", result["emails"])
        self.assertEqual(result["email_candidates"][0]["source_url"], url)

    def test_static_no_email_does_not_start_browser_and_failure_is_reported(self):
        class Response:
            status_code = 200
            headers = {"content-type": "text/html; charset=utf-8"}

            def __init__(self, url, body="<html><body><h1>Business</h1><form><input type='email'><button>Contact us</button></form></body></html>"):
                self.url, self.text = url, body

        class Session:
            headers = {}

            def get(self, url, **_kwargs):
                if urlparse(url).path == "/robots.txt":
                    response = Response(url, "User-agent: *\nAllow: /")
                    response.status_code = 200
                    response.headers = {"content-type": "text/plain"}
                    return response
                return Response(url)

        with patch.object(website_analyzer, "ALLOW_PRIVATE_HOSTS", True), patch.object(website_analyzer, "_ROBOTS_CACHE", {}), patch.object(website_analyzer, "_render_dynamic_pages") as render:
            result = website_analyzer.fetch_site("https://static.test", session=Session())
        self.assertTrue(result["reachable"])
        self.assertEqual(result["email_candidates"], [])
        render.assert_not_called()

        not_found = Session()
        def missing(_url, **_kwargs):
            response = Response("https://missing.test/")
            response.status_code = 404
            return response
        not_found.get = missing
        with patch.object(website_analyzer, "ALLOW_PRIVATE_HOSTS", True), patch.object(website_analyzer, "_ROBOTS_CACHE", {}), patch.object(website_analyzer, "_robots_allowed", return_value=True):
            failed_page = website_analyzer.fetch_site("https://missing.test", session=not_found)
        self.assertFalse(failed_page["reachable"])
        self.assertIn("HTTP 404", failed_page["error"])

        timeout = Session()
        def fail(_url, **_kwargs):
            raise requests.Timeout("late")
        timeout.get = fail
        with patch.object(website_analyzer, "ALLOW_PRIVATE_HOSTS", True), patch.object(website_analyzer, "_ROBOTS_CACHE", {}), patch.object(website_analyzer, "_robots_allowed", return_value=True):
            failed = website_analyzer.fetch_site("https://slow.test", session=timeout)
        self.assertFalse(failed["reachable"])
        self.assertEqual(failed["error"], "The website did not respond in time.")

    def test_robots_disallow_is_respected_and_url_redirects_stay_same_site(self):
        class Session:
            headers = {}

            def get(self, url, **_kwargs):
                raise AssertionError(f"Should not fetch disallowed page: {url}")

        with patch.object(website_analyzer, "ALLOW_PRIVATE_HOSTS", True), patch.object(website_analyzer, "_ROBOTS_CACHE", {}), patch.object(website_analyzer, "_robots_allowed", return_value=False):
            denied = website_analyzer.fetch_site("https://blocked.test", session=Session())
        self.assertFalse(denied["reachable"])
        self.assertIn("robots.txt disallows", denied["error"])

        class RedirectResponse:
            status_code = 302
            headers = {"Location": "https://outside.test/"}

        class RedirectSession:
            headers = {}
            calls = 0

            def get(self, url, **_kwargs):
                self.calls += 1
                return RedirectResponse()

        redirect = RedirectSession()
        with patch.object(website_analyzer, "ALLOW_PRIVATE_HOSTS", True), patch.object(website_analyzer, "_ROBOTS_CACHE", {}), patch.object(website_analyzer, "_robots_allowed", return_value=True):
            failed = website_analyzer.fetch_site("https://sample.test", session=redirect)
        self.assertFalse(failed["reachable"])
        self.assertEqual(redirect.calls, 1)
        self.assertIn("redirect left the website", failed["error"])


if __name__ == "__main__":
    unittest.main()
