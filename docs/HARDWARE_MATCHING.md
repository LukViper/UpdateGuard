# Hardware Matching

**Module:** `backend/app/services/compatibility.py`

## Internal levels → product hierarchy

| Internal | Hierarchy label | Weight |
|----------|-----------------|--------|
| exact_device | EXACT_DEVICE | 1.0 |
| exact_component | SAME_MODEL_AND_COMPONENT | 0.9 |
| hardware_family | SAME_HARDWARE_FAMILY | 0.7 |
| similar_hardware | SAME_MANUFACTURER | 0.4 |
| os_specific / kernel_specific | SAME_OS_OR_PLATFORM | 0.55 |
| unknown | GENERIC_REPORT | 0.25 |
| not_applicable | NO_MATCH | 0.0 |

`SAME_COMPONENT_DIFFERENT_MODEL` is represented by `hardware_family` when models differ but family matches.

## Rules

- Product-line name alone never upgrades to `exact_device`.
- PCI/USB IDs and taxonomy model/family keys drive component matches.
- Version factors: exact_target 1.0, same_branch 0.8, unknown 0.6, newer 0.4, installed_or_older 0.35, fixed_before_target 0.05.
- Incomplete hardware identity lowers confidence (`profile_quality`) and is listed under `missing_information`.

## Output

Each compatibility record and reported problem includes match level, version match, weight, explanation, and (in explanations) hierarchy label + why it affects the recommendation.
