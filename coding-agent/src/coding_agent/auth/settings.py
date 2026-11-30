import os
from pathlib import Path

from dotenv import dotenv_values


def settings():
    values = dotenv_values(Path(__file__).resolve().parents[3] / '.env', interpolate=False)
    def value(name, default=''):
        return os.environ.get(name, values.get(name)) or default
    return {
        'database_url': value('CHECKPOINT_DATABASE_URL'),
        'client_id': value('GOOGLE_CLIENT_ID'),
        'client_secret': value('GOOGLE_CLIENT_SECRET'),
        'callback': value('GOOGLE_REDIRECT_URI', 'http://localhost:8000/auth/google/callback'),
        'frontend': value('FRONTEND_ORIGIN', 'http://localhost:5174').rstrip('/'),
        'secure_cookie': value('SESSION_COOKIE_SECURE', 'false').lower() == 'true',
        'jwt_secret': value('JWT_SECRET_KEY'),
        'otp_secret': value('OTP_HMAC_SECRET'),
        'smtp_host': value('SMTP_HOST'),
        'smtp_port': int(value('SMTP_PORT', '465')),
        'smtp_username': value('SMTP_USERNAME'),
        'smtp_password': value('SMTP_PASSWORD'),
        'smtp_from': value('SMTP_FROM'),
    }
