import json
from functools import lru_cache

import numpy as np
import onnxruntime as ort
from PIL import Image

from . import config


def non_max_suppression(boxes, scores, labels, limit):
    x1, y1, x2, y2 = boxes.T
    areas = (x2 - x1) * (y2 - y1)
    order = np.argsort(-scores)
    selected = []
    while order.size and len(selected) < limit:
        best, remaining = order[0], order[1:]
        selected.append(best)
        width = np.maximum(0, np.minimum(x2[best], x2[remaining]) - np.maximum(x1[best], x1[remaining]))
        height = np.maximum(0, np.minimum(y2[best], y2[remaining]) - np.maximum(y1[best], y1[remaining]))
        overlap = width * height
        union = np.maximum(areas[best] + areas[remaining] - overlap, 1e-6)
        order = remaining[(labels[remaining] != labels[best]) | (overlap / union <= 0.45)]
    return selected


class PlateModel:
    def __init__(self, filename, options):
        path = config.OCR_MODEL_DIR / filename
        if not path.is_file():
            raise RuntimeError(f'ONNX plate model missing: {path}')
        self.session = ort.InferenceSession(str(path), sess_options=options, providers=['CPUExecutionProvider'])
        model_input = self.session.get_inputs()[0]
        self.input_name = model_input.name
        _, _, self.height, self.width = model_input.shape
        self.labels = json.loads(self.session.get_modelmeta().custom_metadata_map['labels'])

    def predict(self, image, threshold, limit):
        scale = min(self.width / image.width, self.height / image.height)
        scaled_width = max(1, round(image.width * scale))
        scaled_height = max(1, round(image.height * scale))
        left = (self.width - scaled_width) // 2
        top = (self.height - scaled_height) // 2
        padded = Image.new('RGB', (self.width, self.height), (114, 114, 114))
        padded.paste(image.resize((scaled_width, scaled_height), Image.Resampling.BILINEAR), (left, top))
        pixels = np.asarray(padded, dtype=np.float32).transpose(2, 0, 1)
        tensor = np.ascontiguousarray(pixels[np.newaxis] / 255)
        predictions = self.session.run(None, {self.input_name: tensor})[0][0]

        predictions = predictions[predictions[:, 4] >= threshold]
        labels = predictions[:, 5:].argmax(axis=1)
        scores = predictions[:, 4] * predictions[np.arange(len(labels)), labels + 5]
        valid = (scores >= threshold) & (predictions[:, 2:4] > 0).all(axis=1)
        centers, sizes, scores, labels = predictions[valid, :2], predictions[valid, 2:4], scores[valid], labels[valid]
        boxes = np.concatenate((centers - sizes / 2, centers + sizes / 2), axis=1)
        selected = non_max_suppression(boxes, scores, labels, limit)
        boxes = (boxes[selected] - (left, top, left, top)) / scale
        boxes = np.clip(boxes, 0, (image.width, image.height, image.width, image.height))
        return [(tuple(box), float(scores[index]), self.labels[labels[index]]) for box, index in zip(boxes, selected)]


def read_characters(detections):
    if not detections:
        return '', 0.0
    characters = []
    for (left, top, right, bottom), score, label in detections:
        characters.append(((left + right) / 2, (top + bottom) / 2, bottom - top, label, score))
    characters.sort(key=lambda character: character[1])
    gaps = np.diff([character[1] for character in characters])
    split = int(gaps.argmax()) + 1 if gaps.size else 0
    if split and gaps[split - 1] > 0.6 * np.median([character[2] for character in characters]):
        rows = (characters[:split], characters[split:])
    else:
        rows = (characters,)
    text = ''.join(character[3] for row in rows for character in sorted(row, key=lambda item: item[0]))
    return text.upper(), min(character[4] for character in characters)


@lru_cache(maxsize=1)
def load_models():
    options = ort.SessionOptions()
    options.intra_op_num_threads = config.OCR_CPU_THREADS
    return PlateModel('LP_detector_nano_61.onnx', options), PlateModel('LP_ocr_nano_62.onnx', options)


def recognize(image, plate_pattern):
    detector, reader = load_models()
    candidates = []
    for (left, top, right, bottom), detection_score, _ in detector.predict(image, 0.35, 5):
        bounds = (int(left), int(top), int(np.ceil(right)), int(np.ceil(bottom)))
        if bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
            continue
        crop = image.crop(bounds)
        text, score = read_characters(reader.predict(crop, 0.60, 12))
        if plate_pattern.fullmatch(text):
            candidates.append((text, score, detection_score))
    best, score, _ = max(candidates, key=lambda item: (item[1], item[2]), default=(None, None, None))
    return best, score
