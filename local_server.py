from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from app.local_storage import InMemoryJobRepository, InMemoryJobQueue
from app.web import WebApp


repository = InMemoryJobRepository()
queue = InMemoryJobQueue()

application = WebApp(repository, queue)


class RequestHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.handle_request()

    def do_POST(self) -> None:
        self.handle_request()

    def handle_request(self) -> None:
        content_length = int(
            self.headers.get("Content-Length", "0")
        )

        body = self.rfile.read(content_length).decode("utf-8")

        event = {
            "httpMethod": self.command,
            "path": urlsplit(self.path).path,
            "headers": dict(self.headers),
            "body": body,
            "isBase64Encoded": False,
        }

        response = application.handle(event)
        response_body = response.get("body", "").encode("utf-8")

        self.send_response(response["statusCode"])

        for name, value in response.get("headers", {}).items():
            self.send_header(name, value)

        self.send_header("Content-Length", str(len(response_body)))
        self.end_headers()

        self.wfile.write(response_body)


if __name__ == "__main__":
    server = ThreadingHTTPServer(
        ("127.0.0.1", 8000),
        RequestHandler,
    )

    print("Сервер запущен: http://127.0.0.1:8000")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nСервер остановлен.")
    finally:
        server.server_close()