"""Faux client HTTP rejouant des réponses au format des sources officielles."""
from __future__ import annotations

import io
import json
import re
import zipfile

import httpx


class FakeHttp:
    def __init__(self, routes: list[tuple[str, str, object]]):
        # (méthode, regex d'URL, contenu | callable(url, kwargs) -> contenu | (status, contenu))
        self.routes = routes
        self.calls: list[str] = []
        self.client = httpx.Client()  # cookies (Senate eFD)

    def request(self, method: str, url: str, **kw) -> httpx.Response:
        self.calls.append(f"{method} {url}")
        for m, pattern, body in self.routes:
            if m == method and re.search(pattern, url):
                if callable(body):
                    body = body(url, kw)
                status = 200
                if isinstance(body, tuple):
                    status, body = body
                headers = {}
                if isinstance(body, (dict, list)):
                    body = json.dumps(body).encode()
                    headers["content-type"] = "application/json"
                elif isinstance(body, str):
                    body = body.encode()
                return httpx.Response(status, content=body, headers=headers, request=httpx.Request(method, url))
        return httpx.Response(404, content=b"not found", request=httpx.Request(method, url))

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def post(self, url, **kw):
        return self.request("POST", url, **kw)

    def close(self):
        pass


def make_pdf(lines: list[str]) -> bytes:
    """PDF texte minimal (une ligne de texte par ligne), lisible par pdfplumber."""
    def esc(s: str) -> str:
        s = s.replace("\u2022", "-").encode("latin-1", "replace").decode("latin-1")
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    stream = "BT /F1 9 Tf 12 TL 30 800 Td\n" + "\n".join(f"({esc(l)}) Tj T*" for l in lines) + "\nET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1"))
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def make_zip(name: str, content: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, content)
    return buf.getvalue()
