"""Export the two Smart Parking plate checkpoints with a local YOLOv5 v7 checkout."""

import argparse
import json
import os
import sys
from pathlib import Path


CHECKPOINTS = ('LP_detector_nano_61', 'LP_ocr_nano_62')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--yolov5', type=Path, required=True, help='YOLOv5 v7.0 source directory')
    parser.add_argument('--weights', type=Path, required=True, help='Directory containing both .pt files')
    parser.add_argument('--output', type=Path, default=Path('backend/models'))
    args = parser.parse_args()
    if not (args.yolov5 / 'models' / 'yolo.py').is_file():
        parser.error('--yolov5 must point to a YOLOv5 v7.0 source directory')
    for name in CHECKPOINTS:
        if not (args.weights / f'{name}.pt').is_file():
            parser.error(f'Missing checkpoint: {name}.pt')

    sys.path.insert(0, str(args.yolov5.resolve()))
    os.environ['YOLOv5_AUTOINSTALL'] = 'false'

    import onnx
    import torch
    from models.common import Bottleneck, C3, Concat, Conv, SPPF
    from models.yolo import Detect, DetectionModel
    from torch import nn

    allowed = [
        Bottleneck, C3, Concat, Conv, SPPF, Detect, (DetectionModel, 'models.yolo.Model'),
        nn.SiLU, nn.BatchNorm2d, nn.ModuleList, nn.Sequential, nn.Conv2d, nn.MaxPool2d, nn.Upsample,
    ]
    torch.set_num_threads(4)
    args.output.mkdir(parents=True, exist_ok=True)
    for name in CHECKPOINTS:
        source = args.weights / f'{name}.pt'
        target = args.output / f'{name}.onnx'
        with torch.serialization.safe_globals(allowed):
            model = torch.load(source, map_location='cpu', weights_only=True)['model'].float().eval()
        with torch.no_grad():
            model.fuse()
            for module in model.modules():
                if isinstance(module, nn.Upsample) and not hasattr(module, 'recompute_scale_factor'):
                    module.recompute_scale_factor = None
                if isinstance(module, Detect):
                    module.inplace = False
                    module.export = True
            sample = torch.zeros(1, 3, 640, 640)
            model(sample)
            torch.onnx.export(
                model, sample, str(target), input_names=['images'], output_names=['predictions'],
                opset_version=17, dynamo=False,
            )
        graph = onnx.load(target)
        labels = model.names
        if isinstance(labels, dict):
            labels = [labels[index] for index in range(len(labels))]
        onnx.helper.set_model_props(graph, {'labels': json.dumps(labels)})
        onnx.checker.check_model(graph)
        onnx.save(graph, target)
        print(f'{target} ({target.stat().st_size:,} bytes)')


if __name__ == '__main__':
    main()
