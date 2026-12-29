import csv
import re
import subprocess
from io import BytesIO, StringIO

from minio import Minio
from minio.error import S3Error
from PIL import Image, ImageOps

from . import config

PLATE_PATTERN = re.compile(r'^\d{2}[A-Z][A-Z0-9]?\d{4,6}$')


def client():
    return Minio(config.MINIO_ENDPOINT, access_key=config.MINIO_ACCESS_KEY,
                 secret_key=config.MINIO_SECRET_KEY, secure=config.MINIO_SECURE)


def store_jpeg(key, data):
    storage = client()
    if not storage.bucket_exists(config.MINIO_BUCKET):
        try:
            storage.make_bucket(config.MINIO_BUCKET)
        except S3Error as error:
            if error.code != 'BucketAlreadyOwnedByYou':
                raise
    storage.put_object(config.MINIO_BUCKET, key, BytesIO(data), len(data), content_type='image/jpeg')


def read_jpeg(key):
    response = client().get_object(config.MINIO_BUCKET, key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()


def recognize_plate(data):
    with Image.open(BytesIO(data)) as image:
        if image.format != 'JPEG' or image.width * image.height > 5_000_000:
            raise ValueError('Expected a JPEG image up to 5 megapixels')
        image.load()
        gray = ImageOps.autocontrast(ImageOps.grayscale(image))
        if gray.width < 1000:
            gray = gray.resize((gray.width * 2, gray.height * 2))
        prepared = BytesIO()
        gray.save(prepared, format='PNG')
    try:
        result = subprocess.run(['tesseract', 'stdin', 'stdout', '--psm', '11',
                                 '-c', 'tessedit_char_whitelist=0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'tsv'],
                                input=prepared.getvalue(), capture_output=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError):
        return None, None
    lines = {}
    for row in csv.DictReader(StringIO(result.stdout.decode()), delimiter='\t'):
        word = re.sub(r'[^A-Z0-9]', '', row['text'].upper())
        confidence = float(row['conf'])
        if word and confidence >= 0:
            line = (row['block_num'], row['par_num'], row['line_num'])
            lines.setdefault(line, []).append((word, confidence / 100))
    candidates = [(''.join(word for word, _ in words), min(score for _, score in words)) for words in lines.values()]
    pairs = [(a + b, min(score_a, score_b)) for (a, score_a), (b, score_b) in zip(candidates, candidates[1:])]
    return max((item for item in candidates + pairs if PLATE_PATTERN.fullmatch(item[0])),
               key=lambda item: item[1], default=(None, None))
