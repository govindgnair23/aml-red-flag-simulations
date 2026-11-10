"""Detector runner and Hit."""

from redflag_sim.detect.hit import Hit, HitValidationError
from redflag_sim.detect.runner import DetectorResult, run_detector

__all__ = ["DetectorResult", "Hit", "HitValidationError", "run_detector"]
