import re
from io import BytesIO

from minio import Minio
from minio.error import S3Error
from PIL import Image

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
        rgb = image.convert('RGB')

    from . import plate_onnx

    return plate_onnx.recognize(rgb, PLATE_PATTERN)
