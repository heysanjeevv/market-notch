"""On-device text recognition with Apple Vision. Returns items in image pixels, y downward. Text is untrusted."""
from __future__ import annotations

from typing import Optional

import Quartz
import Vision


def recognize(cg, *, fast: bool = False, region: Optional[tuple[float, float, float, float]] = None) -> list[dict]:
    """cg: CGImage. region: (x, y, w, h) normalised, origin bottom-left, as Vision expects."""
    W, H = Quartz.CGImageGetWidth(cg), Quartz.CGImageGetHeight(cg)
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelFast if fast else
                             Vision.VNRequestTextRecognitionLevelAccurate)
    req.setUsesLanguageCorrection_(False)
    req.setMinimumTextHeight_(0.0)
    if region:
        req.setRegionOfInterest_(((region[0], region[1]), (region[2], region[3])))
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg, None)
    ok, err = handler.performRequests_error_([req], None)
    if not ok:
        return []
    out = []
    for obs in req.results() or []:
        cands = obs.topCandidates_(1)
        if not cands:
            continue
        c = cands[0]
        (bx, by), (bw, bh) = obs.boundingBox()
        out.append({"text": str(c.string()), "conf": float(c.confidence()),
                    "x0": bx * W, "x1": (bx + bw) * W, "y0": (1 - by - bh) * H, "y1": (1 - by) * H})
    return out


def from_array(a):
    """numpy RGB -> CGImage (for running OCR on files and tests)."""
    import numpy as np
    a = np.ascontiguousarray(a[..., :3].astype("uint8"))
    h, w = a.shape[:2]
    rgba = np.concatenate([a, np.full((h, w, 1), 255, np.uint8)], axis=2).tobytes()
    provider = Quartz.CGDataProviderCreateWithCFData(rgba)
    cs = Quartz.CGColorSpaceCreateDeviceRGB()
    return Quartz.CGImageCreate(w, h, 8, 32, w * 4, cs, Quartz.kCGImageAlphaNoneSkipLast, provider, None, False,
                                Quartz.kCGRenderingIntentDefault)


HALF_FROM = 2000      # captures at least this wide (Retina) are read at half size: same text, about 2x faster


def recognize_array(a, cg=None) -> list[dict]:
    """OCR of a captured frame. Retina-size frames are read at half size (measured on real charts: same symbol,
    timeframe, axis labels and price, 1.4-3x faster); smaller frames at full size, where half size loses text.
    Boxes are always in the frame's own pixels."""
    if a.shape[1] < HALF_FROM:
        return recognize(cg if cg is not None else from_array(a))
    from PIL import Image
    h, w = a.shape[:2]
    small = Image.fromarray(a[..., :3].astype("uint8")).resize((w // 2, h // 2), Image.LANCZOS)
    import numpy as np
    sx, sy = w / (w // 2), h / (h // 2)
    return [{**i, "x0": i["x0"] * sx, "x1": i["x1"] * sx, "y0": i["y0"] * sy, "y1": i["y1"] * sy}
            for i in recognize(from_array(np.asarray(small)))]
