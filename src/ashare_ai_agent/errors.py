from enum import IntEnum


class ExitCode(IntEnum):
    OK = 0
    USAGE_OR_SCHEMA = 2
    EVIDENCE_REJECTED = 3
    ENDPOINT_POLICY_OR_NETWORK = 4
    MIROFISH_UPSTREAM = 5
    SCENARIO_REJECTED = 6
    REPORT_FAILED = 7


class AshareAgentError(Exception):
    exit_code = ExitCode.USAGE_OR_SCHEMA
