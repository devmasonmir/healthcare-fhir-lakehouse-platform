# Healthcare FHIR Lakehouse & Clinical Analytics Platform

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![FHIR R4](https://img.shields.io/badge/FHIR-Release_4-orange.svg)](https://hl7.org/fhir/R4/)
[![Snowflake](https://img.shields.io/badge/Snowflake-Lakehouse-29B5E8.svg)](https://www.snowflake.com/)
[![dbt Core](https://img.shields.io/badge/dbt-1.7+-FF694B.svg)](https://www.getdbt.com/)
[![Privacy Demo](https://img.shields.io/badge/Security-Privacy_Demo-green.svg)](#privacy-and-security-scope)

> **Clinical data platform reference implementation** demonstrating synthetic FHIR R4 parsing, clinical quality checks, privacy-aware pseudonymization examples, and Snowflake/dbt/Airflow lakehouse design patterns. The sample data is synthetic and does not connect to live Epic or Cerner systems.

---

## 🏗️ Architecture & Clinical Pipeline

```mermaid
flowchart TD
    subgraph EHR["Clinical Source Systems"]
        Epic["Epic Systems (EHR APIs)"]
        Cerner["Cerner Millennium (HL7/FHIR)"]
    end

    subgraph Ingestion["Ingestion & PHI De-identification"]
        Parser["FHIR R4 Resource Parser<br/>(Patient, Encounter, Observation)"]
        Masker["PHI Handling Demo<br/>(Secret-keyed MRN Pseudonymization)"]
        Epic --> Parser
        Cerner --> Parser
        Parser --> Masker
    end

    subgraph Lakehouse["Governed Clinical Lakehouse (Snowflake)"]
        Bronze[("Bronze: Raw FHIR Bundles (S3)")]
        Silver[("Silver: Validated Clinical Entities")]
        Gold[("Gold: Clinical Marts (dbt)")]
        Masker --> Bronze
        Bronze --> Silver
        Silver --> Gold
    end

    subgraph Analytics["Clinical Analytics & Downstream AI"]
        Gold --> Dash["Patient Population Health BI"]
        Gold --> Risk["Clinical Outcome Prediction Models"]
    end
```

---

## 🚀 Key Architectural Features

* **FHIR R4 & HL7 Interoperability**: Standardized parsers decomposing complex nested JSON bundles into relational tables.
* **Defensive Bundle Parsing**: Validates an explicitly declared top-level Bundle resource type, safely skips malformed entries, and handles empty optional FHIR collections without aborting valid records in the same batch.
* **Secret-keyed MRN Pseudonymization**: Deterministic HMAC-SHA256 tokens use a runtime key instead of a salt committed to source control.
* **Clinical Data Contracts**: Validates observation identifiers, supported LOINC codes, and supplied measurement values with record-level diagnostics.
* **dbt Dimensional Modeling**: Production marts for patient longitudinal views, inpatient length-of-stay, and chronic disease cohorts.
* **Airflow Workflow Orchestration Design**: Example clinical ingestion scheduling patterns. The 30% reliability improvement described in my resume refers to professional work, not a benchmark measured in this sample project.

---

## 📂 Project Structure

```
healthcare-fhir-lakehouse-platform/
├── .github/workflows/ci.yml           # GitHub Actions regression checks
├── dags/
│   └── fhir_ingestion_dag.py          # Airflow clinical ingestion DAG
├── dbt_project/                       # dbt Core models
│   ├── dbt_project.yml
│   └── models/
│       ├── staging/
│       │   ├── stg_fhir_patients.sql
│       │   └── stg_fhir_encounters.sql
│       └── marts/
│           ├── dim_patients.sql
│           ├── fct_clinical_observations.sql
│           └── schema.yml
├── docs/architecture.md               # Clinical Lakehouse architecture
├── sample_data/
│   └── fhir_bundle.json               # Sample FHIR R4 Bundle
├── src/
│   ├── __init__.py
│   ├── fhir/
│   │   └── parser.py                  # FHIR R4 bundle parser
│   ├── governance/
│   │   └── phi_masker.py              # MRN pseudonymization helper
│   └── quality/
│       └── data_contracts.py          # Clinical vocabulary validator
├── tests/
│   └── test_fhir_pipeline.py          # Unit tests
├── docker-compose.yml
├── requirements.txt
└── .gitignore
```

---

## ⚡ Quickstart

```bash
git clone https://github.com/devmasonmir/healthcare-fhir-lakehouse-platform.git
cd healthcare-fhir-lakehouse-platform
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

The GitHub Actions workflow runs compilation, linting, and the dependency-free
regression suite on Python 3.10 and 3.12 for pushes to `main` and pull requests.
Run the same core checks locally with:

```bash
python -m compileall -q src tests
flake8 src tests --max-line-length=120
python -m unittest discover -s tests -v
```

Set a secret of at least 32 bytes before pseudonymizing MRNs. Use a secret manager
in deployed environments; do not commit the value:

```bash
export PHI_PSEUDONYMIZATION_KEY="replace-with-a-secret-of-at-least-32-bytes"
```

Patient records with a non-empty MRN receive a pseudonymized key and set
`is_mrn_pseudonymized` to `true`. MRNs are trimmed before hashing so surrounding
whitespace does not create different tokens. Missing, null, empty, or whitespace-only
MRNs produce an empty key and set the status to `false`; they do not require the
pseudonymization secret.

The parser treats missing or empty optional `identifier`, `coding`, `subject`, and
`valueQuantity` elements as null fields. Non-object entries are skipped so one
malformed resource does not prevent valid resources in the same synthetic bundle
from being processed. Subject references are trimmed before a leading `Patient/`
prefix is removed; whitespace-only references produce a null patient ID. When an
observation contains multiple coding systems, an explicit `http://loinc.org`
coding is preferred. The parser falls back to the first non-blank code whose
system is missing or null. If all codes declare other systems, the parser returns
a null code so the observation fails LOINC validation. The top-level bundle must
be an object and any declared `resourceType` must equal `Bundle`; simplified
fixtures may omit it. `entry`, when
present, must be a list. Invalid batch containers raise `TypeError`, while an
explicit non-Bundle resource type raises `ValueError`, instead of being reported
as a successfully parsed empty bundle.

The observation data contract accepts a list of parsed observation objects. It reports
missing or blank observation IDs, unsupported LOINC codes, malformed records, and
invalid measurements by input index. Supplied measurements must be numeric and
within the finite floating-point range. An out-of-range integer is reported
without stopping validation of later records. Observation IDs must be non-empty
strings so accepted records remain traceable for reconciliation and deduplication.
Missing or null measurements remain valid because some supported observations may
not include `valueQuantity`; a non-list batch raises `TypeError` before validation starts.

## Privacy and security scope

This repository is an educational reference implementation that uses synthetic
data. MRN pseudonymization alone is not HIPAA Safe Harbor de-identification and
does not establish regulatory compliance. A production deployment needs a formal
risk assessment, key rotation, access controls, audit logging, retention rules,
and handling for every identifier present in its data.

---

## Scope and licensing

Independent portfolio reference implementation using synthetic data, not employer systems or clinical records. No license file is currently included.
