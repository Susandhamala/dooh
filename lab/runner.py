"""Run every attack without its control and with all controls."""

from controls import ALL, CONTROLS

from .attacks import ATTACKS
from .world import World


def run_attacks() -> list[dict]:
    results = []
    for control, attack, stride, owasp, launch in ATTACKS:
        with World(ALL - {control}) as world:
            without, without_evidence = launch(world)
        with World(ALL) as world:
            with_all, with_evidence = launch(world)
        results.append({"attack": attack, "stride": stride, "owasp": owasp, "control": control, "control_text": CONTROLS[control],
                        "without": without, "without_evidence": without_evidence,
                        "with": with_all, "with_evidence": with_evidence, "stopped": without and not with_all})
    return results
