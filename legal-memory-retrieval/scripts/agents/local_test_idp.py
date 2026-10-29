"""A local identity provider for development checks of agent OAuth (plan 35): OpenID discovery, JWKS, and
GET /mint?sub=…&aud=… which signs a fresh ID token. Never for production. Usage: python scripts/agents/local_test_idp.py 8097
"""
import json, sys, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jose import jwk, jwt

PORT = int(sys.argv[1])
ISS = f"http://127.0.0.1:{PORT}"
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
PUB = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
J = {k: (v.decode() if isinstance(v, bytes) else v) for k, v in jwk.construct(PUB, "RS256").to_dict().items()}
J.update(kid="live1", use="sig")

class H(BaseHTTPRequestHandler):
    def _json(self, obj):
        b = json.dumps(obj).encode(); self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/.well-known/openid-configuration":
            return self._json({"issuer": ISS, "authorization_endpoint": ISS + "/auth", "token_endpoint": ISS + "/token", "jwks_uri": ISS + "/jwks"})
        if u.path == "/jwks":
            return self._json({"keys": [J]})
        if u.path == "/mint":
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            now = int(time.time())
            tok = jwt.encode({"iss": ISS, "sub": q["sub"], "aud": q.get("aud", "desktop-assistant-app"), "azp": q.get("aud", "desktop-assistant-app"),
                              "iat": now, "exp": now + 3600, "jti": uuid.uuid4().hex}, PEM, algorithm="RS256", headers={"kid": "live1"})
            return self._json({"id_token": tok})
        self.send_response(404); self.end_headers()
    def log_message(self, *a): pass

if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
