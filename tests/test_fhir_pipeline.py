import copy
import os
import unittest
from unittest.mock import patch

from src.fhir.parser import FHIRParser
from src.governance.phi_masker import PHIMasker
from src.quality.data_contracts import ClinicalDataContractValidator


TEST_KEY = "synthetic-test-key-that-is-at-least-32-bytes"


class FHIRParserTests(unittest.TestCase):
    def test_fhir_bundle_parser(self):
        bundle = {
            "resourceType": "Bundle",
            "entry": [
                {
                    "resource": {
                        "resourceType": "Patient",
                        "id": "p1",
                        "gender": "male",
                    }
                },
                {
                    "resource": {
                        "resourceType": "Observation",
                        "id": "o1",
                        "code": {"coding": [{"code": "8867-4"}]},
                    }
                },
            ],
        }

        parsed = FHIRParser.parse_bundle(bundle)

        self.assertEqual(len(parsed["patients"]), 1)
        self.assertEqual(len(parsed["observations"]), 1)

    def test_parser_handles_empty_optional_collections(self):
        bundle = {
            "resourceType": "Bundle",
            "entry": [
                {
                    "resource": {
                        "resourceType": "Patient",
                        "id": "p1",
                        "identifier": [],
                    }
                },
                {
                    "resource": {
                        "resourceType": "Observation",
                        "id": "o1",
                        "subject": {"reference": "Patient/p1"},
                        "code": {"coding": []},
                    }
                },
            ],
        }

        parsed = FHIRParser.parse_bundle(bundle)

        self.assertIsNone(parsed["patients"][0]["mrn"])
        self.assertIsNone(parsed["observations"][0]["code"])
        self.assertEqual(parsed["observations"][0]["patient_id"], "p1")

    def test_parser_skips_malformed_entries_without_aborting_batch(self):
        bundle = {
            "entry": [
                None,
                {"resource": None},
                {"resource": "not-an-object"},
                {"resource": {"resourceType": "Patient", "id": "p2"}},
            ]
        }

        parsed = FHIRParser.parse_bundle(bundle)

        self.assertEqual(
            [patient["patient_id"] for patient in parsed["patients"]],
            ["p2"],
        )
        self.assertEqual(parsed["observations"], [])

    def test_parser_rejects_invalid_bundle_containers(self):
        for bundle in (None, [], (), "not-a-bundle"):
            with self.subTest(bundle=bundle), self.assertRaisesRegex(
                TypeError, "bundle must be a dictionary"
            ):
                FHIRParser.parse_bundle(bundle)

    def test_parser_rejects_explicit_non_bundle_resource_types(self):
        for resource_type in ("Patient", "Observation", "", None, 123):
            with self.subTest(resource_type=resource_type), self.assertRaisesRegex(
                ValueError, "resourceType must be 'Bundle'"
            ):
                FHIRParser.parse_bundle({
                    "resourceType": resource_type,
                    "entry": [],
                })

    def test_parser_rejects_non_list_entry_containers(self):
        for entries in (None, {}, (), "not-an-entry-list"):
            with self.subTest(entries=entries), self.assertRaisesRegex(
                TypeError, "bundle entry must be a list"
            ):
                FHIRParser.parse_bundle({"entry": entries})

    def test_parser_accepts_missing_or_empty_entry_lists(self):
        expected = {"patients": [], "observations": []}

        self.assertEqual(FHIRParser.parse_bundle({}), expected)
        self.assertEqual(
            FHIRParser.parse_bundle({"resourceType": "Bundle"}),
            expected,
        )
        self.assertEqual(FHIRParser.parse_bundle({"entry": []}), expected)

    def test_parser_only_strips_a_leading_patient_reference_prefix(self):
        bundle = {
            "entry": [
                {
                    "resource": {
                        "resourceType": "Observation",
                        "id": "o2",
                        "subject": {"reference": "Group/Patient/p2"},
                    }
                }
            ]
        }

        parsed = FHIRParser.parse_bundle(bundle)

        self.assertEqual(
            parsed["observations"][0]["patient_id"],
            "Group/Patient/p2",
        )

    def test_parser_normalizes_subject_reference_whitespace(self):
        bundle = {
            "entry": [
                {
                    "resource": {
                        "resourceType": "Observation",
                        "id": "synthetic-padded-reference",
                        "subject": {"reference": " \tPatient/p1\n"},
                    }
                },
                {
                    "resource": {
                        "resourceType": "Observation",
                        "id": "synthetic-blank-reference",
                        "subject": {"reference": " \t\n"},
                    }
                },
                {
                    "resource": {
                        "resourceType": "Observation",
                        "id": "synthetic-external-reference",
                        "subject": {"reference": " Group/Patient/p2 "},
                    }
                },
            ]
        }

        parsed = FHIRParser.parse_bundle(bundle)

        self.assertEqual(
            [
                observation["patient_id"]
                for observation in parsed["observations"]
            ],
            ["p1", None, "Group/Patient/p2"],
        )

    def test_parser_prefers_explicit_loinc_coding(self):
        bundle = {
            "entry": [{
                "resource": {
                    "resourceType": "Observation",
                    "id": "synthetic-o-loinc",
                    "code": {"coding": [
                        {
                            "system": "http://snomed.info/sct",
                            "code": "synthetic-snomed-code",
                        },
                        {"system": "http://loinc.org", "code": "8867-4"},
                    ]},
                }
            }]
        }

        parsed = FHIRParser.parse_bundle(bundle)
        validation = ClinicalDataContractValidator.validate_observations(
            parsed["observations"]
        )

        self.assertEqual(parsed["observations"][0]["code"], "8867-4")
        self.assertIs(validation["passed"], True)

    def test_parser_does_not_treat_other_coding_systems_as_loinc(self):
        foreign = {"system": "https://example.org/synthetic-codes", "code": "8867-4"}
        entries = [
            {"resource": {
                "resourceType": "Observation",
                "id": obs_id,
                "code": {"coding": codings},
            }}
            for obs_id, codings in (
                ("synthetic-foreign", [foreign]),
                ("synthetic-legacy", [foreign, {"code": "2339-0"}]),
                ("synthetic-explicit", [
                    {"code": "2339-0"},
                    {"system": "http://loinc.org", "code": "8867-4"},
                ]),
            )
        ]

        observations = FHIRParser.parse_bundle({"entry": entries})["observations"]
        result = ClinicalDataContractValidator.validate_observations(observations)

        self.assertEqual([record["code"] for record in observations], [None, "2339-0", "8867-4"])
        self.assertEqual(result["invalid_codes"], 1)
        self.assertEqual(result["invalid_observations"][0]["obs_id"], "synthetic-foreign")


class PHIMaskerTests(unittest.TestCase):
    def test_phi_masker_removes_mrn_without_mutating_source(self):
        raw_patient = {"patient_id": "p1", "mrn": "SYNTHETIC_MRN_123"}

        masked = PHIMasker.mask_patient_record(raw_patient, TEST_KEY)

        self.assertEqual(raw_patient["mrn"], "SYNTHETIC_MRN_123")
        self.assertNotIn("mrn", masked)
        self.assertEqual(len(masked["pseudonymized_patient_key"]), 32)
        self.assertIs(masked["is_mrn_pseudonymized"], True)

    def test_phi_masker_reports_absent_identifiers_as_not_pseudonymized(self):
        for patient in (
            {"patient_id": "synthetic-missing"},
            {"patient_id": "synthetic-null", "mrn": None},
            {"patient_id": "synthetic-empty", "mrn": ""},
            {"patient_id": "synthetic-blank", "mrn": " \t\n"},
        ):
            with self.subTest(patient=patient):
                original = copy.deepcopy(patient)

                masked = PHIMasker.mask_patient_record(patient)

                self.assertEqual(patient, original)
                self.assertNotIn("mrn", masked)
                self.assertEqual(masked["pseudonymized_patient_key"], "")
                self.assertIs(masked["is_mrn_pseudonymized"], False)

    def test_phi_masker_normalizes_identifier_whitespace(self):
        unpadded = PHIMasker.pseudonymize_mrn("SYNTHETIC_MRN_123", TEST_KEY)
        padded = PHIMasker.pseudonymize_mrn(" \tSYNTHETIC_MRN_123\n", TEST_KEY)

        self.assertEqual(unpadded, padded)

    def test_phi_masker_is_deterministic_per_key_and_separates_keys(self):
        first = PHIMasker.pseudonymize_mrn("SYNTHETIC_MRN_123", TEST_KEY)
        repeated = PHIMasker.pseudonymize_mrn("SYNTHETIC_MRN_123", TEST_KEY)
        different_key = PHIMasker.pseudonymize_mrn(
            "SYNTHETIC_MRN_123",
            "different-synthetic-key-that-is-32-bytes",
        )

        self.assertEqual(first, repeated)
        self.assertNotEqual(first, different_key)

    def test_phi_masker_reads_key_from_environment(self):
        with patch.dict(os.environ, {PHIMasker.KEY_ENV_VAR: TEST_KEY}, clear=True):
            self.assertTrue(PHIMasker.pseudonymize_mrn("SYNTHETIC_MRN_123"))

    def test_phi_masker_rejects_missing_or_short_keys(self):
        with patch.dict(os.environ, {}, clear=True):
            for key in (None, "too-short"):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    PHIMasker.pseudonymize_mrn("SYNTHETIC_MRN_123", key)

    def test_phi_masker_rejects_non_string_identifiers(self):
        with self.assertRaises(TypeError):
            PHIMasker.pseudonymize_mrn(12345, TEST_KEY)


class ClinicalDataContractTests(unittest.TestCase):
    def test_supported_loinc_codes_pass_without_mutating_input(self):
        observations = [
            {"obs_id": "synthetic-o1", "code": "8867-4"},
            {"obs_id": "synthetic-o2", "code": "2339-0"},
        ]
        original = copy.deepcopy(observations)

        result = ClinicalDataContractValidator.validate_observations(observations)

        self.assertEqual(observations, original)
        self.assertEqual(result["total_observations"], 2)
        self.assertEqual(result["invalid_codes"], 0)
        self.assertEqual(result["invalid_identifiers"], 0)
        self.assertEqual(result["invalid_values"], 0)
        self.assertEqual(result["invalid_observations"], [])
        self.assertEqual(result["invalid_identifier_observations"], [])
        self.assertEqual(result["invalid_value_observations"], [])
        self.assertIs(result["passed"], True)

    def test_missing_blank_and_non_string_observation_ids_are_reported(self):
        observations = [
            {"code": "8867-4"},
            {"obs_id": None, "code": "8480-6"},
            {"obs_id": "", "code": "8462-4"},
            {"obs_id": " \t\n", "code": "2339-0"},
            {"obs_id": 123, "code": "8867-4"},
        ]
        original = copy.deepcopy(observations)

        result = ClinicalDataContractValidator.validate_observations(observations)

        self.assertEqual(observations, original)
        self.assertEqual(result["invalid_codes"], 0)
        self.assertEqual(result["invalid_identifiers"], 5)
        self.assertEqual(result["invalid_values"], 0)
        self.assertEqual(
            [item["index"] for item in result["invalid_identifier_observations"]],
            [0, 1, 2, 3, 4],
        )
        self.assertTrue(all(
            item["reason"] == "obs_id must be a non-empty string"
            for item in result["invalid_identifier_observations"]
        ))
        self.assertIs(result["passed"], False)

    def test_finite_quantity_values_pass_when_present(self):
        observations = [
            {"obs_id": "synthetic-zero", "code": "8867-4", "value": 0},
            {"obs_id": "synthetic-float", "code": "8480-6", "value": 72.5},
            {"obs_id": "synthetic-null", "code": "8462-4", "value": None},
            {"obs_id": "synthetic-absent", "code": "2339-0"},
        ]

        result = ClinicalDataContractValidator.validate_observations(observations)

        self.assertEqual(result["invalid_codes"], 0)
        self.assertEqual(result["invalid_values"], 0)
        self.assertIs(result["passed"], True)

    def test_invalid_quantity_values_return_record_diagnostics(self):
        observations = [
            {"obs_id": "synthetic-text", "code": "8867-4", "value": "72"},
            {"obs_id": "synthetic-bool", "code": "8480-6", "value": True},
            {"obs_id": "synthetic-nan", "code": "8462-4", "value": float("nan")},
            {"obs_id": "synthetic-inf", "code": "2339-0", "value": float("inf")},
        ]

        result = ClinicalDataContractValidator.validate_observations(observations)

        self.assertEqual(result["invalid_codes"], 0)
        self.assertEqual(result["invalid_values"], 4)
        self.assertEqual(
            [item["index"] for item in result["invalid_value_observations"]],
            [0, 1, 2, 3],
        )
        self.assertTrue(all(
            item["reason"] == "value must be a finite number when present"
            for item in result["invalid_value_observations"]
        ))
        self.assertIs(result["passed"], False)

    def test_invalid_and_malformed_observations_return_diagnostics(self):
        observations = [
            {"obs_id": "synthetic-o1", "code": "unknown"},
            {"obs_id": "synthetic-o2"},
            None,
            "not-a-record",
        ]

        result = ClinicalDataContractValidator.validate_observations(observations)

        self.assertEqual(result["total_observations"], 4)
        self.assertEqual(result["invalid_codes"], 4)
        self.assertEqual(result["invalid_identifiers"], 0)
        self.assertEqual(result["invalid_values"], 0)
        self.assertIs(result["passed"], False)
        self.assertEqual(
            [item["index"] for item in result["invalid_observations"]],
            [0, 1, 2, 3],
        )
        self.assertEqual(
            result["invalid_observations"][2]["reason"],
            "observation must be a dictionary",
        )

    def test_integer_outside_float_range_does_not_abort_validation(self):
        observations = [
            {"obs_id": "synthetic-overflow", "code": "8867-4", "value": 10**400},
            {"obs_id": "synthetic-finite", "code": "8462-4", "value": 72},
            {"obs_id": "synthetic-inf", "code": "2339-0", "value": float("inf")},
        ]

        result = ClinicalDataContractValidator.validate_observations(observations)

        self.assertEqual(result["total_observations"], 3)
        self.assertEqual(result["invalid_values"], 2)
        self.assertEqual(
            [(item["index"], item["obs_id"]) for item in result["invalid_value_observations"]],
            [(0, "synthetic-overflow"), (2, "synthetic-inf")],
        )
        self.assertIs(result["passed"], False)

    def test_observations_must_be_a_list(self):
        for observations in (None, {}, ()):
            with self.subTest(observations=observations), self.assertRaises(TypeError):
                ClinicalDataContractValidator.validate_observations(observations)


if __name__ == "__main__":
    unittest.main()
