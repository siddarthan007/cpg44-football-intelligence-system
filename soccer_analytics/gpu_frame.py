"""One copy of the video frame on the GPU, shared by every stage that needs pixels.

The live view resized the same 1080p picture three times on the CPU: for the
detector, for the appearance crops and for the camera-motion estimate. Here the
frame is uploaded once and each stage takes its own view of it on the GPU.
"""

from __future__ import annotations

import threading
from typing import Optional, Tuple

import numpy as np


class GpuFrame:
    def __init__(self, frame: np.ndarray, device):
        import torch
        self.torch = torch
        self.shape = frame.shape[:2]
        self.t = torch.from_numpy(frame).to(device, non_blocking=True)            # H, W, 3  BGR  uint8
        self._float = None

    @property
    def float(self):
        """1, 3, H, W  RGB  half precision, 0..1"""
        if self._float is None:
            self._float = self.t.permute(2, 0, 1)[[2, 1, 0]].unsqueeze(0).half().div_(255.0)
        return self._float

    def letterbox(self, size: Tuple[int, int]):
        """Detector input of ``size`` (h, w): the same geometry as the CPU letterbox."""
        F = self.torch.nn.functional
        h, w = self.shape
        r = min(size[0] / h, size[1] / w)
        nh, nw = int(round(h * r)), int(round(w * r))
        x = self.float
        if (nh, nw) != (h, w):
            x = F.interpolate(x, size=(nh, nw), mode="bilinear", align_corners=False)
        top, left = (size[0] - nh) / 2, (size[1] - nw) / 2
        pads = (int(round(left - 0.1)), int(round(left + 0.1)), int(round(top - 0.1)), int(round(top + 0.1)))
        if any(pads):
            x = F.pad(x, pads, value=114.0 / 255.0)
        return x, r, pads[0], pads[2]

    def crops(self, boxes: np.ndarray, size: Tuple[int, int]):
        """N, 3, h, w crops of boxes (RGB, 0..1, half precision)."""
        from torchvision.ops import roi_align
        h, w = self.shape
        b = np.asarray(boxes, np.float32).reshape(-1, 4).copy()
        b[:, [0, 2]] = np.clip(np.floor(b[:, [0, 2]]), 0, w)
        b[:, [1, 3]] = np.clip(np.floor(b[:, [1, 3]]), 0, h)
        rois = self.torch.from_numpy(np.column_stack((np.zeros(len(b), np.float32), b))).to(self.t.device)
        return roi_align(self.float.float(), rois, size, spatial_scale=1.0, sampling_ratio=1, aligned=True).half()

    def small_gray(self, scale: float) -> np.ndarray:
        """Grey picture reduced by area averaging, back on the CPU (camera motion)."""
        k = int(round(1.0 / scale))
        x = self.float[0]
        g = (0.299 * x[0] + 0.587 * x[1] + 0.114 * x[2]).unsqueeze(0).unsqueeze(0).float()
        h, w = self.shape
        g = self.torch.nn.functional.avg_pool2d(g[:, :, : h // k * k, : w // k * k], k)
        return (g[0, 0] * 255.0 + 0.5).clamp(0, 255).byte().cpu().numpy()


class FastDetector:
    """Detector forward pass on a frame that is already on the GPU.

    Uses the TensorRT build of the weights when one lies beside them (made by
    ``scripts/build_fast_detector.py``); other picture shapes and machines without
    the build use the ordinary weights.
    """

    def __init__(self, weights: str, imgsz: int, device: str, half: bool = True):
        import os
        import torch
        from ultralytics.nn.autobackend import AutoBackend
        self.torch = torch
        self.imgsz = imgsz
        self.device = torch.device(device)
        self.backend = AutoBackend(weights, device=self.device, fp16=half, verbose=False)
        self.names = self.backend.names
        self.fixed: Optional[Tuple[int, int]] = None
        if str(weights).endswith(".engine"):
            s = self.backend.imgsz
            self.fixed = (int(s[0]), int(s[1])) if not isinstance(s, int) else (int(s), int(s))
        self.source = os.path.basename(str(weights))
        self._one_at_a_time = threading.Lock()     # an engine runs one picture at a time

    def fits(self, shape: Tuple[int, int]) -> bool:
        """A fixed-size engine is right for pictures of its own shape only: a tall
        phone video would be shrunk to a strip."""
        if self.fixed is None:
            return True
        h, w = shape
        r = min(self.fixed[0] / h, self.fixed[1] / w)
        return (h * r) * (w * r) >= 0.9 * self.fixed[0] * self.fixed[1]

    def size_for(self, shape: Tuple[int, int]) -> Tuple[int, int]:
        if self.fixed is not None:
            return self.fixed
        r = self.imgsz / max(shape)
        return tuple(int(np.ceil(s * r / 32) * 32) for s in shape)

    def __call__(self, gpu: GpuFrame, conf: float, iou: float = 0.7) -> np.ndarray:
        """x1, y1, x2, y2, score, class in frame pixels."""
        from ultralytics.utils.nms import non_max_suppression
        with self._one_at_a_time, self.torch.inference_mode():
            x, r, px, py = gpu.letterbox(self.size_for(gpu.shape))
            x = (x.half() if self.backend.fp16 else x.float()).contiguous()
            out = non_max_suppression(self.backend(x), conf, iou, max_det=300)[0]
            out = out.float().cpu().numpy()
        if len(out):
            out[:, [0, 2]] = np.clip((out[:, [0, 2]] - px) / r, 0, gpu.shape[1])
            out[:, [1, 3]] = np.clip((out[:, [1, 3]] - py) / r, 0, gpu.shape[0])
        return out
