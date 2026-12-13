"""Fixed account roles, revocable server-side sessions and CSRF protection."""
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
        self.passwords = {"owner": self.encoded, "admin": settings.admin_password_hash,
                          "guest": settings.guest_password_hash if not settings.replay_profile else ""}
        self.versions = {role: hashlib.sha256((encoded if role == "owner" else role + ":" + encoded).encode()).hexdigest()
                         for role, encoded in self.passwords.items() if encoded}
        self.lock = threading.Lock()
        self.failures = {role: [] for role in self.passwords}
        for encoded in self.passwords.values():
            if not encoded:
                continue
            parts = encoded.split(":")
            if len(parts) != 3 or parts[0] != "scrypt" or len(bytes.fromhex(parts[1])) != 16 or len(bytes.fromhex(parts[2])) != 64:
                raise ValueError("Invalid account password hash")

    def role(self, request):
        token = request.cookies.get(COOKIE)
        if token and len(token) <= 128:
            for role, version in self.versions.items():
                if self.store.session(token, version):
                    return role
        return None

    def logged_in(self, request):
        return self.role(request) is not None

    def require(self, request, roles=None):
        role = self.role(request)
        if role is None:
            raise HTTPException(401, "Sign in required")
        if roles is not None and role not in roles:
            raise HTTPException(403, "Account does not have permission")
        return role

    @staticmethod
    def csrf(request):
        # Non-simple header: cross-origin forms cannot send it and no CORS is enabled.
        # SameSite=Strict also prevents cross-site credential submission.
        if request.headers.get("X-Perch-Request") != "1":
            raise HTTPException(403, "Missing request protection header")

    def login(self, request: Request, response: Response, password: str, role="owner"):
        self.csrf(request)
        encoded = self.passwords.get(role)
        if not encoded:
            raise HTTPException(401, "Account unavailable")
        with self.lock:
            now = time.monotonic()
            self.failures[role] = [t for t in self.failures[role] if now-t < 300]
            if len(self.failures[role]) >= 8:
                raise HTTPException(429, "Too many attempts; try again later")
            salt = encoded.split(":")[1]
            if not hmac.compare_digest(password_hash(password, salt), encoded):
                self.failures[role].append(now)
                raise HTTPException(401, "Invalid password")
            self.failures[role].clear()
        old = request.cookies.get(COOKIE)
        if old and len(old) <= 128:
            self.store.revoke(old)
        token = secrets.token_urlsafe(32)
        self.store.session(token, self.versions[role], time.time() + SESSION_SECONDS)
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                            secure=self.settings.secure_cookie, samesite="strict", path="/")

    def logout(self, request, response):
        self.csrf(request)
        token = request.cookies.get(COOKIE)
        if token and len(token) <= 128:
            self.store.revoke(token)
        response.delete_cookie(COOKIE, path="/", secure=self.settings.secure_cookie,
                               httponly=True, samesite="strict")
