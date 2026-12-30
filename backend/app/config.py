import os
from email.utils import formataddr
from pathlib import Path


def enabled(name: str, default: str = 'false') -> bool:
    return os.getenv(name, default).lower() in {'1', 'true', 'yes'}


ROOT = Path(os.getenv('PROJECT_ROOT', str(Path(__file__).resolve().parents[2])))
DATABASE_URL = os.getenv('DATABASE_URL', '' if os.getenv('PGHOST') else 'postgresql://parking:parking@localhost:5432/parking')
JWT_SECRET = os.getenv('JWT_SECRET', '')
ADMIN_EMAIL = os.getenv('ADMIN_EMAIL', '')
ADMIN_PASSWORD = os.getenv('ADMIN_PASSWORD', '')
PUBLIC_APP_URL = os.getenv('PUBLIC_APP_URL', 'http://localhost:8080').rstrip('/')
SMTP_HOST = os.getenv('SMTP_HOST', '')
SMTP_PORT = int(os.getenv('SMTP_PORT', '587'))
legacy_smtp_security = os.getenv('SMTP_SECURITY', 'starttls').lower()
SMTP_USE_TLS = enabled('SMTP_USE_TLS', 'true' if legacy_smtp_security == 'starttls' else 'false')
SMTP_USE_SSL = enabled('SMTP_USE_SSL', 'true' if legacy_smtp_security == 'ssl' else 'false')
SMTP_SECURITY = 'ssl' if SMTP_USE_SSL else 'starttls' if SMTP_USE_TLS else 'none'
SMTP_USERNAME = os.getenv('SMTP_USERNAME', '')
SMTP_PASSWORD = os.getenv('SMTP_PASSWORD', '')
SMTP_FROM_EMAIL = os.getenv('SMTP_FROM_EMAIL', os.getenv('SMTP_FROM', ''))
SMTP_FROM_NAME = os.getenv('SMTP_FROM_NAME', '')
SMTP_FROM = formataddr((SMTP_FROM_NAME, SMTP_FROM_EMAIL)) if SMTP_FROM_NAME else SMTP_FROM_EMAIL
SMTP_TIMEOUT_SECONDS = max(1, int(os.getenv('SMTP_TIMEOUT_SECONDS', '10')))
CAMERA_TOKEN = os.getenv('CAMERA_TOKEN', '')
PARKING_FEE_VND = int(os.getenv('PARKING_FEE_VND', '5000'))
VIETQR_BANK_BIN = os.getenv('VIETQR_BANK_BIN', '')
VIETQR_ACCOUNT_NO = os.getenv('VIETQR_ACCOUNT_NO', '')
MQTT_HOST = os.getenv('MQTT_HOST', '')
MQTT_TLS = enabled('MQTT_TLS', 'true')
MQTT_PORT = int(os.getenv('MQTT_PORT', '8883' if MQTT_TLS else '1883'))
MQTT_USERNAME = os.getenv('MQTT_USERNAME', '')
MQTT_PASSWORD = os.getenv('MQTT_PASSWORD', '')
MQTT_CLIENT_ID = os.getenv('MQTT_CLIENT_ID', 'smart-parking-backend')
GATE_DEVICE_ID = os.getenv('GATE_DEVICE_ID', 'gate-01')
CAMERA_ID = os.getenv('CAMERA_ID', 'cam-01')
CAMERA_ENABLED = enabled('CAMERA_ENABLED')
MINIO_ENDPOINT = os.getenv('MINIO_ENDPOINT', 'localhost:9000')
MINIO_ACCESS_KEY = os.getenv('MINIO_ACCESS_KEY', '')
MINIO_SECRET_KEY = os.getenv('MINIO_SECRET_KEY', '')
MINIO_SECURE = enabled('MINIO_SECURE')
MINIO_BUCKET = os.getenv('MINIO_BUCKET', 'parking-plates')
OCR_MODEL_DIR = Path(os.getenv('OCR_MODEL_DIR', str(ROOT / 'backend' / 'models')))
OCR_CPU_THREADS = max(1, int(os.getenv('OCR_CPU_THREADS', '2')))
OCR_MIN_CONFIDENCE = float(os.getenv('OCR_MIN_CONFIDENCE', '0.8'))
PAYMENT_TIMEOUT_SECONDS = max(30, int(os.getenv('PAYMENT_TIMEOUT_SECONDS', '300')))
