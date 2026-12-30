import hashlib
import logging
import secrets
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from threading import BoundedSemaphore
from typing import Literal
from urllib.parse import quote, urlsplit
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field

from . import config
from .db import transaction

log = logging.getLogger(__name__)
router = APIRouter(prefix='/api/v1/auth')
passwords = PasswordHasher()
password_workers = BoundedSemaphore(2)
token_lifetime = timedelta(hours=1)
jwt_issuer = 'smart-parking'
jwt_audience = 'parking-dashboard'


class Register(BaseModel):
    email: EmailStr


class Credentials(Register):
    password: str = Field(min_length=1, max_length=128)


class VerifyEmail(BaseModel):
    token: str = Field(min_length=43, max_length=43, pattern=r'^[A-Za-z0-9_-]+$')
    password: str = Field(min_length=12, max_length=128)


class AccountStatusUpdate(BaseModel):
    status: Literal['active', 'disabled']


def bootstrap_owner():
    if not config.ADMIN_EMAIL and not config.ADMIN_PASSWORD:
        return
    with transaction(workflow=True) as conn:
        if conn.execute("SELECT 1 FROM parking_accounts WHERE role='admin'").fetchone():
            return
        try:
            email = validate_email(config.ADMIN_EMAIL, check_deliverability=False).normalized.casefold()
        except EmailNotValidError:
            log.error('Set a valid ADMIN_EMAIL to create the first account')
            return
        if len(config.JWT_SECRET.encode()) < 32 or not 12 <= len(config.ADMIN_PASSWORD) <= 128:
            log.error('Set JWT_SECRET and a valid ADMIN_PASSWORD to create the first account')
            return
        conn.execute("""INSERT INTO parking_accounts (id, email, password_hash, role, approved_at)
            VALUES (%s,%s,%s,'admin',now())
            ON CONFLICT (email) DO UPDATE SET password_hash=EXCLUDED.password_hash, role='admin', approved_at=now()""",
            (uuid4(), email, passwords.hash(config.ADMIN_PASSWORD)))
        conn.execute('DELETE FROM parking_email_verifications WHERE email=%s', (email,))


def signing_key():
    if len(config.JWT_SECRET.encode()) < 32:
        raise HTTPException(503, 'Đăng nhập chưa được cấu hình')
    return config.JWT_SECRET


def limit(purpose, subject, maximum, window_minutes):
    with transaction() as conn:
        conn.execute("DELETE FROM parking_auth_limits WHERE expires_at < now() - interval '1 hour'")
        row = conn.execute("""INSERT INTO parking_auth_limits (purpose, subject, attempts, expires_at)
            VALUES (%s,%s,1,now() + %s * interval '1 minute')
            ON CONFLICT (purpose, subject) DO UPDATE
            SET attempts=CASE WHEN parking_auth_limits.expires_at <= now() THEN 1
                ELSE LEAST(parking_auth_limits.attempts + 1, %s) END,
                expires_at=CASE WHEN parking_auth_limits.expires_at <= now() THEN EXCLUDED.expires_at
                ELSE parking_auth_limits.expires_at END
            RETURNING attempts""", (purpose, subject, window_minutes, maximum + 1)).fetchone()
    if row['attempts'] > maximum:
        raise HTTPException(429, 'Bạn thử quá nhiều lần. Vui lòng thử lại sau.')


def request_ip(request):
    return request.client.host if request.client else 'unknown'


def token_hash(token):
    return hashlib.sha256(token.encode('ascii')).digest()


def password_work(operation, *args):
    if not password_workers.acquire(blocking=False):
        raise HTTPException(503, 'Máy chủ đang xử lý xác thực. Vui lòng thử lại.')
    try:
        return operation(*args)
    finally:
        password_workers.release()


def send_verification(email, token):
    message = EmailMessage()
    message['From'] = config.SMTP_FROM
    message['To'] = email
    message['Subject'] = 'Smart Parking - Xác minh email'
    link = f'{config.PUBLIC_APP_URL}/#verify={quote(token)}'
    message.set_content(f'Mở liên kết sau để xác minh email và đặt mật khẩu Smart Parking:\n\n{link}\n\n'
                        'Liên kết có hiệu lực trong 30 phút và chỉ dùng một lần.')
    context = ssl.create_default_context()
    if config.SMTP_SECURITY == 'ssl':
        client = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT,
                                  timeout=config.SMTP_TIMEOUT_SECONDS, context=context)
    else:
        client = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=config.SMTP_TIMEOUT_SECONDS)
    with client:
        if config.SMTP_SECURITY == 'starttls':
            client.starttls(context=context)
        if config.SMTP_USERNAME:
            client.login(config.SMTP_USERNAME, config.SMTP_PASSWORD)
        client.send_message(message)


@router.post('/register', status_code=202)
def register(body: Register, request: Request):
    signing_key()
    if (not config.SMTP_HOST or not config.SMTP_FROM or config.SMTP_SECURITY not in ('starttls', 'ssl', 'none')
            or (config.SMTP_SECURITY == 'none' and config.SMTP_USERNAME)
            or urlsplit(config.PUBLIC_APP_URL).scheme not in ('http', 'https')
            or not urlsplit(config.PUBLIC_APP_URL).hostname):
        raise HTTPException(503, 'Gửi email chưa được cấu hình')
    limit('register', request_ip(request), 8, 10)
    email = str(body.email).casefold()
    token = secrets.token_urlsafe(32)
    digest = token_hash(token)
    with transaction() as conn:
        pending = conn.execute("""INSERT INTO parking_email_verifications (email, token_hash, expires_at)
            SELECT %s,%s,now() + interval '30 minutes'
            WHERE NOT EXISTS (SELECT 1 FROM parking_accounts WHERE email=%s)
            ON CONFLICT (email) DO UPDATE SET token_hash=EXCLUDED.token_hash,
                expires_at=EXCLUDED.expires_at, sent_at=now()
            WHERE parking_email_verifications.sent_at <= now() - interval '1 minute'
            RETURNING email""", (email, digest, email)).fetchone()
    if pending:
        try:
            send_verification(email, token)
        except (OSError, smtplib.SMTPException):
            with transaction() as conn:
                conn.execute('DELETE FROM parking_email_verifications WHERE token_hash=%s', (digest,))
            log.warning('SMTP could not deliver a verification message')
            raise HTTPException(502, 'Chưa gửi được email. Vui lòng thử lại.')
    return {'message': 'Nếu email chưa được đăng ký, bạn sẽ nhận được liên kết xác minh.'}


@router.post('/verify')
def verify(body: VerifyEmail, request: Request):
    limit('verify', request_ip(request), 15, 10)
    digest = token_hash(body.token)
    with transaction() as conn:
        pending = conn.execute("""DELETE FROM parking_email_verifications
            WHERE token_hash=%s AND expires_at>now() RETURNING email""", (digest,)).fetchone()
        if not pending:
            raise HTTPException(400, 'Liên kết xác minh không hợp lệ hoặc đã hết hạn.')
        conn.execute("""INSERT INTO parking_accounts (id, email, password_hash)
            VALUES (%s,%s,%s) ON CONFLICT (email) DO NOTHING""",
            (uuid4(), pending['email'], password_work(passwords.hash, body.password)))
    return {'message': 'Email đã xác minh. Tài khoản đang chờ duyệt.'}


@router.post('/login')
def login(body: Credentials, request: Request, response: Response):
    key = signing_key()
    email = str(body.email).casefold()
    limit('login-ip', request_ip(request), 30, 5)
    limit('login-email', email, 10, 5)
    with transaction() as conn:
        account = conn.execute('SELECT * FROM parking_accounts WHERE email=%s', (email,)).fetchone()
    # Use a fixed dummy hash for unknown accounts to keep password verification comparable.
    try:
        password_work(passwords.verify, account['password_hash'] if account else dummy_hash, body.password)
    except VerifyMismatchError:
        raise HTTPException(401, 'Email hoặc mật khẩu không đúng.')
    if not account:
        raise HTTPException(401, 'Email hoặc mật khẩu không đúng.')
    if account['disabled_at']:
        raise HTTPException(403, 'Tài khoản đã bị vô hiệu hóa. Liên hệ quản trị viên.')
    if not account['approved_at']:
        raise HTTPException(403, 'Tài khoản đang chờ quản trị viên duyệt.')
    now = datetime.now(timezone.utc)
    access = jwt.encode({'iss': jwt_issuer, 'aud': jwt_audience, 'sub': str(account['id']),
                         'iat': now, 'exp': now + token_lifetime}, key, algorithm='HS256')
    response.headers['Cache-Control'] = 'no-store'
    return {'access_token': access, 'expires_in': int(token_lifetime.total_seconds()),
            'email': account['email'], 'role': account['role']}


dummy_hash = passwords.hash(secrets.token_urlsafe(32))


def authenticate(authorization):
    if not authorization or not authorization.startswith('Bearer '):
        raise HTTPException(401, 'Vui lòng đăng nhập.')
    try:
        claims = jwt.decode(authorization[7:], signing_key(), algorithms=['HS256'], issuer=jwt_issuer,
                            audience=jwt_audience, options={'require': ['sub', 'exp', 'iat']})
        account_id = UUID(claims['sub'])
    except (jwt.InvalidTokenError, ValueError):
        raise HTTPException(401, 'Phiên đăng nhập hết hạn hoặc không hợp lệ.')
    with transaction() as conn:
        account = conn.execute('''SELECT id, role FROM parking_accounts
            WHERE id=%s AND approved_at IS NOT NULL AND disabled_at IS NULL''',
                               (account_id,)).fetchone()
    if not account:
        raise HTTPException(403, 'Tài khoản chưa được cấp quyền.')
    return {**account, 'exp': int(claims['exp'])}


def operator(authorization: str | None = Header(None)):
    return authenticate(authorization)


def owner(account=Depends(operator)):
    if account['role'] != 'admin':
        raise HTTPException(403, 'Chỉ quản trị viên được duyệt tài khoản.')


@router.get('/accounts', dependencies=[Depends(owner)])
def accounts():
    with transaction() as conn:
        return conn.execute("""SELECT id, email, created_at FROM parking_accounts
            WHERE role='operator' AND approved_at IS NULL ORDER BY created_at""").fetchall()


@router.get('/accounts/staff', dependencies=[Depends(owner)])
def staff_accounts():
    with transaction() as conn:
        return conn.execute("""SELECT id, email, role, created_at, approved_at, disabled_at FROM parking_accounts
            WHERE approved_at IS NOT NULL ORDER BY (role='admin') DESC, email""").fetchall()


@router.post('/accounts/{account_id}/approve', dependencies=[Depends(owner)])
def approve(account_id: UUID):
    with transaction() as conn:
        account = conn.execute("""UPDATE parking_accounts SET approved_at=COALESCE(approved_at, now())
            WHERE id=%s AND role='operator' RETURNING id""", (account_id,)).fetchone()
        if not account:
            raise HTTPException(404, 'Không tìm thấy tài khoản.')
    return account


@router.patch('/accounts/{account_id}/status', dependencies=[Depends(owner)])
def update_account_status(account_id: UUID, body: AccountStatusUpdate):
    with transaction(workflow=True) as conn:
        account = conn.execute("""UPDATE parking_accounts SET disabled_at=%s
            WHERE id=%s AND role='operator' AND approved_at IS NOT NULL
            RETURNING id, email, disabled_at""",
            (datetime.now(timezone.utc) if body.status == 'disabled' else None, account_id)).fetchone()
        if not account:
            raise HTTPException(404, 'Không tìm thấy nhân sự đã được duyệt.')
    return {'id': account['id'], 'email': account['email'],
            'status': 'disabled' if account['disabled_at'] else 'active'}
