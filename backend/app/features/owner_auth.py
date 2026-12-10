"""Single-owner authentication; revocable server-side sessions and CSRF protection."""
import hashlib
import hmac
import secrets
import threading
import time

from fastapi import HTTPException, Request, Response

COOKIE = "perch_session"
SESSION_SECONDS = 12 * 3600


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return f"scrypt:{salt}:{digest.hex()}"


class Auth:
    def __init__(self, store, settings):
        self.store, self.settings = store, settings
        self.encoded = settings.password_hash
        self.auth_version = hashlib.sha256(self.encoded.encode()).hexdigest()
        self.lock = threading.Lock()
        self.failures = []
        if self.encoded:
            parts = self.encoded.split(":")
            if len(parts) != 3 or parts[0] != "scrypt" or len(bytes.fromhex(parts[1])) != 16 or len(bytes.fromhex(parts[2])) != 64:
                raise ValueError("Invalid PERCH_OWNER_PASSWORD_HASH")

    def logged_in(self, request):
        token = request.cookies.get(COOKIE)
        return bool(self.encoded and token and len(token) <= 128
                    and self.store.session(token, self.auth_version))

    def require(self, request):
        if not self.logged_in(request):
            raise HTTPException(401, "Sign in required")

    @staticmethod
    def csrf(request):
        # Non-simple header: cross-origin forms cannot send it and no CORS is enabled.
        # SameSite=Strict also prevents cross-site credential submission.
        if request.headers.get("X-Perch-Request") != "1":
            raise HTTPException(403, "Missing request protection header")

    def login(self, request: Request, response: Response, password: str):
        self.csrf(request)
        if not self.encoded:
            raise HTTPException(503, "Owner authentication is not configured")
        with self.lock:
            now = time.monotonic()
            self.failures = [t for t in self.failures if now-t < 300]
            if len(self.failures) >= 8:
                raise HTTPException(429, "Too many attempts; try again later")
            salt = self.encoded.split(":")[1]
            if not hmac.compare_digest(password_hash(password, salt), self.encoded):
                self.failures.append(now)
                raise HTTPException(401, "Invalid password")
            self.failures.clear()
        old = request.cookies.get(COOKIE)
        if old and len(old) <= 128:
            self.store.revoke(old)
        token = secrets.token_urlsafe(32)
        self.store.session(token, self.auth_version, time.time() + SESSION_SECONDS)
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                            secure=self.settings.secure_cookie, samesite="strict", path="/")

    def logout(self, request, response):
        self.csrf(request)
        token = request.cookies.get(COOKIE)
        if token and len(token) <= 128:
            self.store.revoke(token)
        response.delete_cookie(COOKIE, path="/", secure=self.settings.secure_cookie,
                               httponly=True, samesite="strict")
