"""Clinical observation data contract validation."""

import math

from typing import Any, Dict, List


def _is_finite_measurement(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        # math.isfinite converts Python integers to floats.
        return False


class ClinicalDataContractValidator:
    """Validate supported LOINC codes and supplied measurement values."""

    VALID_LOINC_CODES = {"8867-4", "8480-6", "8462-4", "2339-0"}

    @classmethod
    def validate_observations(
        cls,
        observations: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Return a stable summary and diagnostics for invalid observations."""
        if not isinstance(observations, list):
            raise TypeError("observations must be a list")

        invalid = []
        invalid_identifiers = []
        invalid_values = []
        for index, observation in enumerate(observations):
            if not isinstance(observation, dict):
                invalid.append({
                    "index": index,
                    "obs_id": None,
                    "code": None,
                    "reason": "observation must be a dictionary",
                })
                continue

            obs_id = observation.get("obs_id")
            if not isinstance(obs_id, str) or not obs_id.strip():
                invalid_identifiers.append({
                    "index": index,
                    "obs_id": obs_id,
                    "reason": "obs_id must be a non-empty string",
                })

            code = observation.get("code")
            if not isinstance(code, str) or code not in cls.VALID_LOINC_CODES:
                invalid.append({
                    "index": index,
                    "obs_id": observation.get("obs_id"),
                    "code": code,
                    "reason": "missing or unsupported LOINC code",
                })

            value = observation.get("value")
            if value is not None and not _is_finite_measurement(value):
                invalid_values.append({
                    "index": index,
                    "obs_id": observation.get("obs_id"),
                    "value": value,
                    "reason": "value must be a finite number when present",
                })

        return {
            "total_observations": len(observations),
            "invalid_codes": len(invalid),
            "invalid_identifiers": len(invalid_identifiers),
            "invalid_values": len(invalid_values),
            "invalid_observations": invalid,
            "invalid_identifier_observations": invalid_identifiers,
            "invalid_value_observations": invalid_values,
            "passed": not invalid and not invalid_identifiers and not invalid_values,
        }
